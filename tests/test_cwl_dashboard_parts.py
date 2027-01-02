import sqlite3

from utils.cwl_dashboard_parts import encode_parts
from utils.cwl_dashboard_state import decode, encode, MAX_PART_RAW


def fixture():
    db = sqlite3.connect(':memory:')
    db.executescript('''
      CREATE TABLE seasons(id INTEGER PRIMARY KEY AUTOINCREMENT,label TEXT);
      CREATE TABLE signups(tag TEXT PRIMARY KEY);
      CREATE TABLE roster_entries(id INTEGER PRIMARY KEY,tag TEXT,note BLOB,value REAL);
      CREATE INDEX entries_tag ON roster_entries(tag);
      CREATE TABLE audit(tag TEXT);
      CREATE TRIGGER audit_entry AFTER INSERT ON roster_entries BEGIN INSERT INTO audit VALUES(new.tag); END;
      CREATE TABLE keyed(a TEXT,b INTEGER,data BLOB,PRIMARY KEY(a,b)) WITHOUT ROWID;
      INSERT INTO seasons(label) VALUES('Fixture');
      INSERT INTO signups VALUES('#P2Y');
      INSERT INTO roster_entries VALUES(-401,'negative',X'FF00',1.23456789012345);
      INSERT INTO roster_entries VALUES(0,'zero',NULL,5);
      INSERT INTO roster_entries VALUES(9999,'sparse',X'0102',NULL);
      INSERT INTO keyed VALUES('quote''text',-1,X'00FF');
    ''')
    return db


