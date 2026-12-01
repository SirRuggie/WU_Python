import asyncio
from types import SimpleNamespace

from extensions.tasks import player_activity


def test_duplicate_start_and_stop_cancel_both_workers(monkeypatch):
    async def scenario():
        poll_started = asyncio.Event()
        sender_started = asyncio.Event()
        stopped = set()
        calls = []

        class Worker:
            def __init__(self, mongo, client, rest):
                assert (mongo, client, rest) == ('mongo', 'official', 'rest')

            def enqueue(self, event):
                pass

            async def run(self):
                sender_started.set()
                try:
                    await asyncio.Future()
                finally:
                    stopped.add('sender')

        async def run(mongo, client, *, on_upgrade):
            calls.append((mongo, client))
            assert on_upgrade.__self__.__class__ is Worker
            poll_started.set()
            try:
                await asyncio.Future()
            finally:
                stopped.add('poll')

        monkeypatch.setattr(player_activity, 'run', run)
        monkeypatch.setattr(player_activity, 'UpgradeAlertWorker', Worker)
        monkeypatch.setattr(player_activity, '_task', None)
        monkeypatch.setattr(player_activity, '_alert_task', None)
        bot = SimpleNamespace(rest='rest')
        await player_activity.started(None, mongo='mongo', coc_client='official', bot=bot)
        await poll_started.wait()
        await sender_started.wait()
        await player_activity.started(None, mongo='mongo', coc_client='official', bot=bot)
        assert calls == [('mongo', 'official')]
        await player_activity.stopped(None)
        assert stopped == {'poll', 'sender'}
        assert player_activity._task is None
        assert player_activity._alert_task is None

    asyncio.run(scenario())
