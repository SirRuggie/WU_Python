"""January Main eligibility, selection, cooldown and explicit delivery safeguards."""
from copy import deepcopy
import asyncio
import json
import unittest
from unittest.mock import patch

from utils.cwl_main_bonuses import applies, selection, announcement_pages
from utils.cwl_bonus_raffle_store import RaffleStore
import test_cwl_main_bonus_preview as fixtures
from test_cwl_web_announcements import Transport, MAIN_CHANNEL, FOREIGN_CHANNEL


class SelectionTests(unittest.TestCase):
    def accounts(self):
        return [{'tag': f'#P{x}Y', 'player_name': f'Player{x}', 'stars': 15-x,
                 'destruction': 500-x, 'attacks': 5, 'main_cooldown': {}}
                for x in range(6)]

    def test_count_one_two_three_and_four_preserves_top_priority(self):
        for slots in (1, 2, 3, 4, 20):
            top, ties, draw = selection(self.accounts(), slots, resolve=True, legacy=True)
            self.assertEqual(len(top), min(3, slots))
            self.assertEqual([row['rank'] for row in top], list(range(1, min(3, slots)+1)))
            self.assertEqual([row['tag'] for row in top], [f'#P{x}Y' for x in range(min(3, slots))])
            self.assertEqual(len(draw), min(max(0, slots-3), 3))
            self.assertEqual(len({row['tag'] for row in top+draw}), len(top+draw))

    def test_full_tie_only_samples_boundary_group_and_cooldown_keeps_top(self):
        accounts = self.accounts()
        accounts[0]['main_cooldown'] = {'three_cycle_cooldown': True}
        accounts[3].update(stars=accounts[2]['stars'], destruction=accounts[2]['destruction'])
        top, ties, pool = selection(accounts, 4, legacy=True)
        self.assertEqual(len(top), 2)
        self.assertEqual({row['tag'] for row in ties[0]['accounts']}, {'#P2Y', '#P3Y'})
        self.assertEqual(ties[0]['spots'], 1)
        with patch('utils.cwl_main_bonuses.secrets.SystemRandom') as random:
            random.return_value.sample.side_effect = lambda rows, count: rows[-count:]
            top, ties, draw = selection(accounts, 4, resolve=True, legacy=True)
        self.assertEqual(top[0]['tag'], '#P0Y')
        self.assertEqual(top[2]['tag'], '#P3Y')
        self.assertNotIn(top[2]['tag'], [row['tag'] for row in draw])
        self.assertEqual(ties[0]['winners'], ['#P3Y'])

    def test_tied_accounts_that_all_fit_get_saved_random_rank_order(self):
        accounts=self.accounts()[:3]
        accounts[1].update(stars=accounts[0]['stars'],destruction=accounts[0]['destruction'])
        top,ties,pool=selection(accounts,3,legacy=True)
        self.assertEqual([row['tag'] for row in top],['#P2Y'])
        self.assertEqual(top[0]['rank'],3)
        self.assertEqual(ties[0]['spots'],2)
        with patch('utils.cwl_main_bonuses.secrets.SystemRandom') as random:
            random.return_value.sample.side_effect=lambda rows,count:list(reversed(rows))[:count]
            top,ties,draw=selection(accounts,3,resolve=True,legacy=True)
        self.assertEqual([(row['tag'],row['rank']) for row in top],[('#P1Y',1),('#P0Y',2),('#P2Y',3)])
        self.assertEqual(ties[0]['winners'],['#P1Y','#P0Y'])
        self.assertEqual(draw,[])

    def test_missing_or_old_month_never_uses_new_rules(self):
        for cycle in ('2026-12', None, '', '2027-1', '2027-13'):
            self.assertFalse(applies(cycle))
        self.assertTrue(applies('2027-01'))


class JanuaryRouteTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.PreviewRouteTests.asyncSetUp
    asyncTearDown = fixtures.PreviewRouteTests.asyncTearDown
    auth = fixtures.PreviewRouteTests.auth
    call = fixtures.PreviewRouteTests.call
    revision = fixtures.PreviewRouteTests.revision
    signup = fixtures.PreviewRouteTests.signup
    setup_published = fixtures.PreviewRouteTests.setup_published
    tags = fixtures.PreviewRouteTests.tags
    ready = fixtures.PreviewRouteTests.ready
    dump = fixtures.PreviewRouteTests.dump

    @property
    def base(self):
        return f'/seasons/{self.sid}/bonus-raffle'

    async def january(self):
        await self.ready(saved_details=True)
        with self.app['store'].tx() as db:
            for table in ('participation_sync_settings', 'participation_source_results',
                          'participation_group_observations', 'participation_war_observations',
                          'bonus_allowance_leagues', 'bonus_allowance_wars', 'bonus_main_war_details'):
                db.execute(f"UPDATE {table} SET cycle='2027-01' WHERE season_id=?", (self.sid,))
            db.execute("UPDATE participation_group_observations SET season='2027-01' WHERE season_id=?", (self.sid,))
            # Detail payload binds season to the new CWL month.
            for row in db.execute('SELECT war_tag,evidence_json FROM bonus_main_war_details').fetchall():
                details=json.loads(row['evidence_json'])
                details['season']='2027-01'
                db.execute('UPDATE bonus_main_war_details SET evidence_json=? WHERE war_tag=?', (json.dumps(details), row['war_tag']))
        self.transport = Transport()
        async def send_components(channel, payload, nonce, files=()):
            self.transport.calls.append((channel, payload, nonce))
            if self.transport.failure:
                raise self.transport.failure
            return str(900000000000000000+len(self.transport.calls))
        self.transport.send_components=send_components
        self.app['announcement_transport']=self.transport

    async def state(self):
        response=await self.call('GET', self.base, self.owner)
        self.assertEqual(response.status,200,await response.text())
        return await response.json()

    async def preview(self):
        response=await self.call('POST',self.base+'/preview',self.owner,
                                 json={'pool':'main','clan_tag':'#C2Y','slots':4})
        self.assertEqual(response.status,200,await response.text())
        return await response.json()

    async def test_channel_only_payload_keeps_saved_unused_months(self):
        await self.january()
        before = await self.state()
        response = await self.call('PATCH', self.base + '/main-settings', self.owner,
                                   json={'clan_tag': '#C2Y', 'channel_id': MAIN_CHANNEL,
                                         'revision': before['revision']})
        self.assertEqual(response.status, 200, await response.text())
        setting = (await response.json())['main_settings'][0]
        self.assertEqual(setting['months'], before['main_settings'][0]['months'])
        self.assertEqual(setting['channel_id'], MAIN_CHANNEL)

    async def test_member_minimum_is_public_read_only_and_failure_keeps_assignments(self):
        from unittest.mock import AsyncMock
        import sqlite3
        await self.january()
        assignments = {'published': True, 'accounts': [{'tag': '#P2Y', 'pool': 'main'}]}
        for failed in (False, True):
            before = self.dump()
            with patch('utils.cwl_member_service.assignment_view', return_value=deepcopy(assignments)), \
                 patch('cwl_web.roster_locations.background_enrich', new=AsyncMock()), \
                 patch.object(RaffleStore, 'policies', side_effect=sqlite3.OperationalError('fixture') if failed else None,
                              return_value={'main': 7, 'lazy': None}):
                response = await self.call('GET', f'/seasons/{self.sid}/my-assignments', self.owner)
            self.assertEqual(response.status, 200, await response.text())
            result = await response.json()
            self.assertEqual(result['main_minimum_attacks'], None if failed else 7)
            self.assertEqual(set(result), {'published', 'accounts', 'main_minimum_attacks'})
            self.assertEqual(self.dump(), before)

    async def test_member_minimum_omitted_outside_published_main_scope(self):
        from unittest.mock import AsyncMock
        await self.january()
        for published, pool in ((False, 'main'), (False, 'lazy'), (True, 'lazy')):
            assignments = {'published': published, 'accounts': [{'tag': '#P2Y', 'pool': pool}]}
            before = self.dump()
            with patch('utils.cwl_member_service.assignment_view', return_value=deepcopy(assignments)), \
                 patch('cwl_web.roster_locations.background_enrich', new=AsyncMock()), \
                 patch.object(RaffleStore, 'policies') as policies:
                response = await self.call('GET', f'/seasons/{self.sid}/my-assignments', self.owner)
            self.assertEqual(response.status, 200, await response.text())
            result = await response.json()
            self.assertNotIn('main_minimum_attacks', result)
            self.assertEqual(set(result), set(assignments))
            policies.assert_not_called()
            self.assertEqual(self.dump(), before)

    async def test_pending_legacy_main_snapshot_revalidates_without_reroll(self):
        from cwl_web.bonus_raffle import _state
        from utils import cwl_main_bonuses
        await self.january()
        with self.app['store'].tx() as db:
            owner = RaffleStore(db, self.sid)
            view = owner.enrich_view(_state(db, self.sid))
            preview = owner.main_preview(view, '#C2Y', 4, legacy=True)
            top, ties, winners = cwl_main_bonuses.selection(preview['eligible'], preview['available'], resolve=True, legacy=True)
            snapshot = {**preview, 'winners': top + winners, 'top_three': top,
                        'tie_draws': ties, 'draw_winners': winners}
            draw_id = db.execute("INSERT INTO bonus_raffle_draws(season_id,cycle,pool,clan_tag,snapshot_json,created_by,created_at) VALUES (?,'2027-01','main','#C2Y',?,'fixture','now')",
                                 (self.sid, json.dumps(snapshot))).lastrowid
        with patch('utils.cwl_main_bonuses.selection', wraps=cwl_main_bonuses.selection) as select:
            response = await self.call('POST', self.base + f'/{draw_id}/approve', self.owner, json={})
        self.assertEqual(response.status, 200, await response.text())
        saved = (await response.json())['draws'][0]
        with self.app['store'].read() as db:
            self.assertEqual(RaffleStore(db, self.sid).get(draw_id)['snapshot'], snapshot)
        self.assertTrue(all(not call.kwargs.get('resolve') for call in select.call_args_list))
        self.assertIn('Top 3', saved['messages'][0])

    async def test_january_cached_evidence_draw_is_stable_approval_and_blank_channel_blocks_send(self):
        await self.january()
        before=self.dump()
        preview=await self.preview()
        self.assertEqual(preview['blocking_reasons'],[],preview)
        self.assertEqual(preview['rules_version'],5)
        self.assertEqual(preview['top_three'][0]['destruction'],500)
        self.assertEqual(self.dump(),before)
        body={'pool':'main','clan_tag':'#C2Y','slots':4,'fingerprint':preview['fingerprint']}
        response=await self.call('POST',self.base+'/draw',self.owner,json=body)
        self.assertEqual(response.status,200,await response.text())
        draw=(await response.json())['draws'][0]
        self.assertEqual(draw['snapshot']['winners'][0]['award_type'],'everyone')
        response=await self.call('POST',self.base+'/draw',self.owner,json=body)
        self.assertEqual((await response.json())['draws'][0]['snapshot'],draw['snapshot'])
        response=await self.call('POST',self.base+f"/{draw['id']}/approve",self.owner,json={})
        self.assertEqual(response.status,200,await response.text())
        response=await self.call('POST',self.base+f"/{draw['id']}/send",self.owner,json={'channel_id':MAIN_CHANNEL})
        self.assertEqual(response.status,409,await response.text())
        self.assertEqual(self.transport.calls,[])

    async def test_exclusion_requires_reason_and_undo_audit_then_locks_after_saved_draw(self):
        await self.january()
        revision=(await self.state())['revision']
        response=await self.call('PATCH',self.base+'/main-exclusion',self.owner,
                                 json={'tag':'#P2Y','reason':' ','revision':revision})
        self.assertEqual(response.status,409)
        response=await self.call('PATCH',self.base+'/main-exclusion',self.owner,
                                 json={'tag':'#P2Y','reason':'Repeated sabotage','revision':revision})
        self.assertEqual(response.status,200,await response.text())
        state=await response.json()
        self.assertEqual(state['accounts'][0]['main_exclusion']['reason'],'Repeated sabotage')
        self.assertFalse((await self.preview())['eligible'])
        response=await self.call('PATCH',self.base+'/main-exclusion',self.owner,
                                 json={'tag':'#P2Y','reason':'','revision':state['revision']})
        self.assertEqual(response.status,200,await response.text())
        with self.app['store'].read() as db:
            audit=db.execute("SELECT * FROM bonus_audit WHERE action='main_exclusion'").fetchall()
            self.assertEqual(len(audit),2)
            self.assertTrue(audit[0]['actor_id'])
        preview=await self.preview()
        response=await self.call('POST',self.base+'/draw',self.owner,
                                 json={'pool':'main','clan_tag':'#C2Y','slots':4,'fingerprint':preview['fingerprint']})
        state=await response.json()
        response=await self.call('PATCH',self.base+'/main-exclusion',self.owner,
                                 json={'tag':'#P2Y','reason':'later','revision':state['revision']})
        self.assertEqual(response.status,409)

    async def test_saved_channel_validated_and_only_winners_may_be_mentioned_with_receipts(self):
        await self.january()
        revision=(await self.state())['revision']
        before=self.dump()
        invalid={'clan_tag':'#C2Y','months':2,'channel_id':FOREIGN_CHANNEL,'revision':revision}
        response=await self.call('PATCH',self.base+'/main-settings',self.owner,json=invalid)
        self.assertEqual(response.status,503)
        self.assertEqual(self.dump(),before)
        response=await self.call('PATCH',self.base+'/main-settings',self.owner,
                                 json={**invalid,'channel_id':MAIN_CHANNEL})
        self.assertEqual(response.status,200,await response.text())
        preview=await self.preview()
        response=await self.call('POST',self.base+'/draw',self.owner,
                                 json={'pool':'main','clan_tag':'#C2Y','slots':4,'fingerprint':preview['fingerprint']})
        draw=(await response.json())['draws'][0]
        response=await self.call('POST',self.base+f"/{draw['id']}/approve",self.owner,json={})
        self.assertEqual(response.status,200,await response.text())
        response=await self.call('POST',self.base+f"/{draw['id']}/send",self.owner,json={'channel_id':MAIN_CHANNEL})
        self.assertEqual(response.status,200,await response.text())
        saved=(await response.json())['draws'][0]
        self.assertEqual(saved['delivery']['status'],'sent')
        payload=self.transport.calls[0][1]
        self.assertIn('Bonus · enough for everyone',payload['content'])
        self.assertNotIn('Excluded',payload['content'])
        self.assertEqual(payload['allowed_mentions']['parse'],[])
        self.assertEqual(payload['allowed_mentions']['roles'],[])
        self.assertTrue(set(payload['allowed_mentions']['users']) <= {str(row['user_id']) for row in saved['snapshot']['winners'] if row.get('user_id')})
        count=len(self.transport.calls)
        await self.call('POST',self.base+f"/{draw['id']}/send",self.owner,json={'channel_id':MAIN_CHANNEL})
        self.assertEqual(len(self.transport.calls),count)

    async def test_changed_evidence_blocks_approval_without_rerolling(self):
        await self.january()
        preview=await self.preview()
        response=await self.call('POST',self.base+'/draw',self.owner,
                                 json={'pool':'main','clan_tag':'#C2Y','slots':4,'fingerprint':preview['fingerprint']})
        draw=(await response.json())['draws'][0]
        with self.app['store'].tx() as db:
            db.execute('DELETE FROM bonus_main_war_details WHERE war_tag=?',(self.tags[0],))
        response=await self.call('POST',self.base+f"/{draw['id']}/approve",self.owner,json={})
        self.assertEqual(response.status,409,await response.text())
        saved=(await self.state())['draws'][0]
        self.assertEqual(saved['snapshot'],draw['snapshot'])
        self.assertIsNone(saved['approved_at'])

    async def test_approval_blocks_a_changed_effective_minimum_and_keeps_the_draw(self):
        await self.january()
        preview=await self.preview()
        response=await self.call('POST',self.base+'/draw',self.owner,
                                 json={'pool':'main','clan_tag':'#C2Y','slots':4,'fingerprint':preview['fingerprint']})
        draw=(await response.json())['draws'][0]
        with self.app['store'].tx() as db:
            RaffleStore(db,self.sid).save_policy('main',7)
        response=await self.call('POST',self.base+f"/{draw['id']}/approve",self.owner,json={})
        self.assertEqual(response.status,409,await response.text())
        self.assertIn('Minimum changed',await response.text())
        saved=(await self.state())['draws'][0]
        self.assertEqual(saved['snapshot'],draw['snapshot'])
        self.assertIsNone(saved['approved_at'])
        with self.app['store'].read() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM bonus_batches').fetchone()[0],0)

    async def test_cooldown_only_nonvoided_main_draws_year_boundary_and_zero(self):
        await self.january()
        preview=await self.preview()
        response=await self.call('POST',self.base+'/draw',self.owner,
                                 json={'pool':'main','clan_tag':'#C2Y','slots':4,'fingerprint':preview['fingerprint']})
        draw=(await response.json())['draws'][0]
        response=await self.call('POST',self.base+f"/{draw['id']}/approve",self.owner,json={})
        self.assertEqual(response.status,200,await response.text())
        with self.app['store'].tx() as db:
            owner=RaffleStore(db,self.sid)
            self.assertFalse(owner._legacy_main_sit_out('#P2Y','2027-02',2)['three_cycle_cooldown'])
            saved=deepcopy(draw['snapshot'])
            saved['winners'][0]['award_type']='draw'
            saved['cycle']='2026-12'
            db.execute('UPDATE bonus_raffle_draws SET cycle=?,snapshot_json=? WHERE id=?',
                       ('2026-12',json.dumps(saved),draw['id']))
            db.execute("UPDATE bonus_confirmations SET cycle='2026-12' WHERE tag='#P2Y'")
            db.execute("UPDATE bonus_main_draw_awards SET award_type='draw' WHERE tag='#P2Y'")
            for cycle,expected in [('2027-01',True),('2027-02',True),('2027-03',False)]:
                self.assertEqual(owner._legacy_main_sit_out('#P2Y',cycle,2)['three_cycle_cooldown'],expected)
            self.assertFalse(owner._legacy_main_sit_out('#P2Y','2027-01',0)['three_cycle_cooldown'])
            self.assertFalse(owner.sit_out('#P2Y','2027-01',3)['three_cycle_cooldown'])
            db.execute("UPDATE bonus_confirmations SET voided_at='fixture' WHERE tag='#P2Y'")
            self.assertFalse(owner._legacy_main_sit_out('#P2Y','2027-01',2)['three_cycle_cooldown'])
            # A replacement award is a different receipt, so it must not revive
            # the original draw's voided confirmation and cooldown.
            original=db.execute("SELECT * FROM bonus_confirmations WHERE tag='#P2Y'").fetchone()
            columns=[key for key in original.keys() if key not in ('id','voided_at','voided_by','void_reason')]
            db.execute('INSERT INTO bonus_confirmations('+','.join(columns)+') VALUES ('+','.join('?' for _ in columns)+')',
                       tuple(original[key] for key in columns))
            self.assertFalse(owner._legacy_main_sit_out('#P2Y','2027-01',2)['three_cycle_cooldown'])

    async def test_full_tie_saved_once_and_remaining_accounts_draw_without_duplicates(self):
        from utils.cwl_bonus_allowance import AllowanceStore
        from utils.cwl_working_roster import account_token, working_accounts
        await self.january()
        players=['#P2Y','#P8Y','#P9Y','#PPY','#PQY']
        totals=[15,14,10,10,8]
        with self.app['store'].tx() as db:
            for tag in players[1:]:
                db.execute("INSERT INTO signups(season_id,tag,user_id,pool,prefer_crystal_1_or_lower,player_name,town_hall) VALUES (?,?,'100','main',0,?,16)", (self.sid,tag,tag))
                db.execute("INSERT INTO roster_entries(season_id,tag,assigned_clan_tag,manual_weight,kept) VALUES (?,?,'#C2Y',150000,0)", (self.sid,tag))
            accounts=working_accounts(db,self.sid)
            for tag,total in zip(players,totals):
                db.execute('INSERT INTO participation_source_results(season_id,cycle,tag,attacks,stars,status,complete,checked_at,warning,roster_token) '
                           "VALUES (?,'2027-01',?,5,?,'complete',1,'now',NULL,?) "
                           'ON CONFLICT(season_id,cycle,tag) DO UPDATE SET stars=excluded.stars,roster_token=excluded.roster_token',
                           (self.sid,tag,total,account_token(accounts[tag])))
            db.execute('DELETE FROM bonus_main_war_details WHERE season_id=?',(self.sid,))
            owner=AllowanceStore(db,self.sid,'2027-01')
            for index,war_tag in enumerate(self.tags):
                war=fixtures.detailed_fixture(war_tag)
                war['season']='2027-01'
                for number,(tag,total) in enumerate(zip(players,totals)):
                    member=war['clan']['members'][number]
                    member['tag']=tag
                    war['opponent']['members'][number]['attacks'][0]['defender_tag']=tag
                    member['attacks'][0]['stars']=min(3,max(0,total-3*index))
                    # Both accounts on the Top-3 boundary tie fully.
                    member['attacks'][0]['destruction_percentage']=90 if total==10 else 100
                owner.capture_war(war_tag,war)
        preview=await self.preview()
        self.assertEqual(preview['blocking_reasons'],[],preview)
        self.assertEqual(len(preview['top_three']),4)
        self.assertEqual(preview['top_ties'],[])
        body={'pool':'main','clan_tag':'#C2Y','slots':4,'fingerprint':preview['fingerprint']}
        response=await self.call('POST',self.base+'/draw',self.owner,json=body)
        self.assertEqual(response.status,200,await response.text())
        draw=(await response.json())['draws'][0]
        snapshot=draw['snapshot']
        self.assertEqual(len(snapshot['top_three']),4)
        self.assertEqual(len(snapshot['draw_winners']),0)
        self.assertEqual(len(snapshot['tie_draws']),0)
        self.assertEqual(len({row['tag'] for row in snapshot['winners']}),4)
        response=await self.call('POST',self.base+'/draw',self.owner,json=body)
        self.assertEqual((await response.json())['draws'][0]['snapshot'],snapshot)
        response=await self.call('POST',self.base+f"/{draw['id']}/approve",self.owner,json={})
        self.assertEqual(response.status,200,await response.text())

    async def test_void_and_replacement_cannot_resurrect_old_draw_announcement(self):
        await self.january()
        state=await self.state()
        response=await self.call('PATCH',self.base+'/main-settings',self.owner,
                                 json={'clan_tag':'#C2Y','months':2,'channel_id':MAIN_CHANNEL,'revision':state['revision']})
        self.assertEqual(response.status,200,await response.text())
        preview=await self.preview()
        response=await self.call('POST',self.base+'/draw',self.owner,
                                 json={'pool':'main','clan_tag':'#C2Y','slots':4,'fingerprint':preview['fingerprint']})
        draw=(await response.json())['draws'][0]
        response=await self.call('POST',self.base+f"/{draw['id']}/approve",self.owner,json={})
        self.assertEqual(response.status,200,await response.text())
        with self.app['store'].tx() as db:
            original=db.execute("SELECT * FROM bonus_confirmations WHERE tag='#P2Y'").fetchone()
            db.execute("UPDATE bonus_confirmations SET voided_at='fixture' WHERE id=?",(original['id'],))
            columns=[key for key in original.keys() if key not in ('id','voided_at','voided_by','void_reason')]
            db.execute('INSERT INTO bonus_confirmations('+','.join(columns)+') VALUES ('+','.join('?' for _ in columns)+')',
                       tuple(original[key] for key in columns))
        response=await self.call('POST',self.base+f"/{draw['id']}/send",self.owner,json={'channel_id':MAIN_CHANNEL})
        self.assertEqual(response.status,409,await response.text())
        self.assertEqual(self.transport.calls,[])

    async def test_main_settings_carry_to_next_resolved_month_and_own_row_wins(self):
        await self.january()
        with self.app['store'].tx() as db:
            owner=RaffleStore(db,self.sid)
            owner.save_main_settings('#C2Y',4,MAIN_CHANNEL,'fixture')
            next_sid=db.execute("INSERT INTO seasons(label,status,signup_open) VALUES ('February 2027','draft',0)").lastrowid
            db.execute("INSERT INTO participation_sync_settings(season_id,cycle,enabled,updated_by,updated_at) VALUES (?,'2027-02',0,'fixture','now')",(next_sid,))
            db.execute("INSERT INTO lineup(season_id,tag) VALUES (?,'#C2Y')",(next_sid,))
            db.execute("INSERT INTO lineup_rules(season_id,tag,pool) VALUES (?,'#C2Y','main')",(next_sid,))
            following=RaffleStore(db,next_sid)
            inherited=next(row for row in following.main_settings() if row['tag']=='#C2Y')
            self.assertEqual((inherited['months'],inherited['channel_id']),(2,MAIN_CHANNEL))
            self.assertIsNone(db.execute('SELECT 1 FROM bonus_main_settings WHERE season_id=?',(next_sid,)).fetchone())
            following.save_main_settings('#C2Y',0,'','fixture')
            own=next(row for row in following.main_settings() if row['tag']=='#C2Y')
            self.assertEqual((own['months'],own['channel_id']),(2,''))

    async def test_uncertain_main_delivery_retains_receipt_and_never_retries(self):
        from extensions.cwl_discord_transport import AnnouncementUncertain
        await self.january()
        state=await self.state()
        response=await self.call('PATCH',self.base+'/main-settings',self.owner,
                                 json={'clan_tag':'#C2Y','months':2,'channel_id':MAIN_CHANNEL,'revision':state['revision']})
        self.assertEqual(response.status,200,await response.text())
        preview=await self.preview()
        response=await self.call('POST',self.base+'/draw',self.owner,
                                 json={'pool':'main','clan_tag':'#C2Y','slots':4,'fingerprint':preview['fingerprint']})
        draw=(await response.json())['draws'][0]
        response=await self.call('POST',self.base+f"/{draw['id']}/approve",self.owner,json={})
        self.assertEqual(response.status,200,await response.text())
        self.transport.failure=AnnouncementUncertain('fixture uncertain')
        response=await self.call('POST',self.base+f"/{draw['id']}/send",self.owner,json={'channel_id':MAIN_CHANNEL})
        self.assertEqual(response.status,200,await response.text())
        saved=(await response.json())['draws'][0]
        self.assertEqual(saved['delivery']['status'],'uncertain')
        self.transport.failure=None
        for retry in (False,True):
            response=await self.call('POST',self.base+f"/{draw['id']}/send",self.owner,json={'channel_id':MAIN_CHANNEL,'retry':retry})
            self.assertEqual(response.status,200,await response.text())
        self.assertEqual(len(self.transport.calls),1)

    async def test_unused_cooldown_does_not_block_approval_and_keeps_saved_winners(self):
        await self.january()
        preview=await self.preview()
        response=await self.call('POST',self.base+'/draw',self.owner,
                                 json={'pool':'main','clan_tag':'#C2Y','slots':4,'fingerprint':preview['fingerprint']})
        state=await response.json()
        draw=state['draws'][0]
        response=await self.call('PATCH',self.base+'/main-settings',self.owner,
                                 json={'clan_tag':'#C2Y','months':3,'channel_id':'','revision':state['revision']})
        self.assertEqual(response.status,200,await response.text())
        response=await self.call('POST',self.base+f"/{draw['id']}/approve",self.owner,json={})
        self.assertEqual(response.status,200,await response.text())
        self.assertEqual((await self.state())['draws'][0]['snapshot'],draw['snapshot'])

    async def test_status_requires_main_evidence_and_retains_explicit_no_show(self):
        await self.january()
        with self.app['store'].tx() as db:
            db.execute("INSERT INTO lineup_rules(season_id,tag,pool) VALUES (?,'#C2Y','lazy') "
                       "ON CONFLICT(season_id,tag) DO UPDATE SET pool='lazy'",(self.sid,))
        state=await self.state()
        self.assertNotIn('main_rules',state['accounts'][0])
        before=self.dump()
        response=await self.call('GET',f'/seasons/{self.sid}/bonus-status',self.owner)
        self.assertEqual(response.status,200,await response.text())
        summary=(await response.json())['pools']['main'][0]
        self.assertEqual(summary['results_state'],'not_checked')
        self.assertEqual(summary['meets_rule'],0)
        self.assertFalse(summary['active'])
        self.assertEqual(self.dump(),before)
        with self.app['store'].tx() as db:
            db.execute("UPDATE participation_source_results SET status='no_data',complete=0,attacks=NULL,stars=NULL WHERE season_id=? AND cycle='2027-01'",(self.sid,))
        self.assertTrue((await self.state())['accounts'][0]['source_no_show'])
        before=self.dump()
        response=await self.call('GET',f'/seasons/{self.sid}/bonus-status',self.owner)
        self.assertEqual(response.status,200,await response.text())
        summary=(await response.json())['pools']['main'][0]
        self.assertEqual(summary['results_state'],'captured')
        self.assertEqual(summary['meets_rule'],0)
        self.assertFalse(summary['active'])
        self.assertEqual(self.dump(),before)

    async def test_void_serializes_with_inflight_main_announcement(self):
        await self.january()
        state=await self.state()
        response=await self.call('PATCH',self.base+'/main-settings',self.owner,
                                 json={'clan_tag':'#C2Y','months':2,'channel_id':MAIN_CHANNEL,'revision':state['revision']})
        self.assertEqual(response.status,200,await response.text())
        preview=await self.preview()
        response=await self.call('POST',self.base+'/draw',self.owner,
                                 json={'pool':'main','clan_tag':'#C2Y','slots':4,'fingerprint':preview['fingerprint']})
        draw=(await response.json())['draws'][0]
        response=await self.call('POST',self.base+f"/{draw['id']}/approve",self.owner,json={})
        self.assertEqual(response.status,200,await response.text())
        state=await response.json()
        with self.app['store'].read() as db:
            confirmation=db.execute('SELECT confirmation_id FROM bonus_main_draw_awards WHERE draw_id=?',(draw['id'],)).fetchone()['confirmation_id']
        entered,release=asyncio.Event(),asyncio.Event()
        original=self.transport.send_components
        async def paused(channel,payload,nonce,files=()):
            entered.set()
            await release.wait()
            return await original(channel,payload,nonce,files)
        self.transport.send_components=paused
        task=asyncio.create_task(self.call('POST',self.base+f"/{draw['id']}/send",self.owner,json={'channel_id':MAIN_CHANNEL}))
        try:
            await asyncio.wait_for(entered.wait(),10)
            before=self.dump()
            response=await self.call('POST',f'/seasons/{self.sid}/bonuses/{confirmation}/void',self.owner,
                                     json={'revision':state['revision'],'reason':'Entered in error'})
            self.assertEqual(response.status,409,await response.text())
            self.assertEqual(self.dump(),before)
            with self.app['store'].read() as db:
                self.assertIsNone(db.execute('SELECT voided_at FROM bonus_confirmations WHERE id=?',(confirmation,)).fetchone()['voided_at'])
        finally:
            release.set()
            response=await task
        self.assertEqual(response.status,200,await response.text())
        state=await response.json()
        self.assertEqual(state['draws'][0]['delivery']['status'],'sent')
        self.assertEqual(len(self.transport.calls),1)
        response=await self.call('POST',f'/seasons/{self.sid}/bonuses/{confirmation}/void',self.owner,
                                 json={'revision':state['revision'],'reason':'Entered in error'})
        self.assertEqual(response.status,200,await response.text())

    async def approved_main(self):
        await self.january()
        state=await self.state()
        response=await self.call('PATCH',self.base+'/main-settings',self.owner,
                                 json={'clan_tag':'#C2Y','months':2,'channel_id':MAIN_CHANNEL,'revision':state['revision']})
        self.assertEqual(response.status,200,await response.text())
        preview=await self.preview()
        response=await self.call('POST',self.base+'/draw',self.owner,
                                 json={'pool':'main','clan_tag':'#C2Y','slots':4,'fingerprint':preview['fingerprint']})
        draw=(await response.json())['draws'][0]
        response=await self.call('POST',self.base+f"/{draw['id']}/approve",self.owner,json={})
        self.assertEqual(response.status,200,await response.text())
        return (await response.json())['draws'][0]

    async def test_cancelled_committed_reservation_becomes_uncertain_without_dispatch(self):
        from aiohttp import ServerDisconnectedError
        draw=await self.approved_main()
        store=self.app['store']
        original=store.run_tx
        async def cancel_after_claim(operation):
            result=await original(operation)
            if operation.__name__=='_send_transaction_3':
                raise asyncio.CancelledError
            return result
        with patch.object(store,'run_tx',side_effect=cancel_after_claim):
            with self.assertRaises(ServerDisconnectedError):
                await self.call('POST',self.base+f"/{draw['id']}/send",self.owner,json={'channel_id':MAIN_CHANNEL})
        saved=(await self.state())['draws'][0]
        self.assertEqual(saved['delivery']['status'],'uncertain')
        self.assertEqual(self.transport.calls,[])
        response=await self.call('POST',self.base+f"/{draw['id']}/send",self.owner,json={'channel_id':MAIN_CHANNEL,'retry':True})
        self.assertEqual(response.status,200,await response.text())
        self.assertEqual(self.transport.calls,[])

    async def test_cancelled_transport_keeps_uncertain_receipt_and_allows_later_void(self):
        from aiohttp import ServerDisconnectedError
        draw=await self.approved_main()
        async def cancelled_transport(channel,payload,nonce,files=()):
            self.transport.calls.append((channel,payload,nonce))
            raise asyncio.CancelledError
        self.transport.send_components=cancelled_transport
        with self.assertRaises(ServerDisconnectedError):
            await self.call('POST',self.base+f"/{draw['id']}/send",self.owner,json={'channel_id':MAIN_CHANNEL})
        state=await self.state()
        self.assertEqual(state['draws'][0]['delivery']['status'],'uncertain')
        with self.app['store'].read() as db:
            confirmation=db.execute('SELECT confirmation_id FROM bonus_main_draw_awards WHERE draw_id=?',(draw['id'],)).fetchone()['confirmation_id']
        response=await self.call('POST',f'/seasons/{self.sid}/bonuses/{confirmation}/void',self.owner,
                                 json={'revision':state['revision'],'reason':'Owner resolved uncertain message'})
        self.assertEqual(response.status,200,await response.text())
        self.assertEqual(len(self.transport.calls),1)

    async def test_cancellation_after_confirmed_page_retains_sent_receipt(self):
        from aiohttp import ServerDisconnectedError
        draw=await self.approved_main()
        store=self.app['store']
        original=store.run_tx
        async def cancel_after_page(operation):
            result=await original(operation)
            if operation.__name__=='_send_transaction_5':
                raise asyncio.CancelledError
            return result
        with patch.object(store,'run_tx',side_effect=cancel_after_page):
            with self.assertRaises(ServerDisconnectedError):
                await self.call('POST',self.base+f"/{draw['id']}/send",self.owner,json={'channel_id':MAIN_CHANNEL})
        saved=(await self.state())['draws'][0]
        self.assertEqual(saved['delivery']['status'],'sent')
        self.assertTrue(saved['delivery']['pages'][0]['message_id'])
        self.assertEqual(len(self.transport.calls),1)
        with store.tx() as db:
            self.assertFalse(RaffleStore(db,self.sid).interrupt_main_delivery(draw['id']))
        self.assertEqual((await self.state())['draws'][0]['delivery']['status'],'sent')

    async def test_startup_recovers_only_main_claims_under_exclusive_owner_before_publish(self):
        import os
        from utils.cwl_dashboard_state import database_lock, DashboardDurabilityAttention
        import cwl_web.__main__ as startup
        draw=await self.approved_main()
        store=self.app['store']
        with store.tx() as db:
            RaffleStore(db,self.sid).reserve_delivery(draw['id'],MAIN_CHANNEL,'fixture')
            legacy=dict(draw['snapshot'],rules_version=1)
            legacy_draw=db.execute('INSERT INTO bonus_raffle_draws(season_id,cycle,pool,clan_tag,snapshot_json,created_by,created_at,approved_by,approved_at) VALUES (?,?,?, ?,?,?,?, ?,?)',
                                   (self.sid,'2026-12','main','#C2Y',json.dumps(legacy),'fixture','now','fixture','now')).lastrowid
            db.execute("INSERT INTO bonus_raffle_deliveries VALUES (?,?,?,?,'sending',NULL)",
                       (legacy_draw,MAIN_CHANNEL,'fixture','now'))
        events=[]
        test=self
        class Durability:
            revision=1
            def restore(self,path):
                events.append('restore')
            def publish(self,db):
                test.assertEqual(db.execute('SELECT status FROM bonus_raffle_deliveries WHERE draw_id=?',(draw['id'],)).fetchone()[0],'uncertain')
                test.assertEqual(db.execute('SELECT status FROM bonus_raffle_deliveries WHERE draw_id=?',(legacy_draw,)).fetchone()[0],'uncertain')
                with test.assertRaises(DashboardDurabilityAttention):
                    with database_lock(store.path):
                        test.fail('A second backend acquired the live database lock')
                events.append('publish')
            def close(self):
                events.append('close')
        def run(app,**kwargs):
            events.append('http')
            self.assertEqual(events,['restore','publish','http'])
        env={'CWL_WEB_DB_PATH':store.path,'CWL_WEB_DEV_FIXTURE':'0','MONGODB_URI':'fixture','CWL_WEB_PORT':'0'}
        with patch.dict(os.environ,env),patch.object(startup.MongoDashboardState,'open',return_value=Durability()),patch.object(startup,'create_app',return_value={'store':store}),patch.object(startup.web,'run_app',side_effect=run):
            with database_lock(store.path):
                with self.assertRaises(DashboardDurabilityAttention):
                    startup.main()
                with store.read() as db:
                    self.assertEqual(db.execute('SELECT status FROM bonus_raffle_deliveries WHERE draw_id=?',(draw['id'],)).fetchone()[0],'sending')
            startup.main()
        self.assertEqual(events,['restore','publish','http','close'])
        self.assertEqual(self.transport.calls,[])
        with store.tx() as db:
            self.assertEqual(RaffleStore.recover_main_deliveries(db),0)

    async def test_rolled_back_cancelled_attempt_cannot_interrupt_new_operator_claim(self):
        from aiohttp import ServerDisconnectedError
        draw=await self.approved_main()
        store=self.app['store']
        original=store.run_tx
        tokens={}
        async def rollback_and_replace(operation):
            if operation.__name__!='_send_transaction_3':
                return await original(operation)
            def rolled_back(db):
                operation(db)
                tokens['old']=RaffleStore(db,self.sid).main_delivery_attempt(draw['id'])
                raise RuntimeError('fixture commit failure')
            with self.assertRaisesRegex(RuntimeError,'fixture commit failure'):
                await original(rolled_back)
            def new_operator(db):
                owner=RaffleStore(db,self.sid)
                owner.reserve_delivery(draw['id'],MAIN_CHANNEL,'other operator')
                tokens['new']=owner.main_delivery_attempt(draw['id'])
            await original(new_operator)
            raise asyncio.CancelledError
        with patch.object(store,'run_tx',side_effect=rollback_and_replace):
            with self.assertRaises(ServerDisconnectedError):
                await self.call('POST',self.base+f"/{draw['id']}/send",self.owner,json={'channel_id':MAIN_CHANNEL})
        self.assertNotEqual(tokens['old'],tokens['new'])
        saved=(await self.state())['draws'][0]
        self.assertEqual(saved['delivery']['status'],'sending')
        self.assertEqual(saved['delivery']['requested_by'],'other operator')
        self.assertEqual(self.transport.calls,[])
        with store.read() as db:
            attempts=db.execute("SELECT after_json FROM bonus_audit WHERE action='main_delivery_claim'").fetchall()
        self.assertEqual(len(attempts),1)
        self.assertEqual(json.loads(attempts[0]['after_json'])['attempt_id'],tokens['new'])