def contents(db):
    schema = list(db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"))
    tables = [row[1] for row in schema if row[0] == 'table']
    return schema, {name: sorted(map(repr, db.execute('SELECT * FROM "' + name + '"'))) for name in tables}


def test_round_trip_schema_rows_sequences_indexes_and_triggers():
    db = fixture()
    one = decode(encode(db))
    head, parts = encode_parts(db)
    two = decode(head, parts)
    assert contents(db) == contents(one) == contents(two)
    assert encode_parts(db) == (head, parts)
    two.execute("INSERT INTO roster_entries(id,tag) VALUES(20,'new')")
    assert two.execute("SELECT COUNT(*) FROM audit WHERE tag='new'").fetchone()[0] == 1
    for item in (db, one, two):
        item.close()


def test_fixed_negative_sparse_windows_and_key_buckets_stay_local():
    db = fixture()
    before, parts = encode_parts(db)
    db.execute('DELETE FROM roster_entries WHERE id=-401')
    after, changed = encode_parts(db)
    assert len(set(before['parts']) - set(after['parts'])) == 1
    db.execute("UPDATE keyed SET data=X'AAAA' WHERE a='quote''text'")
    last, _ = encode_parts(db)
    assert len(set(after['parts']) - set(last['parts'])) == 1
    db.close()


def test_large_typed_literals_have_bounded_unique_nonempty_parts():
    db = fixture()
    text = "🙂'\n" * 140000
    blob = bytes(range(256)) * 2200
    db.execute('INSERT INTO keyed VALUES(?,?,?)', (text, 12, blob))
    head, parts = encode_parts(db)
    assert len(parts) == len(head['parts'])
    assert all(0 < part['raw_bytes'] <= MAX_PART_RAW for part in parts.values())
    restored = decode(head, parts)
    assert restored.execute('SELECT a,b,data FROM keyed WHERE b=12').fetchone() == (text, 12, blob)
    restored.close()
    db.close()


def test_generated_columns_and_rowid_words_inside_default():
    db = fixture()
    db.executescript("CREATE TABLE generated(a INTEGER,b INTEGER GENERATED ALWAYS AS (a*2)); INSERT INTO generated(a) VALUES(3); CREATE TABLE wording(value TEXT DEFAULT 'WITHOUT ROWID'); INSERT INTO wording DEFAULT VALUES;")
    head, parts = encode_parts(db)
    restored = decode(head, parts)
    assert restored.execute('SELECT * FROM generated').fetchall() == [(3,6)]
    assert restored.execute('SELECT * FROM wording').fetchone()[0] == 'WITHOUT ROWID'
    restored.close()
    db.close()


def test_literal_tree_depth_for_large_text():
    db = fixture()
    large = 'x' * (17 * 1024 * 1024)
    db.execute('INSERT INTO keyed VALUES(?,?,?)', (large, 2, b''))
    head, parts = encode_parts(db)
    restored = decode(head, parts)
    assert restored.execute('SELECT a FROM keyed WHERE b=2').fetchone()[0] == large
    restored.close()
    db.close()



def test_embedded_nul_preserves_sqlite_text_in_format_two():
    db = fixture()
    original = ('before\x00after', b'\xff\x00')
    db.execute('INSERT INTO keyed VALUES(?,?,?)', (original[0], 3, original[1]))
    head, parts = encode_parts(db)
    legacy = decode(encode(db))
    restored = decode(head, parts)
    query = 'SELECT a,data FROM keyed WHERE b=3'
    try:
        assert db.execute(query).fetchone() == restored.execute(query).fetchone() == original
        assert legacy.execute(query).fetchone() == ('before', original[1])
    finally:
        restored.close()
        legacy.close()
        db.close()


def test_rowid_boundary_and_shadowed_name_partition_stability():
    db = fixture()
    db.execute('CREATE TABLE boundaries(rowid TEXT,value INTEGER)')
    for identity in (-400, -399, -1, 199, 200, 399, 400, 9223372036854775807):
        db.execute('INSERT INTO boundaries(_rowid_,rowid,value) VALUES(?,?,?)', (identity, 'shadow', identity))
    before, _ = encode_parts(db)
    db.execute('DELETE FROM boundaries WHERE _rowid_=-399')
    after, parts = encode_parts(db)
    assert len(set(before['parts']) - set(after['parts'])) == 1
    restored = decode(after, parts)
    assert restored.execute('SELECT rowid,value FROM boundaries ORDER BY value').fetchall() == db.execute('SELECT rowid,value FROM boundaries ORDER BY value').fetchall()
    restored.close()
    db.close()


def test_sparse_implicit_rowids_and_aliases_survive_repeat_encoding():
    db = fixture()
    db.executescript('CREATE TABLE implicit(value TEXT); CREATE TABLE aliased(rowid TEXT,value TEXT);')
    for identity in (-601, 201, 601):
        db.execute('INSERT INTO implicit(rowid,value) VALUES(?,?)', (identity, 'value'))
        db.execute('INSERT INTO aliased(_rowid_,rowid,value) VALUES(?,?,?)', (identity, 'shadow', 'value'))
    head, parts = encode_parts(db)
    restored = decode(head, parts)
    assert restored.execute('SELECT rowid,value FROM implicit ORDER BY rowid').fetchall() == db.execute('SELECT rowid,value FROM implicit ORDER BY rowid').fetchall()
    assert restored.execute('SELECT _rowid_,rowid,value FROM aliased ORDER BY _rowid_').fetchall() == db.execute('SELECT _rowid_,rowid,value FROM aliased ORDER BY _rowid_').fetchall()
    assert encode_parts(restored) == (head, parts)
    restored.close()
    db.close()


def test_real_infinities_and_full_precision_survive_round_trip():
    db = fixture()
    values = [float('inf'), float('-inf'), 1.2345678901234567]
    for index, value in enumerate(values):
        db.execute('INSERT INTO roster_entries(id,value) VALUES(?,?)', (1000 + index, value))
    head, parts = encode_parts(db)
    restored = decode(head, parts)
    assert restored.execute('SELECT value,typeof(value) FROM roster_entries WHERE id BETWEEN 1000 AND 1002 ORDER BY id').fetchall() == [(value, 'real') for value in values]
    assert encode_parts(restored) == (head, parts)
    restored.close()
    db.close()


def test_integer_primary_key_alias_survives_all_hidden_name_shadows():
    db = fixture()
    db.executescript("CREATE TABLE shadowed(id INTEGER PRIMARY KEY,rowid TEXT,_rowid_ TEXT,oid TEXT); INSERT INTO shadowed VALUES(-201,'a','b','c'); INSERT INTO shadowed VALUES(601,'d','e','f');")
    head, parts = encode_parts(db)
    restored = decode(head, parts)
    assert restored.execute('SELECT * FROM shadowed ORDER BY id').fetchall() == db.execute('SELECT * FROM shadowed ORDER BY id').fetchall()
    assert encode_parts(restored) == (head, parts)
    restored.close()
    db.close()


def test_hot_reconcile_preserves_sparse_rowids_and_next_manifest():
    from utils.cwl_dashboard_state import reconcile_sqlite
    source = fixture()
    source.executescript('CREATE TABLE implicit(value TEXT); CREATE TABLE alias(rowid TEXT,value TEXT); CREATE TABLE shadow(id INTEGER PRIMARY KEY,rowid TEXT,_rowid_ TEXT,oid TEXT);')
    for identity in (-601, 201, 601):
        source.execute('INSERT INTO implicit(rowid,value) VALUES(?,?)', (identity, 'value'))
        source.execute('INSERT INTO alias(_rowid_,rowid,value) VALUES(?,?,?)', (identity, 'shadow', 'value'))
        source.execute('INSERT INTO shadow VALUES(?,?,?,?)', (identity, 'a', 'b', 'c'))
    head, parts = encode_parts(source)
    recovered = decode(head, parts)
    target = decode(head, parts)
    target.execute('DELETE FROM implicit')
    target.execute("INSERT INTO implicit VALUES('unconfirmed')")
    reconcile_sqlite(target, recovered)
    assert target.execute('SELECT rowid,value FROM implicit').fetchall() == source.execute('SELECT rowid,value FROM implicit').fetchall()
    assert target.execute('SELECT _rowid_,rowid,value FROM alias').fetchall() == source.execute('SELECT _rowid_,rowid,value FROM alias').fetchall()
    assert encode_parts(target) == (head, parts)
    for db in (source, recovered, target):
        db.close()


def test_equal_sql_chunk_bodies_keep_distinct_stable_manifest_identities():
    """Repeated large values must still produce a manifest the reader accepts."""
    from collections import Counter
    import zlib

    db = fixture()
    value = b'x' * (2 * 1024 * 1024)
    db.execute('INSERT INTO keyed VALUES(?,?,?)', ('repeated chunks', 10, value))
    head, parts = encode_parts(db)
    raw = [zlib.decompress(parts[digest]['payload']) for digest in head['parts']]
    bodies = Counter(chunk.split(b'\n', 2)[2] for chunk in raw)
    assert max(bodies.values()) > 1, 'Fixture must contain equal SQL chunk bodies'
    assert len(head['parts']) == len(set(head['parts'])) == len(parts)
    assert len(raw) == len(set(raw))
    assert encode_parts(db) == (head, parts)
    restored = decode(head, parts)
    try:
        assert restored.execute('SELECT data FROM keyed WHERE b=10').fetchone() == (value,)
        assert encode_parts(restored) == (head, parts)
    finally:
        restored.close()
        db.close()
