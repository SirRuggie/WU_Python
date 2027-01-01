"""Saved CWL state gates all declaration ping routes without provider calls."""
import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from cwl_web import declaration_pings
from utils.declaration_ping_store import PingConflict
from utils.declaration_pings import messages


def account(tag="#PYY", clan="#PQQ", pool="lazy", status="missing"):
    return dict(tag=tag, assigned_clan_tag=clan, assigned_clan_name=clan,
                pool=pool, hosting_pool=pool, arrival_status=status,
                user_id="123456789012345678")


def snapshot(rows, states=()):
    return dict(publication_available=True, source="published", accounts=rows,
                cwl_clans=list(states))


def fresh(value, pool="lazy"):
    with patch("cwl_web.app.arrival_snapshot", AsyncMock(return_value=value)):
        with patch("cwl_web.declaration_lineup.require_reviewed", return_value={"signature": "fixed-lineup"}):
            return asyncio.run(declaration_pings.fresh_groups(SimpleNamespace(), pool))


@pytest.mark.parametrize("state", ["PREPARATION", "INWAR", "WAR", "ENDED"])
def test_started_clans_excluded_case_insensitively_from_groups_and_unknown(state):
    value = snapshot([
        account(), account("#PYP", status="unknown"),
        account("#PYQ", clan="#RYY"), account("#PYR", clan="#RYY", status="unknown"),
    ], [dict(clan_tag="#pqq", state=state)])
    groups, _, unknown, _ = fresh(value)
    assert [group["tag"] for group in groups] == ["#RYY"]
    assert [row["tag"] for row in groups[0]["accounts"]] == ["#PYQ"]
    assert unknown == 1
    assert "#PQQ" not in str(messages(groups))
    assert messages(groups, test=True)[0]["allowed_mentions"]["users"] == []


def test_no_saved_state_and_unstarted_state_keep_missing_accounts():
    for states in ([], [dict(clan_tag="#PQQ", state="NOTINWAR")]):
        groups, version, unknown, _ = fresh(snapshot([account()], states))
        assert len(groups[0]["accounts"]) == 1
        assert not version.get("all_missing_started")
        assert unknown == 0


def test_started_exclusion_keeps_main_and_lazy_separate():
    value = snapshot([account(), account("#PYP", clan="#RYY", pool="main")],
                     [dict(clan_tag="#PQQ", state="WAR")])
    lazy, version, _, _ = fresh(value)
    main, _, _, _ = fresh(value, "main")
    assert lazy == [] and version["all_missing_started"]
    assert [group["tag"] for group in main] == ["#RYY"]


@pytest.mark.parametrize("mode", ["live", "test"])
def test_all_missing_started_preview_has_specific_reply(mode):
    value = snapshot([account()], [dict(clan_tag="#PQQ", state="WAR")])
    result = fresh(value)
    request = SimpleNamespace()
    with patch.object(declaration_pings, "context", return_value=("actor", 1, "lazy")), \
         patch("cwl_web.app._json", AsyncMock(return_value={"revision": 1, "mode": mode})), \
         patch.object(declaration_pings, "fresh_groups", AsyncMock(return_value=result)), \
         patch.object(declaration_pings, "mongo") as mongo:
        with pytest.raises(PingConflict, match="^All clans with missing players have started CWL[.]$"):
            asyncio.run(declaration_pings.preview(request))
    mongo.assert_not_called()


@pytest.mark.parametrize("mode", ["live", "test"])
def test_clan_starting_after_review_refuses_send_before_claim_or_delivery(mode):
    before = snapshot([account()])
    groups, version, _, _ = fresh(before)
    channel = dict(id="234567890123456789", name="fixture")
    review = dict(mode=mode, channel=channel, revision=1,
                  fingerprint=declaration_pings.fingerprint(groups, version, channel, 1))
    after = deepcopy(before)
    after["cwl_clans"] = [dict(clan_tag="#PQQ", state="PREPARATION")]
    current = fresh(after)
    storage = SimpleNamespace(recover_other_process=AsyncMock(), receipt=AsyncMock(return_value=None),
                              review=AsyncMock(return_value=review), read=AsyncMock(return_value={"channel": channel}),
                              claim=AsyncMock(), consume_test=AsyncMock())
    @asynccontextmanager
    async def mongo(_):
        yield object()
    request = SimpleNamespace(app={"declaration_runtime": "fixture", "declaration_test_jobs": {}})
    with patch.object(declaration_pings, "context", return_value=("actor", 1, "lazy")), \
         patch("cwl_web.app._json", AsyncMock(return_value={"token": "a" * 32, "confirm": True, "send_again": False})), \
         patch.object(declaration_pings, "mongo", mongo), \
         patch.object(declaration_pings, "DeclarationPingStore", return_value=storage), \
         patch.object(declaration_pings, "fresh_groups", AsyncMock(return_value=current)), \
         patch.object(declaration_pings, "test_channel", return_value=channel), \
         patch.object(declaration_pings, "launch", Mock()) as launch:
        with pytest.raises(PingConflict, match="Review again"):
            asyncio.run(declaration_pings.send(request))
    storage.claim.assert_not_awaited()
    storage.consume_test.assert_not_awaited()
    launch.assert_not_called()
