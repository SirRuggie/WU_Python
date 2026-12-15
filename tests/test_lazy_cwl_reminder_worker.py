import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import coc
import pytest

from extensions.tasks import lazy_cwl_reminders as worker
from extensions.tasks import war_reminders as ordinary
from utils import war_reminders as reminders
from utils.lazy_cwl_reminder_store import settings


class Store:
    def __init__(self):
        self.config = {**settings(), 'enabled':True, 'channel_id':'123456789012345678',
                       'version':1, '_member_season_id':2, '_member_cycle':'2026-12'}
        self.receipts = {}
        self.status = {}
        self.own = set()

    async def get_settings(self):
        return dict(self.config)

    async def own_reminders_enabled(self, tags):
        return self.own & set(tags)

    async def record_status(self, tag, **values):
        self.status[tag] = values

    async def claim_delivery(self, key, **values):
        if key in self.receipts:
            return False
        self.receipts[key] = values
        return True

    async def finish_delivery(self, key, **values):
        self.receipts[key].update(values)

    async def delivered_or_claimed(self, key):
        return key in self.receipts


@pytest.fixture
def setup(monkeypatch):
    store = Store()
    now = datetime.now(timezone.utc)
    war = reminders.sample({'tag':'#P2Y','name':'Lazy'},'60')
    war.update(start=now-timedelta(hours=23),end=now+timedelta(minutes=59,seconds=50),limit=1)
    raw = NS(is_cwl=True,war_tag='#P2Q',state='inWar')
    hosts = dict(season_id=2,cycle='2026-12',clans=[dict(tag='#P2Y',name='Lazy')])
    monkeypatch.setattr(worker,'LazyCwlReminderStore',lambda db:store)
    monkeypatch.setattr(worker,'read_lazy_hosting_clans',AsyncMock(side_effect=lambda db:hosts))
    monkeypatch.setattr(reminders,'snapshot',lambda *_:war)
    monkeypatch.setattr(worker.coc_maintenance,'in_maintenance',lambda:False)
    bot = NS(rest=NS(fetch_channel=AsyncMock(return_value=NS(guild_id=reminders.GUILD_ID,type=0)),
                     create_message=AsyncMock(return_value=NS(id=1))))
    client = NS(get_current_war=AsyncMock(return_value=raw))
    links = NS(linked_owners=AsyncMock(return_value={}))
    mongo = NS(clans=NS(find_one=AsyncMock(return_value={'tag': '#P2Y', 'type': 'CWL'})))
    args = (mongo,client,bot,links,dict(store.config),dict(tag='#P2Y',name='Lazy'))
    return store,war,raw,hosts,bot,links,args


def test_due_cwl_threshold_is_claimed_once(setup):
    store,war,raw,hosts,bot,links,args=setup
    async def run():
        await asyncio.gather(worker.scan_clan(*args),worker.scan_clan(*args))
    asyncio.run(run())
    assert bot.rest.create_message.await_count==1
    assert len(store.receipts)==1
    assert next(iter(store.receipts)).startswith('lazy:#P2Y:')
    assert next(iter(store.receipts.values()))['clan_name'] == args[-1]['name']


@pytest.mark.parametrize('change',['normal','no_tag','own','maintenance'])
def test_ineligible_wars_never_send(setup,monkeypatch,change):
    store,war,raw,hosts,bot,links,args=setup
    if change=='normal':raw.is_cwl=False
    if change=='no_tag':raw.war_tag=''
    if change=='own':store.own={'#P2Y'}
    if change=='maintenance':monkeypatch.setattr(worker.coc_maintenance,'in_maintenance',lambda:True)
    asyncio.run(worker.scan_clan(*args))
    bot.rest.create_message.assert_not_awaited()
    if change=='own':assert store.status['#P2Y']['detail']=='Uses its own war reminders.'


@pytest.mark.parametrize('change',['disable','version','removed','season','own'])
def test_changes_during_scan_cancel_send(setup,change):
    store,war,raw,hosts,bot,links,args=setup
    async def lookup(tags):
        if change=='disable':store.config['enabled']=False
        if change=='version':store.config['version']+=1
        if change=='removed':hosts['clans']=[]
        if change=='season':hosts['season_id']=3
        if change=='own':store.own={'#P2Y'}
        return {}
    links.linked_owners.side_effect=lookup
    asyncio.run(worker.scan_clan(*args))
    bot.rest.create_message.assert_not_awaited()
    assert not store.receipts


def test_uncertain_partial_delivery_never_retried(setup,monkeypatch):
    store,war,raw,hosts,bot,links,args=setup
    payload=dict(content='sample',allowed_mentions={'users':[]})
    monkeypatch.setattr(reminders,'messages',lambda *a,**kw:[payload,payload])
    bot.rest.create_message.side_effect=[NS(id=1),TimeoutError()]
    async def run():
        await worker.scan_clan(*args)
        await worker.scan_clan(*args)
    asyncio.run(run())
    assert bot.rest.create_message.await_count==2
    receipt=next(iter(store.receipts.values()))
    assert receipt['status']=='uncertain' and len(receipt['urls'])==1


def test_shared_transport_serializes_channels(setup,monkeypatch):
    store,war,raw,hosts,bot,links,args=setup
    payload=dict(content='sample',allowed_mentions={'users':[]})
    monkeypatch.setattr(reminders,'messages',lambda *a,**kw:[payload,payload])
    sequence=[]
    async def send(*a,**kw):
        sequence.append(asyncio.current_task().get_name())
        await asyncio.sleep(0)
        return NS(id=len(sequence))
    bot.rest.create_message.side_effect=send
    ordinary_store=NS(get_settings=AsyncMock(return_value={**store.config,'enabled':True}),
                      clan_exists=AsyncMock(return_value=True),clan_active=AsyncMock(return_value=True),claim_delivery=AsyncMock(return_value=True),
                      finish_delivery=AsyncMock())
    config={**store.config,'_id':'#P2Y','audience':'remaining'}
    async def run():
        one=asyncio.create_task(worker.scan_clan(*args),name='lazy')
        two=asyncio.create_task(ordinary.send_occurrence(ordinary_store,bot,config,war,'60',{}),name='ordinary')
        await asyncio.gather(one,two)
    asyncio.run(run())
    assert sequence in [['lazy','lazy','ordinary','ordinary'],['ordinary','ordinary','lazy','lazy']]


def test_receipt_name_comes_from_validated_host_snapshot(setup):
    store,war,raw,hosts,bot,links,args=setup
    args[-1]['name'] = 'Snapshot Lazy 84'
    hosts['clans'][0]['name'] = 'Snapshot Lazy 84'
    war['name'] = 'Provider display name'
    asyncio.run(worker.scan_clan(*args))
    assert next(iter(store.receipts.values()))['clan_name'] == 'Snapshot Lazy 84'


def test_ordinary_transport_preserves_receipt_fields(setup):
    store,war,raw,hosts,bot,links,args=setup
    ordinary_store=NS(get_settings=AsyncMock(return_value=store.config),
                      clan_exists=AsyncMock(return_value=True),clan_active=AsyncMock(return_value=True),claim_delivery=AsyncMock(return_value=True),
                      finish_delivery=AsyncMock())
    config={**store.config,'_id':'#P2Y','audience':'remaining'}
    asyncio.run(ordinary.send_occurrence(ordinary_store,bot,config,war,'60',{}))
    assert 'clan_name' not in ordinary_store.claim_delivery.await_args.kwargs
