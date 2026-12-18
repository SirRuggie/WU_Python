"""Saved import timestamps use real plan lookup over isolated game fixtures."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from tests.test_fwa_war_plan_receipts import fixture, record
from tests.test_strike_cwl_review import raw_cwl
from tests.test_strike_streaks import CLAN, GUILD, PLAYER, Collection
from utils.strike_store import cwl_war_key, war_key
from utils.strike_wars import normalize, normalize_cwl


def saved_war():
    ended = (datetime.now(timezone.utc) - timedelta(days=1)).replace(microsecond=0)
    started = ended - timedelta(days=1)
    preparation = started - timedelta(hours=23)
    return {
        'type': 'regular', 'state': 'warEnded', 'teamSize': 1,
        'attacksPerMember': 2, 'endTime': ended.isoformat(),
        'startTime': started.isoformat(),
        'preparationStartTime': preparation.strftime('%Y%m%dT%H%M%S.000Z'),
        'clan': {'tag': CLAN, 'members': [{'tag': PLAYER}]},
        'opponent': {'tag': '#8GG8', 'members': [{'tag': '#8GG82'}]},
    }


@pytest.mark.parametrize('moved_minutes', [0, 52])
@pytest.mark.parametrize('corrected', [False, True])
def test_import_preview_and_apply_match_saved_preparation(moved_minutes, corrected):
    async def run():
        db, service, plans = fixture()
        db.strike_imports = Collection()
        raw = saved_war()
        imported = normalize(raw, CLAN)
        original = {**imported, 'end_time': imported['end_time'] - timedelta(minutes=moved_minutes)}
        preparation = imported['end_time'] - timedelta(hours=47)
        assert imported['preparation_start_time'] == preparation
        await record(plans, original, 'lose' if corrected else 'win',
                     preparation_start=preparation)
        if corrected:
            await record(plans, original, 'win', message=2,
                         preparation_start=preparation,
                         posted_at=original['end_time'] - timedelta(minutes=1))
        reason = ('Confirmed war plan used (end time moved)' if moved_minutes else
                  'Latest confirmed war plan used' if corrected else 'Confirmed war plan used')
        assert await plans.outcome(GUILD, imported) == ('win', reason)
        identity = f"{CLAN}:#8GG8:{imported['end_time'].isoformat()}"
        assert war_key(imported) == identity
        preview = await service.preview_import(GUILD, [imported], 9)
        assert preview['strikes'] == 1 and preview['deferred_count'] == 0
        assert preview['items'][0]['war_plan_reason'] == reason
        assert not db.strike_records.rows
        applied = await service.apply_import(GUILD, preview['preview_id'], 9,
                                             war_keys=[identity])
        assert applied['strikes'] == 1 and applied['applied'] == 1
        row = next(iter(db.strike_records.rows.values()))
        assert row['war_key'] == identity and row['missed_attacks'] == 2
        assert row['kind'] == 'strike' and row['war_plan_reason'] == reason
        repeated = await service.apply_import(GUILD, preview['preview_id'], 9,
                                              war_keys=[identity])
        assert repeated['strikes'] == 0 and len(db.strike_records.rows) == 1
    asyncio.run(run())


def test_regular_import_missing_preparation_stays_ineligible():
    raw = saved_war()
    raw.pop('preparationStartTime')
    with pytest.raises(ValueError, match='preparation timing is unknown'):
        normalize(raw, CLAN)


@pytest.mark.parametrize('preparation_value', [None, 'valid', 'invalid', {}])
def test_cwl_optional_preparation_does_not_change_history_admission(preparation_value):
    raw = raw_cwl()
    preparation = datetime.fromisoformat(raw['endTime']) - timedelta(days=2)
    if preparation_value is not None:
        raw['preparationStartTime'] = (preparation.isoformat() if preparation_value == 'valid'
                                       else preparation_value)
    imported = normalize_cwl(raw, CLAN)
    assert 'preparation_start_time' not in imported
    assert cwl_war_key(imported) == f"cwl:{CLAN}:{raw['tag']}:{raw['endTime']}"
    assert imported['type'] == 'cwl' and imported['attacks_per_member'] == 1
