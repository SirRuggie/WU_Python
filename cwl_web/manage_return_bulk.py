"""Reviewed multi-clan actions using independent native worker jobs."""
from utils.clan_directory import active_clan_query, is_active_clan
import time
import asyncio
import re
from datetime import datetime, timezone
import uuid
from urllib.parse import quote
from aiohttp import web
from . import server_management as shared
from .manage_content import fingerprint
from utils import lazy_cwl_store as store, return_bulk, return_reminder_settings as destinations
from utils.manage_web_worker import WORKER_ID
from utils.user_copy import NOT_READY

API=shared.API
LABELS={'schedule':'Schedule return reminders','save':'Save current clan members','replace':'Replace saved lists','send':'Send return reminders','start':'Start return reminders now','pause':'Pause reminders','resume':'Resume reminders','clear':'Close saved lists','away':'Check who is away'}


async def available(db):
    result={}
    for section in ('MAIN','FWA'):
        for row in await store.list_active(db,section=section):
            if not is_active_clan(await db.clans.find_one({'tag': row['clan_tag']}) or {}):
                continue
            result[section+':'+row['clan_tag']]=dict(section=section,tag=row['clan_tag'],name=row.get('clan_name') or row['clan_tag'],revision=fingerprint(row),active=True,every_minutes=(row.get('reminders') or {}).get('every_minutes') or 60,saved_player_count=len(row.get('players') or []),reminders_enabled=bool((row.get('reminders') or {}).get('enabled')),reminders_started=any(isinstance((row.get('reminders') or {}).get(field),datetime) for field in ('started_at','schedule_start_at')))
    directory=await db.clans.find(active_clan_query({'archived': {'$ne': True}, 'removed': {'$ne': True}})).to_list(length=201)
    if len(directory)>200:raise web.HTTPServiceUnavailable(text='Clan directory is too large. Narrow it in Discord first.')
    from .providers import tag
    for clan in directory:
        section='FWA' if clan.get('type')=='FWA' else 'MAIN'; value=tag(clan['tag']); key=section+':'+value
        result.setdefault(key,dict(section=section,tag=value,name=clan.get('name') or value,revision=fingerprint(None),active=False))
    return result


def eligible(items,operation):
    return {key:item for key,item in items.items() if (not item['active'] if operation=='save' else operation=='start' or item['active']) and (operation not in ('start','pause','resume','schedule') or item['section']=='FWA')}


async def page(request):
    await shared.require_manage(request,'cwl_rosters')
    operation=request.match_info.get('operation')
    if operation not in LABELS:raise web.HTTPNotFound()
    async with shared.mongo(request) as db:
        items=eligible(await available(db),operation)
        channels=await destinations.load(db)
        review_available = await recipient_review_available(db)
        previous_paused = set()
        if operation == 'resume':
            pauses = await db.bot_config.find({'kind':return_bulk.BATCH_KIND,'operation':'pause'}).sort('created_at',-1).limit(1).to_list(length=1)
            if pauses:
                previous_paused = {item['section']+':'+item['tag'] for item in pauses[0]['items']
                                   if item.get('paused_before_group_pause') is True and item.get('reminders_started') is True}
    revision=fingerprint({'items':items,'channels':channels})
    fields=[dict(key='clans',label="Select clans",type='multiselect',value=[],required=True,options=[dict(value=key,label=f"{item['name']} · {item['section']}",paused_before_group_pause=key in previous_paused) for key,item in sorted(items.items(),key=lambda pair:pair[1]['name'].casefold())])]
    if operation in ('start','resume'):
        fields.append(dict(key='every_minutes',label='Reminder interval',type='select',value='keep' if operation=='resume' else '60',options=([dict(value='keep',label="Keep each clan’s frequency")] if operation=='resume' else [])+[dict(value='30',label='Every 30 minutes'),dict(value='60',label='Every hour'),dict(value='120',label='Every 2 hours')]))
    effective=destinations.channels(channels)
    return web.json_response(dict(id='return-bulk-'+operation,label=LABELS[operation],description='Each clan has its own result. Completed clans are never included in failed-only retries.'+ (f" Main channel: {effective['MAIN']}. FWA channel: {effective['FWA']}." if operation=='send' else ''),group='War',revision=revision,fields=fields,action_only=True,return_recipient_review_available=review_available,return_expiry_window_available=review_available,
        warning='Select Main or FWA clans below. Main scheduled reminders are not available.' if operation not in ('start','pause','resume','schedule') else 'FWA clans only. The saved end and list expiry bound resumed reminders.',
        actions=[dict(id='run',label=LABELS[operation],confirm=LABELS[operation]+' for the selected clans?'+(' This can send Discord messages immediately.' if operation in ('send','start') else ''),endpoint='/manage/return-bulk/'+operation+'/run')]))


