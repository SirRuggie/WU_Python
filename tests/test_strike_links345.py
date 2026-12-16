"""Synthetic strike-only owner choice; providers and Discord never connect."""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from utils.recruit_links import PlayerOwners, resolve_players
from utils.strike_links import StrikeMemberRoles, choose_owner

PLAYER = '#PYY'


@pytest.mark.parametrize('ck_present,cp_present,owner,reason', [
    (True, False, 101, 'in_server'), (False, True, 202, 'in_server'),
    (True, True, 202, 'clashperk_preferred'), (False, False, 202, 'clashperk_preferred'),
])
def test_known_membership_chooses_only_effective_owner(ck_present, cp_present, owner, reason):
    async def run():
        resolver = AsyncMock(side_effect=lambda guild, member: StrikeMemberRoles(
            [member + 1000], in_server=ck_present if member == 101 else cp_present,
            display_name='Cedar' if member == 101 else 'Maple'))
        links = PlayerOwners(conflicts=(PLAYER,), provider_owners={
            PLAYER: {'ClashKing': '101', 'ClashPerk': '202'}})
        chosen = await choose_owner(1, PLAYER, links, resolver)
        assert chosen.member_id == owner and chosen.reason == reason
        assert chosen.status == 'resolved_conflict' and not chosen.pending
        assert chosen.candidates == {'clashking': 101, 'clashperk': 202}
        assert chosen.display_name == ('Cedar' if owner == 101 else 'Maple')
        assert chosen.roles == [owner + 1000]
        assert resolver.await_count == 2
    asyncio.run(run())


@pytest.mark.parametrize('failed_candidate', [101, 202])
@pytest.mark.parametrize('failure', ['none', 'timeout', 'forbidden'])
def test_any_unknown_membership_defers_even_if_other_candidate_present(failed_candidate, failure):
    async def run():
        async def roles(guild, member):
            if member == failed_candidate:
                if failure != 'none':
                    raise RuntimeError(failure)
                return None
            return StrikeMemberRoles([], in_server=True, display_name='Fixture member')
        chosen = await choose_owner(1, PLAYER, PlayerOwners(conflicts=(PLAYER,), provider_owners={
            PLAYER: {'ClashKing': '101', 'ClashPerk': '202'}}), roles)
        assert chosen.pending and chosen.member_id is None
        assert chosen.reason == 'membership_unavailable'
    asyncio.run(run())


def test_nonconflicting_shared_owner_does_not_perform_membership_chooser_calls():
    resolver = AsyncMock()
    chosen = asyncio.run(choose_owner(1, PLAYER, PlayerOwners(owners={PLAYER: '101'}), resolver))
    assert chosen.member_id == 101 and chosen.status == 'linked'
    resolver.assert_not_awaited()


def test_shared_resolver_keeps_union_conflict_semantics_and_adds_private_provider_map(monkeypatch):
    from utils import recruit_links
    ck = AsyncMock(return_value=[{'player_tag': PLAYER, 'user_id': '101'},
                                {'player_tag': '#QCC', 'user_id': '303'}])
    cp = AsyncMock(return_value=[{'tag': PLAYER, 'userId': '202'},
                                {'tag': '#QCC', 'userId': '303'}])
    monkeypatch.setattr(recruit_links.clash_links, '_lookup_shared_links', ck)
    monkeypatch.setattr(recruit_links.clashperk_links, 'lookup', cp)
    links = asyncio.run(resolve_players([PLAYER, '#QCC']))
    assert links.owners == {'#QCC': '303'} and links.conflicts == (PLAYER,) and links.unavailable == ()
    assert links.provider_owners[PLAYER] == {'ClashKing': '101', 'ClashPerk': '202'}
    cp.return_value = None
    unavailable = asyncio.run(resolve_players([PLAYER]))
    assert unavailable.owners == {PLAYER: '101'} and unavailable.unavailable == ('ClashPerk',)


def test_ten_synthetic_conflicts_reproduce_three_membership_and_seven_provider_choices():
    async def run():
        counts = {'in_server': 0, 'clashperk_preferred': 0}
        for index in range(10):
            ck, cp = 1000 + index * 2, 1001 + index * 2
            async def roles(guild, member):
                return StrikeMemberRoles([], in_server=(member == ck if index < 3 else index % 2 == 0),
                                         display_name=f'Fixture member {index}')
            result = await choose_owner(1, PLAYER, PlayerOwners(conflicts=(PLAYER,), provider_owners={
                PLAYER: {'ClashKing': str(ck), 'ClashPerk': str(cp)}}), roles)
            counts[result.reason] += 1
            assert result.member_id == (ck if index < 3 else cp)
        assert counts == {'in_server': 3, 'clashperk_preferred': 7}
        print('345_OWNER_CHOICES=' + json.dumps(counts, sort_keys=True))
    asyncio.run(run())
