"""Isolated decision-copy rendering and edited-card recovery, never Discord I/O."""

import asyncio
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from hikari.impl import EntityFactoryImpl

from extensions.commands.tickets import resolve
from utils import ticket_decision_cards as cards, ticket_decision_content as content

KINDS = ('approve', 'deny_fwa', 'deny_main', 'deny_custom')


def template(kind):
    return content.defaults('approval' if kind == 'approve' else 'denial')


def doc(kind='approve'):
    return dict(_id='fixture', guild_id=1, venue='thread', user_id=22,
                location={'id':44,'staff_space_id':55}, ticket_type='main',
                ticket_number=1, handled_by=33,
                resolution_effects={'marker':'decision1','kind':kind})


def sent(kind, *, user_id=22, saved=None, author=99, nonce=None, message_id=123):
    return NS(id=message_id, author=NS(id=author), content='', nonce=nonce,
              components=cards.components(kind, user_id=user_id, ticket_type='main',
                                          template=saved or template(kind), reason='Reason'))


@pytest.mark.parametrize('testing', [False, True])
@pytest.mark.parametrize('ticket_type', ['main','fwa','account'])
@pytest.mark.parametrize('kind', KINDS)
def test_all_default_card_builders_equal_pre398_golden(kind,ticket_type,testing):
    expected=json.loads((Path(__file__).parent/'fixtures/ticket_decision_cards_398_defaults.json').read_text())
    result=cards.components(kind,user_id=22,ticket_type=ticket_type,template=template(kind),
                            reason='Fixture custom reason',testing=testing)
    assert repr(result)==expected[f'{testing}:{ticket_type}:{kind}']


@pytest.mark.parametrize('kind',KINDS)
def test_preview_and_fixed_frame_and_mentions(kind):
    result=cards.components(kind,user_id=None,ticket_type='main',template=template(kind),reason='Your reason goes here.')
    assert '@Applicant' in repr(result) and '<@' not in repr(result)
    approved=kind=='approve'
    assert result[0].accent_color == (resolve.WU_GREEN if approved else resolve.WU_RED)
    assert ('Approved.png' if approved else 'Denied.png') in repr(result)
    assert ('Green_Footer.png' if approved else 'Red_Footer.png') in repr(result)


@pytest.mark.parametrize('field,kind,ticket_type',[
 ('application_approved','approve','main'),('account_approved','approve','account'),
 ('application_opening','deny_fwa','main'),('application_opening','deny_main','main'),
 ('application_opening','deny_custom','main'),('fwa_reason','deny_fwa','fwa'),
 ('main_reason','deny_main','main'),('account_opening','deny_custom','account')])
def test_each_saved_field_only_reaches_matching_card(field,kind,ticket_type):
    saved=template(kind)
    for key in saved['sections']:saved['sections'][key]['body']='Edited '+key
    result=cards.components(kind,user_id=22,ticket_type=ticket_type,template=saved,reason='Custom')
    assert 'Edited '+field in repr(result)
    for key in saved['sections']:
        if key==field or (kind!='approve' and key in ('application_opening','account_opening')):
            continue
        if kind in ('deny_fwa','deny_main') and key==('fwa_reason' if kind=='deny_fwa' else 'main_reason'):
            continue
        assert 'Edited '+key not in repr(result)


@pytest.mark.parametrize('kind',KINDS)
def test_saved_copy_has_only_applicant_allowed_mention_and_candidate_nonce(kind):
    async def run():
        saved=template(kind)
        for value in saved['sections'].values():value['body']='@everyone <@&444> <@777>'
        rest=NS(create_message=AsyncMock())
        await resolve.run_side_effects(NS(rest=rest),NS(),kind=kind,ticket=doc(kind),
                                      reason='@everyone <@888>',marker='decision1',template=saved)
        kwargs=rest.create_message.await_args.kwargs
        assert kwargs['mentions_everyone'] is False
        assert kwargs['role_mentions'] is False and kwargs['user_mentions']==[22]
        assert kwargs['nonce']==sha256(b'candidate:decision1').hexdigest()[:24]
    asyncio.run(run())


@pytest.mark.parametrize('kind',KINDS)
def test_edited_card_is_recognized_without_nonce_or_words(kind):
    saved=template(kind)
    for value in saved['sections'].values():value['body']='Completely different words'
    message=sent(kind,saved=saved)
    assert resolve._is_notification_card(message,kind,user_id=22)
    assert not resolve._is_notification_card(message,kind,user_id=223)
    opposite='deny_custom' if kind=='approve' else 'approve'
    assert not resolve._is_notification_card(message,opposite,user_id=22)


