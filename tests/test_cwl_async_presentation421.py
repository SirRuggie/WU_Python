"""Presentation reads and expensive rendering stay off the request event loop."""

import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from cwl_web import participation_display
from cwl_web.store import Store


class ParticipationResponseTests(unittest.IsolatedAsyncioTestCase):
    async def test_response_decoration_is_query_only_and_off_event_loop(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        store = Store(str(Path(temporary.name) / 'fixture.sqlite'))
        self.addAsyncCleanup(store.close_writer)
        with store.tx() as db:
            sid = db.execute("INSERT INTO seasons(label) VALUES ('2026-10')").lastrowid
        with store.read() as db:
            before = list(db.iterdump())
        original = participation_display.decorate_participation_payload
        threads = []

        def decorate(db, sid, payload):
            threads.append(threading.get_ident())
            self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0], 1)
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("UPDATE seasons SET label='write forbidden' WHERE id=?", (sid,))
            return original(db, sid, payload)

        payload = {'cycle': '2026-10', 'accounts': [
            {'tag': '#P2Y', 'source_status': 'waiting', 'source_complete': False},
        ]}
        with patch.object(participation_display, 'decorate_participation_payload', side_effect=decorate), patch(
            'cwl_web.app._sid', return_value=sid
        ), patch('cwl_web.app._store', return_value=store):
            response = await participation_display.participation_json_response(object(), payload)
            self.assertEqual(response.status, 200)
            self.assertTrue(json.loads(response.text)['accounts'][0]['display_status'])
        self.assertEqual(len(threads), 1)
        self.assertNotEqual(threads[0], threading.get_ident())
        with store.read() as db:
            self.assertEqual(list(db.iterdump()), before)
