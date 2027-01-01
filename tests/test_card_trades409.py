"""Fixture-only Discord January cards, draft saves and single-attempt asks."""
import asyncio
from copy import deepcopy
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import hikari
import pytest

from extensions.commands import card_trades as cards
from tests.test_card_collections409 import fixture
from utils import card_season
from utils.card_event_access import current_membership as actual_current_membership, load_accounts as actual_load_accounts
from utils.card_event_settings import CardAccessError, CardConflict
from utils.constants import WARRIORS_UNITED_GUILD_ID

UID = '111111111111111111'
HOLDER = '222222222222222222'
OWN = '#PYY'
OTHER = '#QYY'
CLAN = '#GYY'
ROLE = '333333333333333333'
CARD = 'phoenix'
RETURN = 'unicorn'


def text(components):
    def visit(node):
        if isinstance(node, dict):
            return [str(node.get('content', ''))] + [word for v in node.values() for word in visit(v)]
        if isinstance(node, (list, tuple)):
            return [word for value in node for word in visit(value)]
        return []
    return '\n'.join(word for component in components for word in visit(component.build()))


@pytest.fixture
def env(monkeypatch):
    mongo, store = fixture()
    mongo.bot_config.rows[f'card-event:{WARRIORS_UNITED_GUILD_ID}'] = {
        '_id': f'card-event:{WARRIORS_UNITED_GUILD_ID}', 'kind': 'card_event',
        'guild_id': WARRIORS_UNITED_GUILD_ID, 'enabled': True, 'role_id': ROLE, 'revision': 1,
    }
    account = {'tag': OWN, 'name': 'Owner @everyone', 'clan_tag': CLAN, 'clan_name': 'Family'}
    holder = {'tag': OTHER, 'name': 'Holder <@123>', 'clan_tag': CLAN, 'clan_name': 'Family'}
    async def linked(uid, _):
        return [deepcopy(account if str(uid) == UID else holder)]
    monkeypatch.setattr(cards.access, 'family_clans', AsyncMock(return_value={CLAN: 'Family @everyone'}))
    monkeypatch.setattr(cards.access, 'current_membership', AsyncMock(return_value={OWN: CLAN, OTHER: CLAN}))
    monkeypatch.setattr(cards.access, 'load_accounts', AsyncMock(side_effect=linked))
    bot = NS(rest=NS(fetch_member=AsyncMock(return_value=NS(role_ids=[ROLE])),
                     fetch_channel=AsyncMock(return_value=NS(guild_id=WARRIORS_UNITED_GUILD_ID)),
                     create_message=AsyncMock(return_value=NS(id=123))))
    ctx = NS(user=NS(id=int(UID)), guild_id=WARRIORS_UNITED_GUILD_ID, interaction=NS(values=[]))
    coc = NS(get_player=AsyncMock())
    panel = cards.Panel(UID, tag=OWN, group='pets')
    return NS(mongo=mongo, store=store, account=account, holder=holder, bot=bot, ctx=ctx, coc=coc, panel=panel)


def run(env, action, values=()):
    return asyncio.run(cards.operate(env.panel, action, list(values), env.ctx, env.mongo, env.bot, env.coc))


async def saved(env):
    await env.store.save_group(OWN, UID, 0, 'pets', [CARD], [RETURN], player_name='Owner', clan_tag=CLAN)
    await env.store.save_group(OTHER, HOLDER, 0, 'pets', [RETURN], [CARD], player_name='Holder', clan_tag=CLAN)


def test_first_empty_draft_saves_every_card_missing(env):
    assert 'Not entered yet' in text(run(env, 'update'))
    output = run(env, 'save')
    row = asyncio.run(env.store.read(OWN))
    assert set(row['groups']['pets']['missing']) == set(card_season.card_ids('pets'))
    assert row['groups']['pets']['spare'] == []
    assert 'Saved' in text(output)


def test_selects_are_drafts_move_cards_and_allow_empty(env):
    run(env, 'update')
    run(env, 'have', [CARD])
    assert not env.mongo.card_collections.rows
    run(env, 'spare', [CARD])
    draft = env.panel.drafts[(OWN, 'pets')]
    assert draft.have == [] and draft.spare == [CARD]
    run(env, 'spare', [])
    assert draft.spare == []
    assert not env.mongo.card_collections.rows


def test_save_conflict_keeps_draft_and_load_latest(env):
    run(env, 'update')
    run(env, 'have', [CARD])
    asyncio.run(env.store.save_group(OWN, UID, 0, 'pets', [], [], player_name='Other device', clan_tag=CLAN))
    output = run(env, 'save')
    assert text(output).count('These cards changed somewhere else.') == 1
    assert env.panel.drafts[(OWN, 'pets')].have == [CARD]
    assert env.panel.drafts[(OWN, 'pets')].conflict
    run(env, 'latest')
    assert not env.panel.drafts[(OWN, 'pets')].conflict
    assert len(env.panel.drafts[(OWN, 'pets')].have) == 12


@pytest.mark.parametrize('action', ['home','update','have','save','visibility','matches','ask'])
def test_off_refuses_every_action(env, action):
    next(iter(env.mongo.bot_config.rows.values()))['enabled'] = False
    with pytest.raises(CardAccessError, match='has ended'):
        run(env, action)
    assert not env.mongo.card_collections.rows