def test_real_fetched_hikari_thumbnail_retains_cdn_filename_without_nonce():
    factory=EntityFactoryImpl(NS())
    component={'type':17,'id':1,'accent_color':123,'components':[
        {'type':9,'id':2,'components':[{'type':10,'id':3,'content':'<@22> Edited text'}],
         'accessory':{'type':11,'id':4,'media':{'url':'https://cdn.discordapp.com/attachments/1/2/Approved.png?ex=abc&hm=def'}}}]}
    message=factory.deserialize_message({
        'id':'123','channel_id':'44','guild_id':'1',
        'author':{'id':'99','username':'Fixture','discriminator':'0000','avatar':None,'bot':True},
        'timestamp':'2026-12-30T01:00:00+00:00','edited_timestamp':None,
        'content':'','tts':False,'mention_everyone':False,'mentions':[],
        'mention_roles':[],'attachments':[],'embeds':[],'pinned':False,
        'type':0,'flags':32768,'components':[component],
    })
    assert message.nonce is None
    assert resolve._is_notification_card(message,'approve',user_id=22)
    assert not resolve._is_notification_card(message,'deny_custom',user_id=22)


@pytest.mark.parametrize('author,user_id,kind,expected',[
 (99,22,'approve',True),(98,22,'approve',False),(22,22,'approve',False),
 (99,223,'approve',False),(99,22,'deny_custom',False)])
def test_history_requires_same_application_applicant_and_decision(author,user_id,kind,expected):
    async def run():
        message=sent('approve',author=author,user_id=user_id)
        rest=NS(fetch_messages=lambda _:AsyncMockResult([message]))
        assert await resolve._notification_exists(rest,44,'decision1',bot_user_id=99,kind=kind,user_id=22) is expected
    asyncio.run(run())


class AsyncMockResult:
    def __init__(self, values):self.values=values
    async def to_list(self):return self.values


@pytest.mark.parametrize('field', ['content','components'])
def test_legacy_marker_still_recovers_only_bot_owned_message(field):
    async def run():
        message=NS(author=NS(id=99),content='',components=[])
        if field=='content':message.content='-# decision1'
        else:message.components=[NS(content='-# decision1')]
        rest=NS(fetch_messages=lambda _:AsyncMockResult([message]))
        assert await resolve._notification_exists(rest,44,'decision1',bot_user_id=99,kind='approve',user_id=22)
        message.author.id=22
        assert not await resolve._notification_exists(rest,44,'decision1',bot_user_id=99,kind='approve',user_id=22)
    asyncio.run(run())


@pytest.mark.parametrize('fault', ['failure','timeout','invalid'])
def test_bounded_settings_read_falls_back_whole_item_without_saved_words(monkeypatch,caplog,fault):
    async def run():
        async def load(*args):
            if fault=='failure':raise RuntimeError('private saved text')
            if fault=='timeout':await asyncio.sleep(1)
            result=template('deny_fwa');result['sections']['main_reason']['body']=''
            result['sections']['fwa_reason']['body']='private saved text'
            return result
        monkeypatch.setattr(content,'load',load)
        monkeypatch.setattr(resolve,'DECISION_TEMPLATE_TIMEOUT',.001)
        result=await resolve._decision_template(NS(),doc('deny_fwa'),'deny_fwa')
        assert result==template('deny_fwa')
        assert 'private saved text' not in caplog.text
    asyncio.run(run())


def test_staff_record_uses_same_saved_default_reason():
    saved=template('deny_fwa');saved['sections']['fwa_reason']['body']='Edited reason'
    assert 'Edited reason' in repr(resolve._staff_decision_components(doc('deny_fwa'),'deny_fwa',template=saved))


def test_maximum_denial_is_under_discord_text_limit():
    for kind in ('deny_fwa','deny_main','deny_custom'):
        saved=template(kind)
        for field in saved['sections']:saved['sections'][field]['body']='x'*content.LIMITS[field]
        result=cards.components(kind,user_id=9223372036854775807,ticket_type='main',template=saved,reason='x'*1000)
        assert len(result[0].components[0].components[0].content)<4000


def resolution_harness(monkeypatch, kind):
    current=doc(kind)
    effects=current['resolution_effects']
    effects.update(notification={'state':'pending'},staff_notification={'state':'pending'},
                   staff_context={'state':'delivered'},hub={'state':'requested'},
                   thread_names_candidate={'state':'delivered'},thread_names_staff={'state':'delivered'})
    messages=[]

    async def create(**kwargs):
        message=NS(id=100+len(messages),author=NS(id=99),content='',components=kwargs['components'],
                   channel_id=kwargs['channel'])
        messages.append(message)
        return message

    async def checkpoint(*args,step,state,**kwargs):
        effects[step]={'state':state,'message_id':kwargs.get('message_id')}
        return True

    rest=NS(create_message=AsyncMock(side_effect=create),
            fetch_messages=lambda channel:AsyncMockResult([m for m in messages if m.channel_id==channel]))
    monkeypatch.setattr(resolve,'_checkpoint_effect',checkpoint)
    monkeypatch.setattr(resolve,'_finalize_effects',AsyncMock(return_value=True))
    monkeypatch.setattr(resolve.store,'find_one',AsyncMock(side_effect=lambda *a,**k: current))
    monkeypatch.setattr(resolve,'_ensure_notification_thread_writable',AsyncMock())
    return current,NS(rest=rest,get_me=lambda:NS(id=99)),messages,checkpoint


