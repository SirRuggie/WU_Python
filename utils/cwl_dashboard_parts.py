"""Deterministic SQL fragments for dashboard recovery images.

This module only encodes a caller-owned SQLite snapshot. Publishing, leases,
last-used timestamps and cleanup belong to the existing storage owner.
"""
import base64
import hashlib
import json
import math
import zlib

from utils.cwl_dashboard_state import (
    DashboardDurabilityError, MAX_COMPRESSED, MAX_PART_RAW, MAX_RAW, table_counts,
)

ROWID_WINDOW = 200
LITERAL_BYTES = 16 * 1024


def _identifier(value):
    return '"' + value.replace('"', '""') + '"'


def _key(values):
    typed = []
    for value in values:
        if isinstance(value, bytes):
            typed.append(['blob', base64.b64encode(value).decode('ascii')])
        else:
            typed.append([type(value).__name__, value])
    return hashlib.sha256(json.dumps(typed, ensure_ascii=True, separators=(',', ':')).encode()).digest()[0]


def _concatenation(pieces):
    """Balance expression depth for values with thousands of literal pieces."""
    def emit(start, end):
        if end - start == 1:
            yield pieces[start]
            return
        middle = (start + end) // 2
        yield '('
        yield from emit(start, middle)
        yield ' || '
        yield from emit(middle, end)
        yield ')'
    yield from emit(0, len(pieces))


def _literal(db, value):
    """Yield SQL tokens whose boundaries accept whitespace and comments."""
    if isinstance(value, str):
        pieces = []
        for offset in range(0, max(1, len(value)), LITERAL_BYTES):
            piece = value[offset:offset + LITERAL_BYTES]
            if '\x00' in piece:
                pieces.append("CAST(X'" + piece.encode('utf-8').hex() + "' AS TEXT)")
            else:
                pieces.append("'" + piece.replace("'", "''") + "'")
        yield from _concatenation(pieces)
    elif isinstance(value, bytes):
        pieces = ["X'" + value[offset:offset + LITERAL_BYTES].hex() + "'"
                  for offset in range(0, max(1, len(value)), LITERAL_BYTES)]
        yield 'CAST('
        yield from _concatenation(pieces)
        yield ' AS BLOB)'
    elif isinstance(value, float):
        if math.isinf(value):
            yield '-9e999' if value < 0 else '9e999'
        else:
            yield repr(value)
    else:
        yield db.execute('SELECT quote(?)', (value,)).fetchone()[0]


def _row_tokens(db, name, columns, row):
    yield 'INSERT INTO ' + _identifier(name) + '(' + ','.join(map(_identifier, columns)) + ') VALUES('
    for index, value in enumerate(row):
        if index:
            yield ','
        yield from _literal(db, value)
    yield ');\n'


def rowid_column(db, name):
    """Return an observable rowid alias, or None for WITHOUT ROWID tables."""
    if next(row[4] for row in db.execute('PRAGMA table_list') if row[1] == name and row[0] == 'main'):
        return None
    info = list(db.execute('PRAGMA table_xinfo(' + _identifier(name) + ')'))
    quoted = _identifier(name)
    names = {row[1].casefold() for row in info}
    rowid = next((key for key in ('rowid', '_rowid_', 'oid') if key not in names), None)
    if rowid is None:
        primary = [row for row in info if row[5]]
        indexed_primary = any(row[3] == 'pk' for row in db.execute('PRAGMA index_list(' + quoted + ')'))
        if len(primary) == 1 and primary[0][2].upper() == 'INTEGER' and not indexed_primary:
            rowid = primary[0][1]
        else:
            raise DashboardDurabilityError('Recovery table shadows every rowid name.')
    return rowid


