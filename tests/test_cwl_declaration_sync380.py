"""Capture entry point writes only confirmed post-activation no-shows."""
import unittest
from unittest.mock import patch
import test_cwl_web_participation_sync as fixtures
from utils.cwl_declaration_misses import DeclarationMissStore


class DeclarationSyncTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.SyncTests.asyncSetUp
    asyncTearDown=fixtures.SyncTests.asyncTearDown
    auth=fixtures.SyncTests.auth
    call=fixtures.SyncTests.call
    signup=fixtures.SyncTests.signup
    revision=fixtures.SyncTests.revision
    setup_published=fixtures.SyncTests.setup_published
    set_group=fixtures.SyncTests.set_group
    set_war=fixtures.SyncTests.set_war
    sync=fixtures.SyncTests.sync
    base=fixtures.SyncTests.base

    async def prepare_absent(self):
        await self.setup_published()
        self.set_group([['#Y2Y']])
        members=['#Q2'+suffix for suffix in ('00','02','08','09','20','22','28','29','80','82','88','89','90','92','98')]
        self.league.groups['#C2Y']['clans'][0]['members']=[{'tag':tag} for tag in members]
        self.set_war('#Y2Y')
        self.league.wars['#Y2Y']['clan']=fixtures.side('#C2Y',[fixtures.member(tag,(1,)) for tag in members])
        self.league.wars['#Y2Y']['end_time']='20261012T000000.000Z'

    def count(self):
        with self.app['store'].read() as db:
            return DeclarationMissStore(db).summaries(['#P2Y'],history=True)['#P2Y']

    async def test_confirmed_no_show_records_once_and_removed_record_stays_removed(self):
        await self.prepare_absent()
        with patch.dict('os.environ',{'CWL_STRIKES_EFFECTIVE_AT':'2026-10-01T00:00:00+00:00'}):
            self.assertEqual((await self.sync()).status,200)
            self.assertEqual(self.count()['count'],1)
            self.assertEqual((await self.sync()).status,200)
            self.assertEqual(len(self.count()['items']),1)
            with self.app['store'].tx() as db:
                DeclarationMissStore(db).remove('2026-10','#P2Y',1,'Staff approved','123')
            self.assertEqual((await self.sync()).status,200)
            self.assertEqual(self.count()['count'],0)
            self.assertEqual(len(self.count()['items']),1)

    async def test_historical_war_end_never_creates_record(self):
        await self.prepare_absent()
        with patch.dict('os.environ',{'CWL_STRIKES_EFFECTIVE_AT':'2026-12-01T00:00:00+00:00'}):
            self.assertEqual((await self.sync()).status,200)
            self.assertEqual(self.count()['items'],[])

    async def test_partial_group_never_creates_record(self):
        await self.prepare_absent()
        self.league.groups['#C2Y']['rounds'].append({'war_tags':['#Y2Q']})
        self.league.fail_wars.add('#Y2Q')
        with patch.dict('os.environ',{'CWL_STRIKES_EFFECTIVE_AT':'2026-10-01T00:00:00+00:00'}):
            self.assertEqual((await self.sync()).status,200)
            self.assertEqual(self.count()['items'],[])

    async def test_partial_group_roster_with_complete_wars_never_records_miss(self):
        await self.prepare_absent()
        self.league.groups['#C2Y']['clans'][0]['members']=[]
        with patch.dict('os.environ',{'CWL_STRIKES_EFFECTIVE_AT':'2026-10-01T00:00:00+00:00'}):
            self.assertEqual((await self.sync()).status,200)
            self.assertEqual(self.count()['items'],[])