@pytest.mark.parametrize('kind',KINDS)
def test_one_read_per_resolution_gives_same_loaded_copy_to_both_channels(monkeypatch,kind):
    async def run():
        current,bot,messages,_=resolution_harness(monkeypatch,kind)
        saved=template(kind)
        for section in saved['sections'].values():section['body']='Saved text'
        read=AsyncMock(return_value=saved)
        monkeypatch.setattr(content,'load',read)
        result=await resolve._process_resolution_effects_owned(bot,NS(),current)
        assert result.won and read.await_count==1 and len(messages)==2
        candidate=next(m for m in messages if m.channel_id==44)
        staff=next(m for m in messages if m.channel_id==55)
        assert 'Saved text' in repr(candidate.components)
        if kind == 'approve':
            assert 'Saved text' not in repr(staff.components)
            assert 'Warriors United accepted the recruit.' in repr(staff.components)
        elif kind != 'deny_custom':
            assert 'Saved text' in repr(staff.components)
        assert read.await_args.args[1:]==(1,'approval' if kind=='approve' else 'denial')
    asyncio.run(run())


@pytest.mark.parametrize('kind',KINDS)
def test_crash_after_send_then_text_edit_recovers_by_shape_without_duplicate(monkeypatch,kind):
    async def run():
        current,bot,messages,checkpoint=resolution_harness(monkeypatch,kind)
        # Staff retry has separate semantics. Exercise the applicant send/checkpoint window.
        current['resolution_effects']['staff_notification']={'state':'delivered'}
        saved=template(kind)
        for section in saved['sections'].values():section['body']='First saved words'
        read=AsyncMock(side_effect=lambda *a:deepcopy(saved))
        monkeypatch.setattr(content,'load',read)
        failed=False
        async def crash(*args,step,state,**kwargs):
            nonlocal failed
            if step=='notification' and state=='delivered' and not failed:
                failed=True
                raise RuntimeError('simulated crash after Discord accepted')
            return await checkpoint(*args,step=step,state=state,**kwargs)
        monkeypatch.setattr(resolve,'_checkpoint_effect',crash)
        first=await resolve._process_resolution_effects_owned(bot,NS(),current)
        assert not first.won and len(messages)==1
        for section in saved['sections'].values():section['body']='Second saved words'
        second=await resolve._process_resolution_effects_owned(bot,NS(),current)
        assert second.won and len(messages)==1
        assert 'First saved words' in repr(messages[0].components)
        assert read.await_count==2
    asyncio.run(run())


@pytest.mark.parametrize('with_id',[False,True])
@pytest.mark.parametrize('previous,current_kind',[('approve','deny_custom'),('deny_custom','approve')])
def test_changed_decision_removes_old_edited_card_once_and_sends_new_once(monkeypatch,with_id,previous,current_kind):
    async def run():
        current,bot,messages,_=resolution_harness(monkeypatch,current_kind)
        current['resolution_effects'].update(overturn=True,staff_notification={'state':'delivered'})
        saved=template(previous)
        for section in saved['sections'].values():section['body']='Earlier edited words'
        old=sent(previous,saved=saved)
        old.channel_id=44
        messages.append(old)
        if with_id:current['resolution_effects']['previous_notification_message_id']=old.id
        deleted=[]
        async def delete(channel,message_id):
            deleted.append(message_id)
            messages[:]=[m for m in messages if m.id!=message_id]
        bot.rest.delete_message=AsyncMock(side_effect=delete)
        monkeypatch.setattr(resolve.store,'update_one',AsyncMock())
        monkeypatch.setattr(content,'load',AsyncMock(return_value=template(current_kind)))
        assert (await resolve._process_resolution_effects_owned(bot,NS(),current)).won
        assert deleted==[old.id] and len(messages)==1
        assert resolve._is_notification_card(messages[0],current_kind,user_id=22)
        assert (await resolve._process_resolution_effects_owned(bot,NS(),current)).won
        assert deleted==[old.id] and len(messages)==1
    asyncio.run(run())