def test_removed_role_and_wrong_server_refuse(env):
    env.bot.rest.fetch_member.return_value.role_ids = []
    with pytest.raises(CardAccessError, match='WU family'):
        run(env, 'home')
    env.ctx.guild_id = 123
    with pytest.raises(CardAccessError, match='Warriors United'):
        run(env, 'home')


def test_forged_account_refused_before_save(env):
    env.panel.tag = OTHER
    with pytest.raises(CardAccessError):
        run(env, 'save')
    assert not env.mongo.card_collections.rows


def test_ask_records_before_send_and_mentions_holder_only(env):
    async def exercise():
        await saved(env)
        env.panel.screen, env.panel.card, env.panel.holder = 'ask', CARD, OTHER
        async def send(*args, **kwargs):
            row = await env.store.read(OWN)
            assert len(row['asks']) == 1
            assert kwargs['user_mentions'] == [int(HOLDER)]
            assert kwargs['role_mentions'] is False and kwargs['mentions_everyone'] is False
            assert '@everyone' not in kwargs['content']
            assert '<@123>' not in kwargs['content']
        env.bot.rest.create_message.side_effect = send
        await cards.operate(env.panel, 'send', [], env.ctx, env.mongo, env.bot, env.coc)
        with pytest.raises(CardConflict):
            await cards.operate(env.panel, 'send', [], env.ctx, env.mongo, env.bot, env.coc)
        assert env.bot.rest.create_message.await_count == 1
    asyncio.run(exercise())


def test_unknown_send_and_restart_keep_receipt(env):
    async def exercise():
        await saved(env)
        env.panel.screen, env.panel.card, env.panel.holder = 'ask', CARD, OTHER
        env.bot.rest.create_message.side_effect = asyncio.TimeoutError()
        output = await cards.operate(env.panel, 'send', [], env.ctx, env.mongo, env.bot, env.coc)
        assert 'unknown' in text(output)
        restarted = cards.Panel(UID, tag=OWN, group='pets', screen='ask', card=CARD, holder=OTHER)
        with pytest.raises(CardConflict):
            await cards.operate(restarted, 'send', [], env.ctx, env.mongo, env.bot, env.coc)
        assert env.bot.rest.create_message.await_count == 1
    asyncio.run(exercise())


def test_confirmed_refusal_releases_attempt(env):
    async def exercise():
        await saved(env)
        env.panel.screen, env.panel.card, env.panel.holder = 'ask', CARD, OTHER
        env.bot.rest.create_message.side_effect = hikari.ForbiddenError('url', {}, b'')
        result = await cards.operate(env.panel, 'send', [], env.ctx, env.mongo, env.bot, env.coc)
        assert 'refused' in text(result)
        assert (await env.store.read(OWN))['asks'] == []
    asyncio.run(exercise())


def test_holder_unlinked_before_send_cannot_be_asked(env, monkeypatch):
    async def exercise():
        await saved(env)
        env.panel.screen, env.panel.card, env.panel.holder = 'ask', CARD, OTHER
        original = cards.access.load_accounts.side_effect
        async def linked(uid, fetch):
            return [] if str(uid) == HOLDER else await original(uid, fetch)
        cards.access.load_accounts.side_effect = linked
        with pytest.raises(CardAccessError):
            await cards.operate(env.panel, 'send', [], env.ctx, env.mongo, env.bot, env.coc)
        env.bot.rest.create_message.assert_not_awaited()
    asyncio.run(exercise())


