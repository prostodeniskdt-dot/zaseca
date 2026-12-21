"""Проверка реальных маршрутов aiogram без сети и рабочих файлов «Засек»."""

import asyncio
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiogram.types import Update

_directory = tempfile.TemporaryDirectory()
_DATA = Path(_directory.name)
with patch.dict(os.environ, {
    "BOT_TOKEN": "1000:test",
    "ADMIN_GROUP_CHAT_ID": "-900",
    "ADMIN_USER_IDS": "10",
    "DATA_DIR": str(_DATA),
    "BOT_UPDATE_MODE": "polling",
    "TELEGRAM_PROXY": "",
    "THREAD_OPENING": "101",
    "THREAD_CLOSING": "102",
    "THREAD_LINE": "103",
    "THREAD_GOLIST": "",
    "THREAD_INVOICES": "",
    "THREAD_MOVE": "",
    "THREAD_WRITE_OFF": "",
    "TTK_PATH": str(_DATA / "ttk.json"),
    "PYTHON_DOTENV_DISABLED": "1",
}):
    from bot import content, main, shift_reminders, storage


def tearDownModule():
    _directory.cleanup()


class BotTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        for path in _DATA.glob("*.json"):
            path.unlink()
        storage._sessions_cache = None
        storage.invalidate_allowed_users_cache()
        self.api = AsyncMock(return_value=True)
        self.enterContext(patch.object(main.bot.session, "make_request", self.api))
        self.sequence = 0

    async def asyncTearDown(self):
        await storage.flush_sessions()

    async def send(self, text=None, *, photo=None, callback=None, uid=10, **extra):
        self.sequence += 1
        user = {"id": uid, "is_bot": False, "first_name": "Бармен"}
        message = {
            "message_id": self.sequence, "date": 1700000000,
            "chat": {"id": uid, "type": "private"}, "from": user, **extra,
        }
        if photo:
            message["photo"] = [{
                "file_id": photo, "file_unique_id": photo, "width": 10, "height": 10,
            }]
        if text:
            message["text"] = text
        payload = {"message": message}
        if callback:
            payload = {"callback_query": {
                "id": str(self.sequence), "chat_instance": "chat",
                "from": user, "data": callback, "message": message,
            }}
        update = Update.model_validate({"update_id": self.sequence, **payload})
        await main.dp.feed_update(main.bot, update)

    @property
    def replies(self):
        return [call.args[1] for call in self.api.await_args_list
                if getattr(call.args[1], "chat_id", None) in (10, 11)]

    @property
    def reports(self):
        return [call.args[1] for call in self.api.await_args_list
                if getattr(call.args[1], "chat_id", None) == -900]

    async def test_access_and_menu(self):
        await self.send("/start", uid=11)
        self.assertEqual(self.replies[-1].text, content.MSG_NOT_EMPLOYEE)
        await self.send("/staff_add 11")
        await self.send("/start", uid=11)
        welcome = self.replies[-1]
        self.assertIn("Засеки", welcome.text)
        self.assertEqual([b.text for row in welcome.reply_markup.keyboard for b in row], [
            content.BTN_OPENING, content.BTN_CLOSING, content.BTN_LINE, content.BTN_TTK,
            content.BTN_INVOICES, content.BTN_MOVE, content.BTN_WRITE_OFF, content.BTN_BACK,
        ])
        await self.send("/staff_remove 11")
        await self.send(content.BTN_OPENING, uid=11)
        self.assertEqual(self.replies[-1].text, content.MSG_NOT_EMPLOYEE)

    async def test_opening_and_resume(self):
        await self.send(content.BTN_OPENING)
        await self.send("Да")
        for i in range(12):
            await self.send(photo=f"o{i}")
        self.assertFalse(self.reports)
        await storage.flush_sessions()
        storage._sessions_cache = None
        await self.send("/start")
        self.assertIn("2/3", self.replies[-1].text)
        await self.send(photo="o12")
        self.assertEqual([p.photo for p in self.reports[1:]], [f"o{i}" for i in range(13)])
        self.assertEqual({m.message_thread_id for m in self.reports}, {101})
        state = await shift_reminders.load_shift_state()
        self.assertTrue(state["opening_done"])
        self.assertEqual(state["line_responsible_user_id"], 10)

    async def test_closing(self):
        await self.send(content.BTN_CLOSING)
        for i in range(10):
            await self.send(photo=f"c{i}")
        for answer in ["Лимонады", "Хорошо", "Пополнить чай"]:
            await self.send(answer)
        self.assertFalse(self.reports)
        await self.send("Яблоки & груши")
        self.assertEqual(len(self.reports), 16)
        self.assertIn("Яблоки &amp; груши", self.reports[-1].text)
        self.assertEqual({m.message_thread_id for m in self.reports}, {102})

    async def test_line(self):
        await self.send(content.BTN_LINE)
        for i in range(3):
            await self.send(photo=f"l{i}")
        self.assertFalse(self.reports)
        await self.send(callback="line_rate:5")
        self.assertEqual(len(self.reports), 5)
        self.assertIn("Оценка: 5", self.reports[-1].text)
        self.assertEqual({m.message_thread_id for m in self.reports}, {103})
        self.assertTrue((await shift_reminders.load_shift_state())["line_done"])

    async def test_other_reports_without_topics(self):
        for text in [content.BTN_INVOICES, "Чай", "Поставщик", "Сегодня"]:
            await self.send(text)
        await self.send(photo="name")
        await self.send(photo="stamp")
        for text in [content.BTN_MOVE, "Чай", "Для работы", "Сегодня", "Склад — бар",
                     content.BTN_WRITE_OFF, "Чай", "Брак", "Сегодня"]:
            await self.send(text)
        await self.send(photo="receipt")
        self.assertEqual(len(self.reports), 6)
        self.assertIn("Поставщик", self.reports[0].text)
        self.assertIn("Склад — бар", self.reports[3].text)
        self.assertEqual(self.reports[5].photo, "receipt")
        self.assertTrue(all(m.message_thread_id is None for m in self.reports))

    async def test_back_switch_cancel(self):
        await self.send(content.BTN_OPENING)
        await self.send(photo="first")
        await self.send(content.BTN_BACK)
        self.assertIn("1/11", self.replies[-1].text)
        await self.send(content.BTN_CLOSING)
        self.assertIn("Переключиться", self.replies[-1].text)
        await self.send(callback="switch_yes:closing")
        self.assertIn("1/10", self.replies[-1].text)
        await self.send("/cancel")
        self.assertEqual((await storage.load_sessions())["10"]["flow"], "idle")

    async def test_reminders(self):
        now = datetime.now(shift_reminders.TZ)
        await shift_reminders.record_opening_completed(10, "staff")
        with patch.object(shift_reminders, "datetime") as clock:
            for hour, minute in [(12, 30), (14, 0), (15, 55), (15, 55), (16, 0)]:
                clock.now.return_value = now.replace(hour=hour, minute=minute)
                await shift_reminders.run_reminder_tick(main.bot)
        self.assertEqual(len(self.reports), 3)
        self.assertTrue(all(m.message_thread_id == 103 for m in self.reports))
        self.assertIn("@staff", self.reports[-1].text)

    async def test_empty_ttk_and_new_import(self):
        await self.send(content.BTN_TTK)
        self.assertIn("пока не загружены", self.replies[-1].text)
        self.assertEqual(json.loads((_DATA / "ttk.json").read_text())["items"], [])

        async def download(document, destination):
            destination.write_text(json.dumps({
                "categories": [{"id": "test", "title": "Проверка"}],
                "items": [{
                    "id": "one", "category_id": "test", "category": "Проверка",
                    "title": "Тестовая карта", "ingredients": [{"name": "Ингредиент"}],
                }],
            }), encoding="utf-8")

        with patch.object(main.bot, "download", download):
            await self.send(caption="/admin_import_ttk", document={
                "file_id": "f", "file_unique_id": "unique", "file_name": "ttk.json",
            })
        self.assertIn("Позиций создано: 1", self.replies[-1].text)
        await self.send(content.BTN_TTK)
        self.assertEqual(self.replies[-1].reply_markup.inline_keyboard[0][0].text, "Проверка")
        await self.send(callback="tk:q")
        await self.send("ингредиент")
        self.assertIn("Тестовая карта", self.replies[-1].text)

    async def test_polling_rejects_webhook(self):
        from fastapi import HTTPException, Request

        with self.assertRaises(HTTPException) as error:
            await main.telegram_webhook(Request({"type": "http"}))
        self.assertEqual(error.exception.status_code, 404)
        self.api.assert_not_awaited()

    async def test_startup_on_new_disk(self):
        from types import SimpleNamespace

        started = asyncio.Event()

        async def polling(*args, **kwargs):
            started.set()
            await asyncio.Event().wait()

        self.enterContext(patch.object(main.dp, "start_polling", polling))
        self.api.side_effect = [
            SimpleNamespace(username="test_bot", id=1000),
            SimpleNamespace(title="Засеки", id=-900),
            True,
        ]
        async with main.lifespan(main.app):
            await asyncio.wait_for(started.wait(), timeout=3)
            status = await main.health_status()
            self.assertTrue(status["ok"])
            self.assertEqual(status["update_mode"], "polling")
            self.assertEqual(await storage.load_allowed_users(), [])
            self.assertEqual(json.loads((_DATA / "ttk.json").read_text())["items"], [])