def checked_send_preview(previews, item, destination):
    key = item['section'] + ':' + item['tag']
    review = previews.get(key) if isinstance(previews, dict) else None
    if (not isinstance(review, dict)
            or not isinstance(review.get('recipient_revision'), str)
            or not re.fullmatch(r'[0-9a-f]{64}', review['recipient_revision'])
            or not isinstance(review.get('away_count'), int)
            or isinstance(review['away_count'], bool)
            or not 0 <= review['away_count'] <= item.get('saved_player_count',review.get('saved_player_count',-1))
            or review.get('review_token') != return_bulk.send_review_token(
                item, destination, review['recipient_revision'], review['away_count'])):
        raise web.HTTPConflict(text='Review the away players and return channel before sending.')
    return review


async def preview_clan(request, db, item, current):
    from .providers import tag
    if not is_active_clan(await db.clans.find_one({'tag':item['tag']}) or {}):
        raise web.HTTPConflict(text='This clan is not active. Refresh and review again.')
    expiry = current.get('expires_at')
    if not isinstance(expiry, datetime):
        raise web.HTTPConflict(text='This saved list has no expiry. Refresh and review again.')
    expiry = expiry.replace(tzinfo=timezone.utc) if expiry.tzinfo is None else expiry.astimezone(timezone.utc)
    if expiry <= datetime.now(timezone.utc):
        raise web.HTTPConflict(text='This saved list has expired.')
    providers = request.app['providers']
    try:
        roster = await providers.clan_roster(item['tag'])
        members = roster['members']
        if not isinstance(members, list):
            raise ValueError()
        present = {tag(member['tag']) for member in members}
        players = current.get('players') or []
        if isinstance(players, dict):
            players = list(players.values())
        away = [{**player, 'tag':tag(player['tag'])} for player in players
                if tag(player['tag']) not in present]
    except Exception as exc:
        raise web.HTTPServiceUnavailable(text='Clash is unavailable. No reminder was queued. Try again.') from exc
    owners = {}
    if away:
        try:
            links = await providers.home_roster_links([player['tag'] for player in away])
            if not isinstance(links, list):
                raise ValueError()
            wanted = {player['tag'] for player in away}
            for player_tag, uid, verified in links:
                player_tag = tag(player_tag)
                if player_tag in wanted:
                    user_id = str(uid)
                    if not user_id.isdigit() or int(user_id) <= 0:
                        raise ValueError()
                    owners.setdefault(player_tag, set()).add(user_id)
        except Exception as exc:
            raise web.HTTPServiceUnavailable(text='Account links are unavailable. No reminder was queued. Try again.') from exc
    recipients = [{**player,'discord_id':next(iter(owners[player['tag']]))
                   if len(owners.get(player['tag'], ())) == 1 else None} for player in away]
    destination = await destinations.destination(db, item['section'])
    recipient_hash = return_bulk.recipient_revision(recipients)
    return dict(key=item['section']+':'+item['tag'],clan_name=item['name'],
                destination=str(destination),away_count=len(away),saved_player_count=len(players),recipient_revision=recipient_hash,
                review_token=return_bulk.send_review_token(item,destination,recipient_hash,len(away)))


