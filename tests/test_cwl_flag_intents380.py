"""The existing SQLite review audit supplies retryable, forward-only flag intent."""
import sqlite3
from unittest.mock import patch
import pytest
from utils.cwl_bonus_raffle_store import SCHEMA, RaffleStore


@pytest.fixture
def owner():
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    db.executescript(SCHEMA)
    yield RaffleStore(db, 1)
    db.close()


def save(owner, flags, at, reason=''):
    with patch('utils.cwl_bonus_raffle_store.now',return_value=at):
        return owner.save_account_review('#P2Y',flags,reason,'123')


def test_legacy_flag_does_not_become_a_strike_when_other_text_changes(owner):
    with patch.dict('os.environ',{'CWL_STRIKES_EFFECTIVE_AT':'2027-01-01T00:00:00+00:00'}):
        save(owner,['missed_sync'],'2026-12-31T00:00:00+00:00')
        save(owner,['missed_sync'],'2027-01-02T00:00:00+00:00','Reviewed')
        assert owner.cwl_flag_intents('#P2Y') == {}


def test_repeat_save_and_clear_recover_original_post_rollout_set(owner):
    with patch.dict('os.environ',{'CWL_STRIKES_EFFECTIVE_AT':'2027-01-01T00:00:00+00:00'}):
        first=save(owner,['missed_sync'],'2027-01-02T00:00:00+00:00')
        repeated=save(owner,['missed_sync'],'2027-01-03T00:00:00+00:00')
        assert repeated==first
        expected={'missed_sync':dict(enabled=True,occurred_at='2027-01-02T00:00:00+00:00',actor_id='123')}
        assert owner.cwl_flag_intents('#P2Y')==expected
        save(owner,[],'2027-01-04T00:00:00+00:00')
        assert owner.cwl_flag_intents('#P2Y')=={'missed_sync':dict(enabled=False,occurred_at='2027-01-02T00:00:00+00:00',actor_id='123')}
        assert owner.cwl_flag_intents('#P2L')=={}


def test_missing_rollout_and_left_family_have_no_ledger_intent(owner):
    with patch.dict('os.environ',{'CWL_STRIKES_EFFECTIVE_AT':''}):
        save(owner,['missed_sync','left_family'],'2027-01-02T00:00:00+00:00')
        assert owner.cwl_flag_intents('#P2Y')=={}


def test_cleared_legacy_flag_then_new_set_is_forward_only(owner):
    with patch.dict('os.environ',{'CWL_STRIKES_EFFECTIVE_AT':'2027-01-01T00:00:00+00:00'}):
        save(owner,['lingering'],'2026-12-31T00:00:00+00:00')
        save(owner,[],'2027-01-02T00:00:00+00:00')
        assert owner.cwl_flag_intents('#P2Y')=={}
        save(owner,['lingering'],'2027-01-03T00:00:00+00:00')
        assert owner.cwl_flag_intents('#P2Y')['lingering']['occurred_at']=='2027-01-03T00:00:00+00:00'