def test_all_screens_obey_discord_limits_and_group_size(env):
    async def exercise():
        await saved(env)
        for screen in ('home', 'update', 'matches', 'ask'):
            env.panel.screen = screen
            components = await cards.render(env.panel, [env.account], {CLAN: 'W' * 100}, env.store)
            built = [c.build() for c in components]
            def walk(value):
                if isinstance(value, dict):
                    yield value
                    for child in value.values():
                        yield from walk(child)
                elif isinstance(value, (list, tuple)):
                    for child in value:
                        yield from walk(child)
            nodes=list(walk(built))
            assert len([n for n in nodes if 'type' in n]) <= 40
            assert sum(len(str(n.get('content','')).encode('utf-16-le')) // 2 for n in nodes) < 4000
            assert all(len(n.get('options',[])) <= 25 for n in nodes)
            assert not any(str(n.get('custom_id','')).startswith('cards_') for n in nodes)
    asyncio.run(exercise())


def test_interaction_replay_is_owner_bound_and_expires(env):
    async def exercise():
        panel = cards._remember(UID)
        panel.tag = OWN
        env.ctx.user.id = int(HOLDER)
        result = await cards.handle(env.ctx, panel.token + '|home', mongo=env.mongo, bot=env.bot, coc_client=env.coc)
        assert 'open your own' in text(result)
        env.bot.rest.fetch_member.assert_not_awaited()
        env.ctx.user.id = int(UID)
        panel.until = 0
        result = await cards.handle(env.ctx, panel.token + '|home', mongo=env.mongo, bot=env.bot, coc_client=env.coc)
        assert 'out of date' in text(result)
    asyncio.run(exercise())


def test_role_lookup_failure_and_partial_accounts_fail_closed(env):
    env.bot.rest.fetch_member.side_effect = asyncio.TimeoutError()
    with pytest.raises(cards.access.CardServiceUnavailable, match='Try again'):
        run(env, 'save')
    assert not env.mongo.card_collections.rows
    env.bot.rest.fetch_member.side_effect = None
    cards.access.load_accounts.side_effect = cards.access.CardServiceUnavailable('Linked accounts could not be checked. Try again.')
    with pytest.raises(cards.access.CardServiceUnavailable):
        run(env, 'home')
    assert not env.mongo.card_collections.rows


def test_concurrent_ask_buttons_send_once(env):
    async def exercise():
        await saved(env)
        panel = cards._remember(UID)
        panel.tag, panel.group, panel.screen, panel.card, panel.holder = OWN, 'pets', 'ask', CARD, OTHER
        env.bot.rest.create_message.side_effect = lambda *args, **kwargs: None
        results = await asyncio.gather(*(
            cards.handle(env.ctx, panel.token + '|send', mongo=env.mongo, bot=env.bot, coc_client=env.coc)
            for _ in range(2)
        ))
        assert env.bot.rest.create_message.await_count == 1
        assert any('already asked' in text(result) for result in results)
    asyncio.run(exercise())


def test_unknown_result_does_not_log_provider_exception(env, caplog):
    async def exercise():
        await saved(env)
        env.panel.screen, env.panel.card, env.panel.holder = 'ask', CARD, OTHER
        env.bot.rest.create_message.side_effect = RuntimeError('secret-response-body')
        await cards.operate(env.panel, 'send', [], env.ctx, env.mongo, env.bot, env.coc)
    asyncio.run(exercise())
    assert 'secret-response-body' not in caplog.text


def test_five_hundred_matches_are_paged_and_ask_reaches_last_member(env):
    async def exercise():
        row = {'tag': OTHER, 'player_name': 'W' * 100, 'clan_tag': CLAN, 'discord_id': HOLDER,
               'updated_at': 1, 'wanted': [CARD], 'offered': [RETURN], 'return_cards': [RETURN], 'two_way': True}
        rows = [dict(row, tag='#' + ''.join('0289PYLQGRJCUV'[int(i)] for i in str(n).zfill(4))) for n in range(500)]
        async def matches(tag, family, *, offset=0, limit=50, **kwargs):
            return {'have': deepcopy(rows[offset:offset+limit]), 'need': deepcopy(rows[offset:offset+limit]),
                    'have_total': 500, 'need_total': 500}
        env.store.matches = matches
        env.panel.screen = 'matches'
        output = await cards.render(env.panel, [env.account], {CLAN: 'G' * 100}, env.store)
        assert 'Page 1 of 125' in text(output)
        assert len(text(output).encode('utf-16-le')) // 2 < 4000
        env.panel.screen, env.panel.page = 'ask', 19
        output = await cards.render(env.panel, [env.account], {CLAN: 'Family'}, env.store)
        payload = [component.build()[0] for component in output]
        def menus(value):
            if isinstance(value, dict):
                if value.get('custom_id','').endswith('|holder'):
                    yield value
                for child in value.values():
                    yield from menus(child)
            elif isinstance(value, (list,tuple)):
                for child in value:
                    yield from menus(child)
        menu, = menus(payload)
        assert len(menu['options']) == 25
        assert menu['options'][-1]['value'] == rows[-1]['tag']
    asyncio.run(exercise())


def test_retired_august_prefix_has_no_new_handler():
    from extensions.components import registered_functions
    assert 'card27' in registered_functions
    assert not cards._id(cards.Panel(UID), 'home').startswith('cards_')


@pytest.mark.parametrize('action', ['holder', 'send'])
def test_forged_holder_linked_to_requester_is_refused(env, action):
    async def exercise():
        await saved(env)
        env.panel.screen, env.panel.card, env.panel.holder = 'ask', CARD, OTHER
        original = cards.access.load_accounts.side_effect
        async def linked(uid, fetch):
            if str(uid) == UID:
                return [deepcopy(env.account), deepcopy(env.holder)]
            return await original(uid, fetch)
        cards.access.load_accounts.side_effect = linked
        with pytest.raises(CardAccessError, match='another member'):
            await cards.operate(env.panel, action, [OTHER] if action == 'holder' else [], env.ctx, env.mongo, env.bot, env.coc)
        assert (await env.store.read(OWN))['asks'] == []
        env.bot.rest.create_message.assert_not_awaited()
    asyncio.run(exercise())


@pytest.mark.parametrize('change', ['left_family','spare_removed','no_longer_needed','same_actor'])
def test_holder_selection_and_send_reject_stale_candidate(env, change):
    async def exercise():
        await saved(env)
        env.panel.screen, env.panel.card, env.panel.holder = 'ask', CARD, OTHER
        if change == 'left_family':
            cards.access.current_membership.return_value = {OWN: CLAN}
        elif change == 'spare_removed':
            await env.store.save_group(OTHER,HOLDER,1,'pets',[RETURN],[],player_name='Holder',clan_tag=CLAN)
        elif change == 'no_longer_needed':
            await env.store.save_group(OWN,UID,1,'pets',[],[RETURN],player_name='Owner',clan_tag=CLAN)
        else:
            env.mongo.card_collections.rows['2027-01:'+OTHER]['discord_id']=UID
        for action in ['holder','send']:
            with pytest.raises((CardAccessError,CardConflict)):
                await cards.operate(env.panel,action,[OTHER] if action=='holder' else [],env.ctx,env.mongo,env.bot,env.coc)
        assert (await env.store.read(OWN))['asks'] == []
        env.bot.rest.create_message.assert_not_awaited()
    asyncio.run(exercise())


def test_current_official_roster_adapter_validates_count_and_bypasses_cache(env):
    async def exercise():
        original=cards.access.current_membership
        cards.access.current_membership=actual_current_membership
        try:
            env.coc.get_clan=AsyncMock(return_value=NS(tag=CLAN,member_count=2,members=[NS(tag=OWN),NS(tag=OTHER)]))
            assert await cards.membership(env.coc,{CLAN:'Family'}) == {OWN:CLAN,OTHER:CLAN}
            env.coc.get_clan.assert_awaited_once_with(CLAN,lookup_cache=False)
            env.coc.get_clan.return_value.member_count=3
            with pytest.raises(cards.access.CardServiceUnavailable):
                await cards.membership(env.coc,{CLAN:'Family'})
        finally:
            cards.access.current_membership=original
    asyncio.run(exercise())


@pytest.mark.parametrize('same_group_return', [True, False])
def test_ask_return_is_scoped_to_selected_card_group(env, same_group_return):
    async def exercise():
        await saved(env)
        await env.store.save_group(OWN,UID,0,'epic_equipment',['giant-gauntlet'],[],player_name='Owner',clan_tag=CLAN)
        await env.store.save_group(OTHER,HOLDER,0,'epic_equipment',[],['giant-gauntlet'],player_name='Holder',clan_tag=CLAN)
        await env.store.save_group(OWN,UID,0,'common_equipment',['rage-vial'],['barbarian-puppet'],player_name='Owner',clan_tag=CLAN)
        await env.store.save_group(OTHER,HOLDER,0,'common_equipment',['barbarian-puppet'],['rage-vial'],player_name='Holder',clan_tag=CLAN)
        if not same_group_return:
            await env.store.save_group(OWN,UID,1,'pets',[CARD],[],player_name='Owner',clan_tag=CLAN)
        # Both groups have a reciprocal trade, but the common equipment
        # suggestion cannot be offered for the selected pet.
        env.panel.screen,env.panel.card,env.panel.holder='ask',CARD,OTHER
        result = await cards.send_ask(env.panel,env.ctx,env.store,env.mongo,env.bot,env.coc,env.account,[env.account],{CLAN:'Family'})
        assert result == 'Ask sent'
        content=env.bot.rest.create_message.call_args.kwargs['content']
        assert 'Barbarian Puppet' not in content
        assert ('Possible card in return: **Unicorn**.' in content) is same_group_return
        assert ('Possible card in return:' in content) is same_group_return
    asyncio.run(exercise())


def test_transient_error_retains_panel_draft_and_retry_restores_editor(env):
    async def exercise():
        panel=cards._remember(UID)
        panel.tag,panel.group,panel.screen=OWN,'pets','update'
        await cards.operate(panel,'have',[CARD],env.ctx,env.mongo,env.bot,env.coc)
        original=cards.access.load_accounts.side_effect
        cards.access.load_accounts.side_effect=cards.access.CardServiceUnavailable('Accounts unavailable. Try again.')
        result=await cards.handle(env.ctx,panel.token+'|save',mongo=env.mongo,bot=env.bot,coc_client=env.coc)
        assert 'Your card draft is kept.' in text(result)
        assert panel.drafts[(OWN,'pets')].have == [CARD]
        payload=result[0].build()[0]
        assert payload['components'][-1]['components'][0]['label']=='Try again'
        assert payload['components'][-1]['components'][0]['custom_id'].endswith('|resume')
        cards.access.load_accounts.side_effect=original
        result=await cards.handle(env.ctx,panel.token+'|resume',mongo=env.mongo,bot=env.bot,coc_client=env.coc)
        assert 'Select Have one and Spares' in text(result)
        assert panel.drafts[(OWN,'pets')].have == [CARD]
        assert not env.mongo.card_collections.rows
    asyncio.run(exercise())


def test_selected_holder_unavailable_during_send_is_not_sent(env):
    async def exercise():
        await saved(env)
        original=cards.access.load_accounts.side_effect
        async def linked(uid,fetch):
            if str(uid)==HOLDER:
                raise cards.access.CardServiceUnavailable('Selected account unavailable. Try again.')
            return await original(uid,fetch)
        cards.access.load_accounts.side_effect=linked
        env.panel.screen,env.panel.card,env.panel.holder='ask',CARD,OTHER
        with pytest.raises(cards.access.CardServiceUnavailable):
            await cards.send_ask(env.panel,env.ctx,env.store,env.mongo,env.bot,env.coc,env.account,[env.account],{CLAN:'Family'})
        env.bot.rest.create_message.assert_not_awaited()
        assert (await env.store.read(OWN))['asks']==[]
    asyncio.run(exercise())


@pytest.mark.parametrize('selected_available',[True,False])
def test_holder_partial_source_and_other_account_failure(env,selected_available):
    async def exercise():
        await saved(env)
        original=cards.access.load_accounts.side_effect
        async def linked(uid,fetch):
            if str(uid)!=HOLDER:
                return await original(uid,fetch)
            async def resolve(*args,**kwargs):
                return NS(sources={OTHER:('ClashPerk',),'#RYY':('ClashPerk',)},unavailable=('ClashKing',),forward_unavailable=('ClashKing',))
            async def player(tag):
                if (tag==OTHER) != selected_available:
                    raise RuntimeError('fixture unavailable')
                return {'tag':tag,'name':'Holder account','current_clan_tag':CLAN}
            return await actual_load_accounts(uid,player,resolver=resolve)
        cards.access.load_accounts.side_effect=linked
        env.panel.screen,env.panel.card,env.panel.holder='ask',CARD,OTHER
        call=cards.send_ask(env.panel,env.ctx,env.store,env.mongo,env.bot,env.coc,env.account,[env.account],{CLAN:'Family'})
        if selected_available:
            assert await call=='Ask sent'
            env.bot.rest.create_message.assert_awaited_once()
        else:
            with pytest.raises(cards.access.CardServiceUnavailable):
                await call
            env.bot.rest.create_message.assert_not_awaited()
    asyncio.run(exercise())


def test_already_asked_recovery_does_not_claim_a_nonexistent_draft(env):
    async def exercise():
        await saved(env)
        panel=cards._remember(UID)
        panel.tag,panel.group,panel.screen,panel.card,panel.holder=OWN,'pets','ask',CARD,OTHER
        await cards.handle(env.ctx,panel.token+'|send',mongo=env.mongo,bot=env.bot,coc_client=env.coc)
        result=await cards.handle(env.ctx,panel.token+'|send',mongo=env.mongo,bot=env.bot,coc_client=env.coc)
        assert 'already asked' in text(result)
        assert 'Your card draft is kept.' not in text(result)
        payload=result[0].build()[0]
        assert payload['components'][-1]['components'][0]['label']=='Back'
        assert payload['components'][-1]['components'][0]['custom_id'].endswith('|resume')
        await cards.handle(env.ctx,panel.token+'|resume',mongo=env.mongo,bot=env.bot,coc_client=env.coc)
        assert panel.screen=='ask'
        assert env.bot.rest.create_message.await_count==1
    asyncio.run(exercise())


@pytest.mark.parametrize('other_available', [True, False])
def test_selected_account_partial_lookup_on_save_keeps_draft_until_explicit_save(env, other_available):
    async def exercise():
        panel = cards._remember(UID)
        panel.tag, panel.group, panel.screen = OWN, 'pets', 'update'
        failed = False
        async def resolve(*args, **kwargs):
            return NS(sources={OWN: ('ClashPerk',), '#RYY': ('ClashPerk',)},
                      unavailable=(), forward_unavailable=())
        async def player(tag):
            if failed and (tag == OWN or not other_available):
                raise RuntimeError('synthetic player unavailable')
            return {'tag': tag, 'name': 'Owner account', 'current_clan_tag': CLAN}
        async def linked(uid, fetch):
            assert str(uid) == UID
            return await actual_load_accounts(uid, player, resolver=resolve)
        cards.access.load_accounts.side_effect = linked
        await cards.operate(panel, 'have', [CARD], env.ctx, env.mongo, env.bot, env.coc)
        draft = panel.drafts[(OWN, 'pets')]
        failed = True
        result = await cards.handle(env.ctx, panel.token + '|save', mongo=env.mongo,
                                    bot=env.bot, coc_client=env.coc)
        assert 'Your card draft is kept.' in text(result)
        assert result[0].build()[0]['components'][-1]['components'][0]['label'] == 'Try again'
        assert panel.tag == OWN and panel.drafts[(OWN, 'pets')] is draft
        assert draft.have == [CARD]
        assert not env.mongo.card_collections.rows
        failed = False
        result = await cards.handle(env.ctx, panel.token + '|resume', mongo=env.mongo,
                                    bot=env.bot, coc_client=env.coc)
        assert 'Select Have one and Spares' in text(result)
        assert panel.tag == OWN and panel.drafts[(OWN, 'pets')] is draft
        assert draft.have == [CARD]
        assert not env.mongo.card_collections.rows  # Resume never replays Save group.
        await cards.handle(env.ctx, panel.token + '|save', mongo=env.mongo,
                           bot=env.bot, coc_client=env.coc)
        assert set(env.mongo.card_collections.rows) == {f'{card_season.SEASON}:{OWN}'}
        assert CARD not in (await env.store.read(OWN))['groups']['pets']['missing']
    asyncio.run(exercise())


@pytest.mark.parametrize('denial', ['ended', 'role', 'wrong_server', 'actor', 'forged_account'])
def test_account_retry_does_not_weaken_terminal_access_denials(env, denial):
    async def exercise():
        panel = cards._remember(UID)
        panel.tag, panel.group, panel.screen = OWN, 'pets', 'update'
        await cards.operate(panel, 'have', [CARD], env.ctx, env.mongo, env.bot, env.coc)
        if denial == 'ended':
            next(iter(env.mongo.bot_config.rows.values()))['enabled'] = False
        elif denial == 'role':
            env.bot.rest.fetch_member.return_value.role_ids = []
        elif denial == 'wrong_server':
            env.ctx.guild_id = 123
        elif denial == 'actor':
            env.ctx.user.id = int(HOLDER)
        else:
            panel.tag = OTHER  # Never verified for this actor, despite another verified tag.
        result = await cards.handle(env.ctx, panel.token + '|save', mongo=env.mongo,
                                    bot=env.bot, coc_client=env.coc)
        assert 'Try again' not in json.dumps(result[0].build()[0])
        assert all(part['type'] == 10 for part in result[0].build()[0]['components'])
        assert panel.drafts[(OWN, 'pets')].have == [CARD]
        assert not env.mongo.card_collections.rows
    asyncio.run(exercise())


@pytest.mark.parametrize('draft_changed', [False, True])
def test_hidden_holder_returns_back_without_sending_or_claiming_untouched_draft(env, draft_changed):
    async def exercise():
        await saved(env)
        panel = cards._remember(UID)
        panel.tag, panel.group = OWN, 'pets'
        await cards.operate(panel, 'update', [], env.ctx, env.mongo, env.bot, env.coc)
        if draft_changed:
            await cards.operate(panel, 'have', [CARD], env.ctx, env.mongo, env.bot, env.coc)
        panel.screen, panel.card, panel.holder = 'ask', CARD, OTHER
        holder = await env.store.read(OTHER)
        await env.store.set_visible(OTHER, HOLDER, holder.get('visibility_revision', 0), False,
                                    player_name='Holder', clan_tag=CLAN)
        result = await cards.handle(env.ctx, panel.token + '|send', mongo=env.mongo,
                                    bot=env.bot, coc_client=env.coc)
        assert 'unavailable' in text(result)
        assert ('Your card draft is kept.' in text(result)) is draft_changed
        assert result[0].build()[0]['components'][-1]['components'][0]['label'] == 'Back'
        assert (await env.store.read(OWN))['asks'] == []
        env.bot.rest.create_message.assert_not_awaited()
        result = await cards.handle(env.ctx, panel.token + '|resume', mongo=env.mongo,
                                    bot=env.bot, coc_client=env.coc)
        assert 'No members have a spare' in text(result)
        env.bot.rest.create_message.assert_not_awaited()
    asyncio.run(exercise())


def test_definitively_refused_ask_uses_back_and_saved_group_comparison(env):
    async def exercise():
        await saved(env)
        panel = cards._remember(UID)
        panel.tag, panel.group = OWN, 'pets'
        await cards.operate(panel, 'update', [], env.ctx, env.mongo, env.bot, env.coc)
        panel.screen, panel.card, panel.holder = 'ask', CARD, OTHER
        env.bot.rest.create_message.side_effect = hikari.ForbiddenError('fixture', {}, b'', 'refused', 0)
        result = await cards.handle(env.ctx, panel.token + '|send', mongo=env.mongo,
                                    bot=env.bot, coc_client=env.coc)
        assert 'Discord refused' in text(result)
        assert 'Your card draft is kept.' not in text(result)
        assert result[0].build()[0]['components'][-1]['components'][0]['label'] == 'Back'
        assert (await env.store.read(OWN))['asks'] == []
        await cards.handle(env.ctx, panel.token + '|resume', mongo=env.mongo,
                           bot=env.bot, coc_client=env.coc)
        assert env.bot.rest.create_message.await_count == 1
    asyncio.run(exercise())


def test_confirmed_deleted_selected_account_is_denied_without_account_switch(env):
    async def exercise():
        panel = cards._remember(UID)
        panel.tag, panel.group, panel.screen = OWN, 'pets', 'update'
        await cards.operate(panel, 'have', [CARD], env.ctx, env.mongo, env.bot, env.coc)
        async def resolve(*args, **kwargs):
            return NS(sources={OWN: ('ClashPerk',), '#RYY': ('ClashPerk',)},
                      unavailable=(), forward_unavailable=())
        async def player(tag):
            if tag == OWN:
                failure = RuntimeError('synthetic confirmed deletion')
                failure.status = 404
                raise failure
            return {'tag': tag, 'name': 'Other owner account', 'current_clan_tag': CLAN}
        async def linked(uid, fetch):
            return await actual_load_accounts(uid, player, resolver=resolve)
        cards.access.load_accounts.side_effect = linked
        result = await cards.handle(env.ctx, panel.token + '|save', mongo=env.mongo,
                                    bot=env.bot, coc_client=env.coc)
        assert all(part['type'] == 10 for part in result[0].build()[0]['components'])
        assert panel.tag == OWN and panel.drafts[(OWN, 'pets')].have == [CARD]
        assert not env.mongo.card_collections.rows
    asyncio.run(exercise())


def test_holder_hidden_between_candidate_and_record_ask_returns_back_without_send(env, monkeypatch):
    async def exercise():
        await saved(env)
        panel = cards._remember(UID)
        panel.tag, panel.group, panel.screen, panel.card, panel.holder = OWN, 'pets', 'ask', CARD, OTHER
        original = cards.CardCollections.record_ask
        async def hide_then_record(store, *args, **kwargs):
            holder = await store.read(OTHER)
            await store.set_visible(OTHER, HOLDER, holder.get('visibility_revision', 0), False,
                                    player_name='Holder', clan_tag=CLAN)
            return await original(store, *args, **kwargs)
        monkeypatch.setattr(cards.CardCollections, 'record_ask', hide_then_record)
        result = await cards.handle(env.ctx, panel.token + '|send', mongo=env.mongo,
                                    bot=env.bot, coc_client=env.coc)
        assert 'unavailable' in text(result)
        assert result[0].build()[0]['components'][-1]['components'][0]['label'] == 'Back'
        assert (await env.store.read(OWN))['asks'] == []
        env.bot.rest.create_message.assert_not_awaited()
        await cards.handle(env.ctx, panel.token + '|resume', mongo=env.mongo,
                           bot=env.bot, coc_client=env.coc)
        env.bot.rest.create_message.assert_not_awaited()
    asyncio.run(exercise())


def test_record_ask_requester_denial_stays_terminal(env, monkeypatch):
    async def exercise():
        await saved(env)
        panel = cards._remember(UID)
        panel.tag, panel.group, panel.screen, panel.card, panel.holder = OWN, 'pets', 'ask', CARD, OTHER
        monkeypatch.setattr(cards.CardCollections, 'record_ask',
                            AsyncMock(side_effect=CardAccessError('Select one of your linked accounts.')))
        result = await cards.handle(env.ctx, panel.token + '|send', mongo=env.mongo,
                                    bot=env.bot, coc_client=env.coc)
        assert all(part['type'] == 10 for part in result[0].build()[0]['components'])
        env.bot.rest.create_message.assert_not_awaited()
        assert (await env.store.read(OWN))['asks'] == []
    asyncio.run(exercise())


@pytest.mark.parametrize("markup", ["<:th18:123456789012345678>", "", "not emoji"])
def test_account_menu_town_hall_emoji_clan_description_and_fallback(env, monkeypatch, markup):
    monkeypatch.setattr(cards, "town_hall_emoji", lambda level: markup)
    account = {**env.account, "name": "Player", "town_hall": 18}
    option = cards._account_menu(env.panel, [account]).build()[0]["components"][0]["options"][0]
    assert option["value"] == OWN and option["default"]
    assert option["description"] == "Family"
    if markup.startswith("<:"):
        assert option["label"] == "Player"
        assert int(option["emoji"]["id"]) == 123456789012345678
        assert cards._account_emoji(account).name == "th18"
    else:
        assert option["label"] == "TH18 Player"
        assert "emoji" not in option
    home = text(cards._home(env.panel, account, {"groups": {}}))
    assert (markup if markup.startswith("<:") else "TH18") + " Player" in home


def test_discord_accounts_keep_shared_order_and_25_option_pages(env, monkeypatch):
    alphabet = "0289PYLQGRJCUV"
    profiles = [{"tag": "#P" + letter + "Y", "name": f"Account {index:02}",
                 "clan_tag": CLAN, "clan_name": "Family", "town_hall": index % 19 + 1}
                for index, letter in enumerate(alphabet)]
    profiles += [{**row, "tag": row["tag"] + "P", "name": row["name"] + " extra"} for row in profiles]
    profile_by_tag = {row["tag"]: row for row in profiles}
    async def resolve(*args, **kwargs):
        return NS(sources={tag: ("ClashPerk",) for tag in profile_by_tag}, unavailable=(), forward_unavailable=())
    async def player(tag):
        return profile_by_tag[tag]
    async def linked(uid, fetch):
        return await actual_load_accounts(uid, player, resolver=resolve)
    cards.access.load_accounts.side_effect = linked
    monkeypatch.setattr(cards, "town_hall_emoji", lambda level: "")
    env.panel.tag = ""
    output = run(env, "home")
    options = output[0].build()[0]["components"][1]["components"][0]["options"]
    expected = sorted(profiles, key=lambda row: (-row["town_hall"], row["name"].casefold(), row["tag"]))
    assert env.panel.tag == expected[0]["tag"]
    assert len(options) == 25 and [row["value"] for row in options] == [row["tag"] for row in expected[:25]]
    output = run(env, "accounts_next")
    options = output[0].build()[0]["components"][1]["components"][0]["options"]
    assert len(options) == 3 and [row["value"] for row in options] == [row["tag"] for row in expected[25:]]
    assert env.panel.tag == expected[0]["tag"]
    assert not env.mongo.card_collections.rows


def test_missing_selected_account_during_link_source_outage_keeps_retry_and_draft(env):
    async def exercise():
        panel = cards._remember(UID)
        panel.tag, panel.group, panel.screen = OWN, "pets", "update"
        await cards.operate(panel, "have", [CARD], env.ctx, env.mongo, env.bot, env.coc)
        draft = panel.drafts[(OWN, "pets")]
        original = cards.access.load_accounts.side_effect
        cards.access.load_accounts.side_effect = None
        cards.access.load_accounts.return_value = cards.access.LinkedAccounts([env.holder], source_failed=True)
        result = await cards.handle(env.ctx, panel.token + "|save", mongo=env.mongo, bot=env.bot, coc_client=env.coc)
        assert "Linked accounts could not be checked. Try again." in text(result)
        assert "Your card draft is kept." in text(result)
        assert panel.tag == OWN and panel.drafts[(OWN, "pets")] is draft
        assert not env.mongo.card_collections.rows
        cards.access.load_accounts.side_effect = original
        await cards.handle(env.ctx, panel.token + "|resume", mongo=env.mongo, bot=env.bot, coc_client=env.coc)
        assert panel.tag == OWN and panel.drafts[(OWN, "pets")] is draft
        assert not env.mongo.card_collections.rows
    asyncio.run(exercise())


def test_account_page_shrink_keeps_selected_account_and_valid_menu(env):
    async def exercise():
        env.panel.account_page = 1
        second = {**env.account, "tag": "#RYY", "name": "Second account"}
        output = await cards.render(env.panel, [env.account, second], {CLAN: "Family"}, env.store)
        menu = output[0].build()[0]["components"][1]["components"][0]
        assert env.panel.account_page == 0
        assert [option["value"] for option in menu["options"]] == [OWN, "#RYY"]
        assert menu["options"][0]["default"]
        assert env.panel.tag == OWN
        assert not env.mongo.card_collections.rows
    asyncio.run(exercise())


def test_all_linked_profiles_returning_404_show_no_linked_accounts(env):
    async def exercise():
        async def resolve(*args, **kwargs):
            return NS(sources={OWN: ('ClashPerk',)}, unavailable=(), forward_unavailable=())
        async def player(tag):
            failure = RuntimeError('Synthetic confirmed profile deletion')
            failure.status = 404
            raise failure
        async def linked(uid, fetch):
            return await actual_load_accounts(uid, player, resolver=resolve)
        cards.access.load_accounts.side_effect = linked
        panel = cards._remember(UID)
        panel.tag = OWN
        result = await cards.handle(env.ctx, panel.token + '|home', mongo=env.mongo,
                                    bot=env.bot, coc_client=env.coc)
        assert 'No linked accounts' in text(result)
        assert 'Link an account, then refresh.' in text(result)
        assert 'could not be checked' not in text(result)
        assert panel.tag == OWN
        assert not env.mongo.card_collections.rows
    asyncio.run(exercise())



def test_partial_timeout_keeps_selection_draft_and_offers_explicit_loaded_account_switch(env):
    async def exercise():
        panel = cards._remember(UID)
        panel.tag, panel.group, panel.screen = OWN, 'pets', 'update'
        await cards.operate(panel, 'have', [CARD], env.ctx, env.mongo, env.bot, env.coc)
        draft = panel.drafts[(OWN, 'pets')]
        loaded = {**env.account, 'tag': '#RYY', 'name': 'Loaded account'}
        async def resolve(*args, **kwargs):
            return NS(sources={OWN: ('ClashPerk',), '#RYY': ('ClashKing',)},
                      unavailable=(), forward_unavailable=())
        async def player(tag):
            if tag == OWN:
                raise TimeoutError('Synthetic player timeout')
            return loaded
        async def linked(uid, fetch):
            return await actual_load_accounts(uid, player, resolver=resolve)
        cards.access.load_accounts.side_effect = linked
        result = await cards.handle(env.ctx, panel.token + '|save', mongo=env.mongo,
                                    bot=env.bot, coc_client=env.coc)
        assert 'Linked accounts could not be checked. Try again.' in text(result)
        assert panel.tag == OWN and panel.drafts[(OWN, 'pets')] is draft
        menu = next(part['components'][0] for part in result[0].build()[0]['components']
                    if part['type'] == 1 and part['components'][0]['type'] == 3)
        assert [option['value'] for option in menu['options']] == ['#RYY']
        env.ctx.interaction.values = ['#RYY']
        await cards.handle(env.ctx, panel.token + '|account', mongo=env.mongo, bot=env.bot, coc_client=env.coc)
        assert panel.tag == '#RYY' and panel.drafts[(OWN, 'pets')] is draft
        assert not env.mongo.card_collections.rows
        env.ctx.interaction.values = [OTHER]
        result = await cards.handle(env.ctx, panel.token + '|account', mongo=env.mongo, bot=env.bot, coc_client=env.coc)
        assert 'Select one of your linked accounts.' in text(result)
        assert panel.tag == '#RYY' and panel.drafts[(OWN, 'pets')] is draft
    asyncio.run(exercise())


@pytest.mark.parametrize('failure', ['profile', 'source'])
def test_partial_initial_accounts_show_incomplete_notice_and_retry_while_remaining_usable(env, failure):
    async def exercise():
        panel = cards._remember(UID)
        panel.group = "pets"
        cards.access.load_accounts.side_effect = None
        cards.access.load_accounts.return_value = cards.access.LinkedAccounts(
            [deepcopy(env.account)], failed_tags=[OTHER] if failure == 'profile' else (),
            source_failed=failure == 'source')
        result = await cards.operate(panel, 'home', [], env.ctx, env.mongo, env.bot, env.coc)
        assert text(result).count('Some linked accounts could not be checked. Try again.') == 1
        assert 'Update cards' in str(result[0].build())
        assert panel.tag == OWN
        retry = next(part['components'][0] for part in result[0].build()[0]['components']
                     if part['type'] == 1 and part['components'][0].get('label') == 'Try again')
        assert retry['custom_id'] == cards._id(panel, 'resume')
        await cards.operate(panel, 'update', [], env.ctx, env.mongo, env.bot, env.coc)
        await cards.operate(panel, 'have', [CARD], env.ctx, env.mongo, env.bot, env.coc)
        await cards.operate(panel, 'save', [], env.ctx, env.mongo, env.bot, env.coc)
        assert CARD not in (await env.store.read(OWN))['groups']['pets']['missing']
        cards.access.load_accounts.return_value = cards.access.LinkedAccounts([deepcopy(env.account)])
        result = await cards.handle(env.ctx, panel.token + '|resume', mongo=env.mongo,
                                    bot=env.bot, coc_client=env.coc)
        assert 'Some linked accounts could not be checked.' not in text(result)
        assert panel.tag == OWN
    asyncio.run(exercise())


def test_deleted_profile_with_loaded_discord_account_shows_no_incomplete_notice(env):
    async def exercise():
        async def resolve(*args, **kwargs):
            return NS(sources={OWN: ('ClashPerk',), OTHER: ('ClashKing',)},
                      unavailable=(), forward_unavailable=())
        async def player(tag):
            if tag == OTHER:
                failure = RuntimeError('Synthetic confirmed profile deletion')
                failure.status = 404
                raise failure
            return deepcopy(env.account)
        async def linked(uid, fetch):
            return await actual_load_accounts(uid, player, resolver=resolve)
        cards.access.load_accounts.side_effect = linked
        result = await cards.operate(env.panel, 'home', [], env.ctx, env.mongo, env.bot, env.coc)
        assert 'could not be checked' not in text(result)
        assert 'No linked accounts' not in text(result)
        assert 'Owner' in text(result)
        assert env.panel.tag == OWN
    asyncio.run(exercise())