@pytest.mark.parametrize('fault',['failure','timeout','invalid'])
def test_settings_fault_sends_standard_once_without_notification_failure(monkeypatch,fault):
    async def run():
        current,bot,messages,_=resolution_harness(monkeypatch,'deny_fwa')
        current['resolution_effects']['staff_notification']={'state':'delivered'}
        async def load(*args):
            if fault=='failure':raise RuntimeError('settings unavailable')
            if fault=='timeout':await asyncio.sleep(1)
            saved=template('deny_fwa');saved['sections']['main_reason']['body']=''
            return saved
        monkeypatch.setattr(content,'load',load)
        monkeypatch.setattr(resolve,'DECISION_TEMPLATE_TIMEOUT',.001)
        assert (await resolve._process_resolution_effects_owned(bot,NS(),current)).won
        assert (await resolve._process_resolution_effects_owned(bot,NS(),current)).won
        assert len(messages)==1
        assert content.defaults('denial')['sections']['fwa_reason']['body'].split('\n')[0] in repr(messages[0].components)
        assert current['resolution_effects']['notification']['state']=='delivered'
    asyncio.run(run())


def test_thumbnail_and_applicant_must_share_same_section():
    message=sent('approve',user_id=223)
    message.components.append(NS(content='<@22> Arbitrary neighbouring text'))
    assert not resolve._is_notification_card(message,'approve',user_id=22)


def test_non_decision_cards_and_conflicting_nonce_do_not_match():
    async def run():
        nonce=sha256(b'candidate:decision1').hexdigest()[:24]
        for text in ('Ticket closed','Ticket reopened','Welcome','Inactivity reminder','Staff decision record'):
            message=NS(content=text,components=[],author=NS(id=99))
            rest=NS(fetch_messages=lambda _:AsyncMockResult([message]))
            assert not await resolve._notification_exists(rest,44,'decision1',bot_user_id=99,kind='approve',user_id=22)
        for message in (sent('approve',user_id=223,nonce=nonce),sent('deny_custom',nonce=nonce)):
            rest=NS(fetch_messages=lambda _:AsyncMockResult([message]))
            assert not await resolve._notification_exists(rest,44,'decision1',bot_user_id=99,kind='approve',user_id=22)
    asyncio.run(run())


@pytest.mark.parametrize('ticket_type', ['main', 'fwa', 'account'])
@pytest.mark.parametrize('edited', [False, True])
@pytest.mark.parametrize('overturn', [False, True])
@pytest.mark.parametrize('testing', [False, True])
def test_approval_staff_summary_is_fixed_and_applicant_copy_is_independent(
    ticket_type, edited, overturn, testing,
):
    current = doc('approve')
    current['ticket_type'] = ticket_type
    current['resolution_effects']['overturn'] = overturn
    if testing:
        current['mode'] = 'test'
    saved = template('approve')
    if edited:
        for field in saved['sections'].values():
            field['body'] = 'Edited applicant words @everyone <@777>'
    before_applicant = repr(cards.components(
        'approve', user_id=22, ticket_type=ticket_type, template=saved, testing=testing,
    ))
    staff = resolve._staff_decision_components(current, 'approve', template=saved)
    expected_summary = (
        'TEST MODE — simulated decision.\nApproved' if testing else
        'Staff approved the account.' if ticket_type == 'account' else
        'Warriors United accepted the recruit.'
    )
    assert staff[0].components[1].content == expected_summary
    assert 'Edited applicant words' not in repr(staff)
    assert ('This decision replaces the earlier decision.' in repr(staff)) is overturn
    after_applicant = repr(cards.components(
        'approve', user_id=22, ticket_type=ticket_type, template=saved, testing=testing,
    ))
    assert before_applicant.encode() == after_applicant.encode()
    if edited and not testing:
        assert 'Edited applicant words' in after_applicant


@pytest.mark.parametrize('kind', ['deny_fwa', 'deny_main', 'deny_custom'])
@pytest.mark.parametrize('ticket_type', ['main', 'account'])
@pytest.mark.parametrize('testing', [False, True])
@pytest.mark.parametrize('overturn', [False, True])
def test_staff_denial_keeps_saved_or_custom_reason(kind, ticket_type, testing, overturn):
    current = doc(kind)
    current['ticket_type'] = ticket_type
    current['denial_reason'] = 'Custom reason fixture'
    current['resolution_effects']['overturn'] = overturn
    if testing:
        current['mode'] = 'test'
    saved = template(kind)
    saved['sections']['fwa_reason']['body'] = 'Edited FWA reason'
    saved['sections']['main_reason']['body'] = 'Edited Main reason'
    expected = (
        'Custom reason fixture' if kind == 'deny_custom' else
        'Edited FWA reason' if kind == 'deny_fwa' else 'Edited Main reason'
    )
    if testing:
        expected = 'TEST MODE — simulated decision.\nCustom reason fixture'
    elif ticket_type == 'account' and kind == 'deny_custom':
        expected = 'Staff denied the account.\n' + expected
    staff = resolve._staff_decision_components(current, kind, template=saved)
    assert staff[0].components[1].content == expected
