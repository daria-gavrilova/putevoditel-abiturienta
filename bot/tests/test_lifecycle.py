"""Проверка запуска и завершения бота через его обычную точку входа."""

import asyncio

import pytest

import bot as botmod


@pytest.mark.parametrize("polling_fails", [False, True])
def test_workers_stop_before_session_closes(monkeypatch, polling_fails):
    async def run():
        worker_names = ("sync_loop", "lists_loop", "report_loop", "remind_loop")
        started = set()
        stopped = set()
        closed = False

        class FakeBot:
            def __init__(self, token):
                assert token == "test-token"

            async def __aenter__(self):
                return self

            async def __aexit__(self, *error):
                nonlocal closed
                closed = True
                assert stopped == started == set(worker_names)

        async def worker(bot):
            name = asyncio.current_task().get_name()
            started.add(name)
            try:
                await asyncio.Event().wait()
            finally:
                assert not closed
                stopped.add(name)

        async def setup(bot):
            assert not started

        async def poll(bot, *, close_bot_session):
            assert not close_bot_session
            await asyncio.sleep(0)
            assert started == set(worker_names)
            if polling_fails:
                raise RuntimeError("polling failed")

        monkeypatch.setenv("BOT_TOKEN", "test-token")
        monkeypatch.setattr(botmod, "Bot", FakeBot)
        monkeypatch.setattr(botmod, "setup_profile", setup)
        monkeypatch.setattr(botmod.dp, "start_polling", poll)
        for name in worker_names:
            async def run_worker(bot, worker_name=name):
                asyncio.current_task().set_name(worker_name)
                await worker(bot)
            monkeypatch.setattr(botmod, name, run_worker)

        if polling_fails:
            with pytest.raises(RuntimeError, match="polling failed"):
                await botmod.main()
        else:
            await botmod.main()
        assert closed

    asyncio.run(run())
