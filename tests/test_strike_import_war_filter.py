"""Selected import wars bound every inserted row, including grouped history."""

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from test_strike_review import Collection, Mongo, war
from utils.strike_store import StrikeService, import_war_key


def setup_import():
    db = Mongo()
    db.strike_imports = Collection()
    db.strike_profiles = Collection({'profile': {'_id': 'profile', 'streak': 7}})
    db.strike_notice_deliveries = Collection()
    ledger = StrikeService(db)
    end = datetime.now(timezone.utc) - timedelta(hours=1)
    candidates = [
        {**war(), 'end_time': end, 'clan_name': 'Win', 'opponent_name': 'Opponent'},
        {**war(), 'end_time': end - timedelta(days=1), 'clan_name': 'Lose'},
        {**war(), 'end_time': end - timedelta(days=2), 'clan_name': 'CWL',
         'type': 'cwl', 'attacks_per_member': 1, 'war_tag': '#PC9YGL0JL'},
    ]
    kinds = [['strike', 'strike', 'plan_neutral'], ['plan_neutral', 'plan_neutral'], ['cwl', 'cwl']]

    async def rows(_guild, candidate, **kwargs):
        index = next(i for i, saved in enumerate(candidates) if saved['end_time'] == candidate['end_time'])
        return [
            {'_id': f'row-{index}-{i}', 'guild_id': 123, 'kind': kind,
             'player_tag': f'#P{i}', 'player_name': f'Player {i}',
             'clan_tag': candidate['clan_tag'], 'clan_name': candidate['clan_name'],
             'occurred_at': candidate['end_time'], 'expires_at': end + timedelta(days=60),
             'missed_attacks': 2 if kind == 'strike' else 0,
             'source': 'cwl' if kind == 'cwl' else 'war',
             'neutral_reason': 'fwa_lose' if kind == 'plan_neutral' else None}
            for i, kind in enumerate(kinds[index])
        ]

    ledger._war_rows = rows
    ledger._cwl_rows = rows
    return db, ledger, candidates


def test_preview_counts_every_write_and_selected_war_matches_apply():
    async def run():
        db, ledger, candidates = setup_import()
        preview = await ledger.preview_import(123, candidates[:2], 9, cwl_wars=candidates[2:])
        assert [row['clan_name'] for row in preview['war_list']] == ['Win', 'Lose', 'CWL']
        assert [(row['strikes'], row['exempt'], row['history_only'], row['records'])
                for row in preview['war_list']] == [(2, 0, 1, 3), (0, 0, 2, 2), (0, 0, 2, 2)]
        assert [row['grouped_records'] for row in preview['war_list']] == [1, 2, 0]
        assert all(row['war_key'] for row in preview['items'])
        before_profiles = deepcopy(db.strike_profiles.rows)
        selected = preview['war_list'][0]
        result = await ledger.apply_import(123, preview['preview_id'], 9, war_keys=[selected['war_key']])
        assert (result['applied'], result['strikes']) == (selected['records'], selected['strikes'])
        assert set(db.strike_records.rows) == {'row-0-0', 'row-0-1', 'row-0-2'}
        assert db.strike_profiles.rows == before_profiles
        assert db.strike_notice_deliveries.rows == {}
        again = await ledger.apply_import(123, preview['preview_id'], 9, war_keys=[selected['war_key']])
        assert again['applied'] == 0
        assert len(db.strike_records.rows) == 3
    asyncio.run(run())


@pytest.mark.parametrize('selection', [None, [], ['unknown'], 'war', [1], ['x' * 251], ['']])
def test_invalid_selection_writes_nothing(selection):
    async def run():
        db, ledger, candidates = setup_import()
        preview = await ledger.preview_import(123, candidates[:2], 9, cwl_wars=candidates[2:])
        with pytest.raises(ValueError, match='Select wars to import'):
            await ledger.apply_import(123, preview['preview_id'], 9, war_keys=selection)
        assert db.strike_records.rows == {}
    asyncio.run(run())


def test_old_preview_requires_fresh_preview_and_writes_nothing():
    async def run():
        db, ledger, candidates = setup_import()
        preview = await ledger.preview_import(123, candidates[:2], 9)
        saved = db.strike_imports.rows[preview['preview_id']]
        saved.pop('war_keys')
        with pytest.raises(ValueError, match='Create a new preview'):
            await ledger.apply_import(123, preview['preview_id'], 9, war_keys=['unknown'])
        assert db.strike_records.rows == {}
    asyncio.run(run())