def _table_groups(db, name, columns, info):
    fields = ','.join(map(_identifier, columns))
    quoted = _identifier(name)
    without_rowid = next(row[4] for row in db.execute('PRAGMA table_list') if row[1] == name and row[0] == 'main')
    if without_rowid:
        primary = [row[1] for row in sorted(info, key=lambda row: row[5]) if row[5]]
        positions = [columns.index(column) for column in primary]
        if not primary:
            raise DashboardDurabilityError('Recovery table has no stable primary key.')
        groups = {}
        query = 'SELECT ' + fields + ' FROM ' + quoted + ' ORDER BY ' + ','.join(map(_identifier, primary))
        for row in db.execute(query):
            bucket = _key([row[index] for index in positions])
            groups.setdefault(bucket, []).append(tuple(row))
        return [('key-' + str(bucket), columns, groups[bucket]) for bucket in sorted(groups)]
    rowid = rowid_column(db, name)
    groups = {}
    insert_columns = columns if rowid in columns else [rowid, *columns]
    query = 'SELECT ' + _identifier(rowid) + ',' + fields + ' FROM ' + quoted + ' ORDER BY ' + _identifier(rowid)
    for row in db.execute(query):
        window = row[0] // ROWID_WINDOW
        values = tuple(row)[1:] if rowid in columns else tuple(row)
        groups.setdefault(window, []).append(values)
    return [('rowid-' + str(window), insert_columns, rows) for window, rows in groups.items()]


def encode_parts(db):
    """Return ``(head_fields, parts_by_hash)`` without changing the database.

    Part identities include stable table/range/segment comments. Repeated large
    values therefore cannot produce duplicate hashes in a manifest. The decoder
    joins SQL before executing it, including tokens spanning several parts.
    """
    parts = {}
    order = []
    image_hash = hashlib.sha256()
    raw_total = compressed_total = 0

    def add_group(context, tokens):
        nonlocal raw_total, compressed_total
        segment = 0
        buffer = bytearray()

        def flush():
            nonlocal raw_total, compressed_total, segment
            if not buffer:
                return
            descriptor = json.dumps([context, segment], ensure_ascii=True, separators=(',', ':'))
            prefix = ('\n-- dashboard fragment ' + hashlib.sha256(descriptor.encode()).hexdigest() + '\n').encode()
            raw = prefix + bytes(buffer)
            if len(raw) > MAX_PART_RAW:
                raise DashboardDurabilityError('Recovery SQL token exceeds its part limit.')
            payload = zlib.compress(raw)
            digest = hashlib.sha256(raw).hexdigest()
            if digest in parts:
                raise DashboardDurabilityError('Recovery generated duplicate part identities.')
            parts[digest] = {'_id': digest, 'payload': payload, 'raw_bytes': len(raw)}
            order.append(digest)
            image_hash.update(raw)
            raw_total += len(raw)
            compressed_total += len(payload)
            if raw_total > MAX_RAW or compressed_total > MAX_COMPRESSED:
                raise DashboardDurabilityError('Dashboard recovery image exceeds its safe size limit.')
            segment += 1
            buffer.clear()

        for token in tokens:
            encoded = token.encode('utf-8')
            if len(encoded) > MAX_PART_RAW - 128:
                raise DashboardDurabilityError('Recovery SQL token exceeds its part limit.')
            if len(buffer) + len(encoded) > MAX_PART_RAW - 128:
                flush()
            buffer.extend(encoded)
        flush()

    schema = list(db.execute("SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY type,name"))
    tables = [(name, sql) for kind, name, sql in schema if kind == 'table' and name != 'sqlite_sequence']
    add_group('begin', ['BEGIN TRANSACTION;\n'])
    for name, definition in tables:
        if definition.upper().startswith('CREATE VIRTUAL TABLE'):
            raise DashboardDurabilityError('Virtual recovery tables need an explicit encoding contract.')
        add_group(['schema', name], [definition + ';\n'])
    for name, definition in tables:
        info = list(db.execute('PRAGMA table_xinfo(' + _identifier(name) + ')'))
        columns = [row[1] for row in info if row[6] == 0]
        for group, insert_columns, rows in _table_groups(db, name, columns, info):
            def tokens():
                for row in rows:
                    yield from _row_tokens(db, name, insert_columns, row)
            add_group(['rows', name, group], tokens())
    if any(name == 'sqlite_sequence' for kind, name, sql in schema):
        tokens = ['DELETE FROM sqlite_sequence;\n']
        for row in db.execute('SELECT name,seq FROM sqlite_sequence ORDER BY name'):
            tokens.extend(_row_tokens(db, 'sqlite_sequence', ['name', 'seq'], tuple(row)))
        add_group('sequence', tokens)
    for kind, name, definition in schema:
        if kind in ('index', 'trigger', 'view'):
            add_group([kind, name], [definition + ';\n'])
    add_group('commit', ['COMMIT;\n'])
    return {'format': 2, 'parts': order, 'sha256': image_hash.hexdigest(),
            'raw_bytes': raw_total, 'tables': table_counts(db)}, parts
