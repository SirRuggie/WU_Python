"""Verify a dashboard recovery image using only an exported BSON fixture/dump."""
import gzip
import struct

from bson import BSON

from utils.cwl_dashboard_state import (
    DashboardDurabilityError, DashboardPartMissing, decode, image_part_hashes,
)
from utils.mongo_routes import DEFAULT_ROUTES


def documents(path):
    with gzip.open(path, 'rb') as stream:
        while header := stream.read(4):
            if len(header) != 4:
                raise ValueError('Truncated BSON header')
            length = struct.unpack('<i', header)[0]
            if not 5 <= length <= 16 * 1024 * 1024:
                raise ValueError('Invalid BSON length')
            raw = header + stream.read(length - 4)
            if len(raw) != length:
                raise ValueError('Truncated BSON document')
            yield BSON(raw).decode()


def verify_dashboard_dump(dump, *, namespace=None, databases=None):
    """Require the routed head when its database belongs to the export scope."""
    namespace = namespace or DEFAULT_ROUTES['cwl_dashboard_state']
    scope = {namespace.database} if databases is None else set(databases)
    if namespace.database not in scope:
        return 0
    path = dump / namespace.database / (namespace.collection + '.bson.gz')
    if not path.is_file():
        raise DashboardDurabilityError('Dashboard recovery collection is missing from export.')
    heads = [document for document in documents(path)
             if document.get('_id') == 'warriors-united-dashboard']
    if len(heads) != 1:
        raise DashboardDurabilityError('Dashboard recovery head is missing or duplicated in export.')
    head = heads[0]
    parts = None
    if head.get('format') == 2:
        hashes = set(image_part_hashes(head))
        parts = {document['_id']: document for document in documents(path)
                 if isinstance(document.get('_id'), str) and document['_id'] in hashes}
    db = decode(head) if parts is None else decode(head, parts)
    db.close()
    return 1


def verify_export(export, *, namespace=None, databases=None):
    """Export once more only when the logical image is missing a part."""
    for attempt in range(2):
        try:
            return verify_dashboard_dump(export(), namespace=namespace, databases=databases)
        except DashboardPartMissing:
            if attempt:
                raise
    raise DashboardPartMissing('Dashboard recovery parts are unavailable.')