async def send_preview(request):
    await shared.require_manage(request, 'cwl_rosters', write=True)
    body = await request.json()
    if not isinstance(body, dict) or not isinstance(body.get('values'), dict):
        raise web.HTTPBadRequest()
    values = body['values']
    selected = values.get('clans')
    if (set(values) != {'clans'} or not isinstance(selected, list) or not 1 <= len(selected) <= 50
            or any(not isinstance(key, str) for key in selected) or len(set(selected)) != len(selected)):
        raise web.HTTPBadRequest(text='Select between 1 and 50 different clans.')
    async with shared.mongo(request) as db:
        items = eligible(await available(db), 'send')
        channels = await destinations.load(db)
        if body.get('revision') != fingerprint({'items':items,'channels':channels}):
            raise web.HTTPConflict(text='The saved lists or channels changed. Refresh and review again.')
        if any(key not in items for key in selected):
            raise web.HTTPBadRequest(text='A selected clan is not available for this action.')
        await require_recipient_review_worker(db)
        semaphore = asyncio.Semaphore(4)
        async def review_one(key):
            async with semaphore:
                item = items[key]
                current = await store.get_active(db,item['tag'],section=item['section'])
                if current is None or fingerprint(current) != item['revision']:
                    raise web.HTTPConflict(text='A clan list changed. Refresh and review again.')
                return await preview_clan(request,db,item,current)
        results = await asyncio.gather(*(review_one(key) for key in selected), return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result
        # A destination update while providers were read invalidates the review.
        if await destinations.load(db) != channels:
            raise web.HTTPConflict(text='A return channel changed. Refresh and review again.')
    return web.json_response(dict(revision=body['revision'],clans=results))


def request_id(body):
    try:return str(uuid.UUID(body.get('request_id')))
    except (ValueError,TypeError,AttributeError):raise web.HTTPBadRequest(text='Reload the page before trying this action.') from None


async def recipient_review_available(db):
    row = await db.bot_config.find_one({'_id':WORKER_ID}) or {}
    checked = row.get('checked_at')
    return bool(isinstance(checked, (int,float)) and not isinstance(checked,bool)
                and 0 <= time.time() - checked <= 60
                and row.get('return_recipient_review_at') == checked)


async def require_recipient_review_worker(db):
    if not await recipient_review_available(db):
        raise web.HTTPServiceUnavailable(text='WU Wizard is updating. Refresh before reviewing exact recipients.')


async def require_expiry_window_worker(db):
    if not await recipient_review_available(db):
        raise web.HTTPServiceUnavailable(text='Return window starts and edits become available after the WU Wizard update. Existing reminders keep their saved end.')


async def ready(db):
    row=await db.bot_config.find_one({'_id':WORKER_ID}) or {}
    if time.time()-row.get('checked_at',0)>60:raise web.HTTPServiceUnavailable(text=NOT_READY)


def response(key):
    return web.json_response(dict(status='pending',status_url='/manage/return-batches/'+key+'/status',message='Queued. Each clan will show its own result.'))


async def run(request):
    actor=await shared.require_manage(request,'cwl_rosters',write=True)
    operation=request.match_info['operation']
    if operation not in LABELS:raise web.HTTPNotFound()
    body=await request.json()
    if not isinstance(body,dict) or not isinstance(body.get('values'),dict):raise web.HTTPBadRequest()
    rid=request_id(body); values=body['values']; selected=values.get('clans')
    if set(values)-{'clans','every_minutes','schedule_start','schedule_end','send_preview'} or not isinstance(selected,list) or not 1<=len(selected)<=50 or any(not isinstance(x,str) for x in selected) or len(set(selected))!=len(selected):raise web.HTTPBadRequest(text='Select between 1 and 50 different clans.')
    try:minutes=None if operation=='resume' and values.get('every_minutes','keep')=='keep' else int(values.get('every_minutes',60))
    except (TypeError,ValueError):raise web.HTTPBadRequest(text="Select a reminder interval.") from None
    if minutes is not None and minutes not in (30,60,120):raise web.HTTPBadRequest(text="Select 30 minutes, 1 hour, or 2 hours.")
    async with shared.mongo(request) as db:
        # Return an existing receipt before comparing new live state: network retries
        # after completed mutations must not fail merely because those mutations worked.
        key='manage-return-batch:'+return_bulk.digest([actor['user_id'],rid])
        existing=await db.bot_config.find_one({'_id':key,'kind':return_bulk.BATCH_KIND})
        schedule_values = {field:values[field] for field in ('schedule_start','schedule_end') if field in values}
        if operation != 'send' and 'send_preview' in values:
            raise web.HTTPBadRequest(text='Recipient review applies only to Send now.')
        if operation != 'schedule' and schedule_values:
            raise web.HTTPBadRequest(text='Dates apply only to Schedule.')
        selection_key=return_bulk.digest([operation,sorted(selected),minutes,body.get('revision')] + ([schedule_values] if schedule_values else []) + ([values['send_preview']] if 'send_preview' in values else []))
        if existing:
            if existing.get('selection_key')!=selection_key:raise web.HTTPConflict(text='This request was already used for a different selection.')
            if existing.get("state")=="building":
                await return_bulk.queue(db,user_id=existing["user_id"],guild_id=existing["guild_id"],request_id=rid,operation=existing["operation"],items=existing["items"],minutes=existing["minutes"],retry_of=existing.get("retry_of"),selection_key=existing.get("selection_key"))
            return response(key)
        items=eligible(await available(db),operation);channels=await destinations.load(db)
        if body.get('revision')!=fingerprint({'items':items,'channels':channels}):raise web.HTTPConflict(text='The saved lists or channels changed. Refresh and review again.')
        if any(key not in items for key in selected):raise web.HTTPBadRequest(text='A selected clan is not available for this action.')
        await ready(db)
        if operation in ('start','schedule'):
            await require_expiry_window_worker(db)
        snapshots=[]
        for key in selected:
            item=dict(items[key])
            if operation=='resume' and minutes is None:
                item['every_minutes']=item.get('every_minutes') or 60
            else:
                item.pop('every_minutes',None)
            if operation == 'schedule':
                from utils.return_schedule import validate_window
                current = await store.get_active(db,item['tag'],section=item['section'])
                if current is None or fingerprint(current) != item['revision']:
                    raise web.HTTPConflict(text='A clan list changed. Refresh and review again.')
                try:
                    start, end = validate_window(values.get('schedule_start'), values.get('schedule_end'), current)
                except ValueError as exc:
                    raise web.HTTPBadRequest(text=f"{item['name']}: {exc}") from exc
                item.update(schedule_start=start.isoformat(),schedule_end=end.isoformat())
            if operation == 'pause':
                item['paused_before_group_pause'] = item.get('reminders_enabled') is False and item.get('reminders_started') is True
            if operation=='send':
                destination = destinations.channels(channels)[item['section']]
                item['destination'] = destination
                if 'send_preview' in values:
                    await require_recipient_review_worker(db)
                    review = checked_send_preview(values['send_preview'], item, destination)
                    item['expected_recipient_revision'] = review['recipient_revision']
                    current = await store.get_active(db,item['tag'],section=item['section'])
                    if fingerprint(current) != item['revision']:
                        raise web.HTTPConflict(text='A clan list changed. Refresh and review again.')
                    item['retry_list_revision'] = return_bulk.retry_list_revision(current)
                    item['nobody_away'] = review['away_count'] == 0
            snapshots.append(item)
        if operation == 'send' and snapshots and all(item.get('nobody_away') for item in snapshots):
            raise web.HTTPBadRequest(text='Nobody away. Nothing sent.')
        key=await return_bulk.queue(db,user_id=actor['user_id'],guild_id=shared.GUILD_ID,request_id=rid,operation=operation,items=snapshots,minutes=minutes,selection_key=selection_key)
    return response(key)


async def parent(request,db,actor):
    value=await db.bot_config.find_one({'_id':request.match_info['batch_id'],'kind':return_bulk.BATCH_KIND,'user_id':actor['user_id']})
    if not value:raise web.HTTPNotFound(text='This action is not available.')
    return value


async def history(request):
    actor=await shared.require_manage(request,'cwl_rosters')
    async with shared.mongo(request) as db:
        rows=await db.bot_config.find({'kind':return_bulk.BATCH_KIND,'user_id':actor['user_id']}).sort('created_at',-1).limit(20).to_list(length=20)
    from datetime import datetime,timezone
    return web.json_response(dict(id='return-history',label='Your latest 20 group actions',description='Open an action to see results or retry failed clans.',group='War',revision='history',fields=[],documents=[dict(id=row['_id'],label=LABELS[row['operation']]+' · '+datetime.fromtimestamp(row['created_at'],timezone.utc).strftime('%d %b %H:%M UTC'),endpoint='/manage/return-batches/'+row['_id']) for row in rows]))


async def status(request):
    actor=await shared.require_manage(request,'cwl_rosters')
    async with shared.mongo(request) as db:
        value=await parent(request,db,actor); rows=await return_bulk.children(db,value)
    result=return_bulk.summary(value,rows)
    if request.path.endswith('/status'):return web.json_response(result)
    actions=[]
    if result['status']=='done' and return_bulk.retryable(rows):
        actions=[dict(id='retry',label='Retry failed clans only',confirm='Retry only failed clans? Completed and uncertain actions are excluded.',endpoint='/manage/return-batches/'+value['_id']+'/retry')]
    return web.json_response(dict(id=value['_id'],label=LABELS[value['operation']],description=result['message'],group='War',revision=fingerprint(rows),readonly=True,return_retry_operation=value['operation'],fields=[dict(key='results',label='Clan results',type='textarea',value=result['result']['details'])],warning='Any clan marked “Check Discord” is excluded from retry. Refresh to update results.',actions=actions))


async def retry_preview(request):
    actor=await shared.require_manage(request,'cwl_rosters',write=True)
    body=await request.json()
    if not isinstance(body,dict):raise web.HTTPBadRequest()
    async with shared.mongo(request) as db:
        value=await parent(request,db,actor)
        rows=await return_bulk.children(db,value)
        if value['operation']!='send' or body.get('revision')!=fingerprint(rows) or return_bulk.summary(value,rows)['status']!='done':
            raise web.HTTPConflict(text='Results changed. Refresh before retrying.')
        failed=return_bulk.retryable(rows)
        if not failed:raise web.HTTPBadRequest(text='There are no failed clans to retry.')
        await require_recipient_review_worker(db)
        semaphore=asyncio.Semaphore(4)
        async def review_child(child):
            async with semaphore:
                pool=child['values']['section'];clan_tag=child['values']['clan_tag']
                current=await store.get_active(db,clan_tag,section=pool)
                reviewed=child['values'].get('retry_list_revision')
                if current is None or (reviewed != return_bulk.retry_list_revision(current) if reviewed else child['revision']!=fingerprint(current)):
                    raise web.HTTPConflict(text='A failed clan list changed. Start a new review for that clan.')
                destination=await destinations.destination(db,pool)
                if destination!=child['values'].get('destination'):
                    raise web.HTTPConflict(text='A return channel changed. Start a new review.')
                item=dict(section=pool,tag=clan_tag,name=child['clan_name'],revision=fingerprint(current),
                          saved_player_count=len(current.get('players') or []))
                return await preview_clan(request,db,item,current)
        results=await asyncio.gather(*(review_child(child) for child in failed),return_exceptions=True)
        for result in results:
            if isinstance(result,BaseException):raise result
    return web.json_response(dict(revision=fingerprint(rows),clans=results,operation='send'))


async def retry(request):
    actor=await shared.require_manage(request,'cwl_rosters',write=True)
    body=await request.json()
    if not isinstance(body,dict):raise web.HTTPBadRequest()
    rid=request_id(body)
    async with shared.mongo(request) as db:
        value=await parent(request,db,actor);rows=await return_bulk.children(db,value)
        send_previews=(body.get('values') or {}).get('send_preview') if isinstance(body.get('values'),dict) else None
        selection_key=return_bulk.digest(['retry',value['_id'],body.get('revision')])
        # One retry batch per reviewed result, even across tabs or different UUIDs.
        rid=str(uuid.uuid5(uuid.NAMESPACE_URL,selection_key))
        key='manage-return-batch:'+return_bulk.digest([str(actor['user_id']),rid])
        existing=await db.bot_config.find_one({'_id':key,'kind':return_bulk.BATCH_KIND})
        if existing:
            if existing.get('selection_key')!=selection_key:raise web.HTTPConflict(text='This request was already used for another action.')
            if existing.get("state")=="building":
                await return_bulk.queue(db,user_id=existing["user_id"],guild_id=existing["guild_id"],request_id=rid,operation=existing["operation"],items=existing["items"],minutes=existing["minutes"],retry_of=existing.get("retry_of"),selection_key=existing.get("selection_key"))
            return response(key)
        if body.get('revision')!=fingerprint(rows) or return_bulk.summary(value,rows)['status']!='done':raise web.HTTPConflict(text='Results changed. Refresh before retrying.')
        failed=return_bulk.retryable(rows)
        if not failed:raise web.HTTPBadRequest(text='There are no failed clans to retry.')
        snapshots=[]
        for child in failed:
            pool=child['values']['section'];tag=child['values']['clan_tag'];current=await store.get_active(db,tag,section=pool)
            reviewed = child['values'].get('retry_list_revision')
            unchanged = reviewed == return_bulk.retry_list_revision(current) if reviewed and value['operation']=='send' else child['revision'] == fingerprint(current)
            if not unchanged:raise web.HTTPConflict(text='A failed clan list changed. Start a new review for that clan.')
            item=dict(section=pool,tag=tag,name=child['clan_name'],revision=fingerprint(current),saved_player_count=len((current or {}).get('players') or []))
            if value['operation']=='send':
                item['destination']=await destinations.destination(db,pool)
                if item['destination']!=child['values'].get('destination'):raise web.HTTPConflict(text='A return channel changed. Start a new review.')
            if value['operation'] == 'send':
                if send_previews is None:
                    raise web.HTTPConflict(text='Away players changed. Review again.')
                await require_recipient_review_worker(db)
                review=checked_send_preview(send_previews,item,item['destination'])
                item.update(expected_recipient_revision=review['recipient_revision'],
                            retry_list_revision=return_bulk.retry_list_revision(current),
                            nobody_away=review['away_count']==0)
            if value['operation']=='resume' and value['minutes'] is None:
                item['every_minutes']=child['values'].get('every_minutes') or ((current or {}).get('reminders') or {}).get('every_minutes') or 60
            for field in ('schedule_start','schedule_end'):
                if field in child['values']: item[field] = child['values'][field]
            snapshots.append(item)
        if value['operation']=='send' and all(item.get('nobody_away') for item in snapshots):
            raise web.HTTPBadRequest(text='Nobody away. Nothing sent.')
        await ready(db)
        if value['operation'] in ('start','schedule'):
            await require_expiry_window_worker(db)
        try:
            key=await return_bulk.queue(db,user_id=actor['user_id'],guild_id=shared.GUILD_ID,request_id=rid,operation=value['operation'],items=snapshots,minutes=value['minutes'],retry_of=value['_id'],selection_key=selection_key)
        except ValueError:
            # A concurrent review may have inserted a different fresh recipient
            # snapshot for this same failed result. The first manifest owns it.
            existing=await db.bot_config.find_one({'_id':key,'kind':return_bulk.BATCH_KIND})
            if not existing or existing.get('selection_key')!=selection_key:
                raise
            if existing.get('state')=='building':
                await return_bulk.queue(db,user_id=existing['user_id'],guild_id=existing['guild_id'],
                    request_id=rid,operation=existing['operation'],items=existing['items'],
                    minutes=existing['minutes'],retry_of=existing.get('retry_of'),selection_key=selection_key)
    return response(key)


routes=[web.post(API+'/return-batches/{batch_id}/retry/preview',retry_preview),web.post(API+'/return-bulk/send/preview',send_preview),web.get(API+'/return-bulk/{operation}',page),web.post(API+'/return-bulk/{operation}/run',run),web.get(API+'/return-batches',history),web.get(API+'/return-batches/{batch_id}',status),web.get(API+'/return-batches/{batch_id}/status',status),web.post(API+'/return-batches/{batch_id}/retry',retry)]
