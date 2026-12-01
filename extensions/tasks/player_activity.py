"""Bot lifecycle for the bounded official-API member activity service."""
import asyncio

import coc
import hikari
import lightbulb

from utils.background import cancel_and_wait
from utils.mongo import MongoClient
from extensions.tasks.th_upgrade_alerts import UpgradeAlertWorker
from utils.player_activity_polling import run

loader = lightbulb.Loader()
_task = None
_alert_task = None


@loader.listener(hikari.StartedEvent)
@lightbulb.di.with_di
async def started(event, mongo: MongoClient = lightbulb.di.INJECTED,
                  coc_client: coc.Client = lightbulb.di.INJECTED,
                  bot: hikari.GatewayBot = lightbulb.di.INJECTED):
    global _task, _alert_task
    if _task is None or _task.done():
        if _alert_task is not None:
            await cancel_and_wait([_alert_task])
        worker = UpgradeAlertWorker(mongo, coc_client, bot.rest)
        _alert_task = asyncio.create_task(worker.run(), name='th-upgrade-alerts')
        _task = asyncio.create_task(run(mongo, coc_client, on_upgrade=worker.enqueue), name='player-activity')


@loader.listener(hikari.StoppingEvent)
async def stopped(event):
    global _task, _alert_task
    tasks = [task for task in (_task, _alert_task) if task is not None]
    _task = _alert_task = None
    await cancel_and_wait(tasks)