def test_selected_hidden_war_and_exclusion_remain_bounded():
    async def run():
        db, ledger, candidates = setup_import()
        preview = await ledger.preview_import(123, candidates[:2], 9, cwl_wars=candidates[2:])
        selected = [row['war_key'] for row in preview['war_list'][1:]]
        result = await ledger.apply_import(123, preview['preview_id'], 9, war_keys=selected,
                                          excluded_keys=['row-2-0'])
        assert result['applied'] == 3
        assert set(db.strike_records.rows) == {'row-1-0', 'row-1-1', 'row-2-1'}
        assert result['strikes'] == 0
    asyncio.run(run())


def test_stored_allowlist_and_actor_are_authoritative():
    async def run():
        db, ledger, candidates = setup_import()
        preview = await ledger.preview_import(123, candidates[:2], 9)
        key = import_war_key(candidates[0])
        db.strike_imports.rows[preview['preview_id']]['war_keys'] = []
        with pytest.raises(ValueError, match='Select wars'):
            await ledger.apply_import(123, preview['preview_id'], 9, war_keys=[key])
        assert db.strike_records.rows == {}
    asyncio.run(run())


@pytest.mark.parametrize('actor,guild', [(10, 123), (9, 124)])
def test_preview_owner_and_guild_cannot_be_changed(actor, guild):
    async def run():
        db, ledger, candidates = setup_import()
        preview = await ledger.preview_import(123, candidates[:2], 9)
        with pytest.raises(ValueError, match='belongs to another'):
            await ledger.apply_import(guild, preview['preview_id'], actor,
                                      war_keys=[preview['war_list'][0]['war_key']])
        assert db.strike_records.rows == {}
    asyncio.run(run())


def test_apply_route_rejects_bad_selection_before_starting_a_job(monkeypatch):
    from contextlib import asynccontextmanager
    import json
    from cwl_web import strikes

    async def permit(*args, **kwargs):
        return None

    @asynccontextmanager
    async def mongo(_request):
        yield object()

    class Ledger:
        async def validate_import_selection(self, guild, preview, actor, keys):
            raise ValueError('Select wars to import.')

    async def service(*args):
        return Ledger()

    async def run():
        monkeypatch.setattr(strikes.shared, 'require_manage', permit)
        monkeypatch.setattr(strikes.shared, 'mongo', mongo)
        monkeypatch.setattr(strikes, 'service', service)
        monkeypatch.setattr('cwl_web.app._session', lambda _: {'user_id': '9'})
        for selection in (None, [], ['unknown']):
            async def body(_request, _allowed):
                return {'preview_id': 'saved', 'war_keys': selection}
            monkeypatch.setattr(strikes, 'body', body)
            app = {}
            from aiohttp import web
            with pytest.raises(web.HTTPBadRequest) as error:
                await strikes.import_apply(SimpleNamespace(method='POST', app=app))
            assert error.value.text == 'Select wars to import.'
            assert not app
    asyncio.run(run())


def test_apply_job_fingerprint_includes_selected_wars(monkeypatch):
    from contextlib import asynccontextmanager
    import json
    from cwl_web import strikes

    async def permit(*args, **kwargs):
        return None

    @asynccontextmanager
    async def mongo(_request):
        yield object()

    class Ledger:
        async def validate_import_selection(self, guild, preview, actor, keys):
            assert keys in (['one'], ['two'])

    async def service(*args):
        return Ledger()

    async def apply(_app, _actor, _preview, _exclusions, keys, _identity):
        return {'selection': keys}

    async def run():
        monkeypatch.setattr(strikes.shared, 'require_manage', permit)
        monkeypatch.setattr(strikes.shared, 'mongo', mongo)
        monkeypatch.setattr(strikes, 'service', service)
        monkeypatch.setattr(strikes, '_apply_work', apply)
        monkeypatch.setattr('cwl_web.app._session', lambda _: {'user_id': '9'})
        app, jobs = {}, []
        for selection in (['one'], ['two'], ['one']):
            async def body(_request, _allowed):
                return {'preview_id': 'saved', 'war_keys': selection, 'excluded_keys': []}
            monkeypatch.setattr(strikes, 'body', body)
            response = await strikes.import_apply(SimpleNamespace(method='POST', app=app))
            assert response.status == 202
            jobs.append(json.loads(response.text)['job_id'])
            await asyncio.gather(*strikes._jobs(app)['tasks'])
        assert jobs[0] != jobs[1]
        assert jobs[0] == jobs[2]
    asyncio.run(run())
