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
with patch.dict(
    os.environ,
    {
        "BOT_TOKEN": "1000:test",
        "ADMIN_GROUP_CHAT_ID": "-900",
        "ADMIN_USER_IDS": "10",
        "DATA_DIR": str(_DATA),
        "BOT_UPDATE_MODE": "polling",
        "TELEGRAM_PROXY": "",
        "THREAD_OPENING": "101",
        "HANDOVER_CHAT_ID": "-901",
        "PURCHASES_CHAT_ID": "-902",
        "THREAD_CLOSING": "102",
        "THREAD_LINE": "103",
        "THREAD_GOLIST": "",
        "THREAD_INVOICES": "",
        "THREAD_MOVE": "",
        "THREAD_WRITE_OFF": "",
        "TTK_PATH": str(_DATA / "ttk.json"),
        "PYTHON_DOTENV_DISABLED": "1",
    },
):
    from bot import backups, config, content, db, main, shift_reminders, storage


def tearDownModule():
    _directory.cleanup()


class BotTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        for path in _DATA.glob("*.json"):
            path.unlink()
        db.close()
        config.DB_PATH.unlink(missing_ok=True)
        backups._ready = False
        self.api = AsyncMock(return_value=True)
        self.enterContext(patch.object(main.bot.session, "make_request", self.api))
        self.sequence = 0

    async def asyncTearDown(self):
        db.close()

    async def send(self, text=None, *, photo=None, callback=None, uid=10, **extra):
        self.sequence += 1
        user = {"id": uid, "is_bot": False, "first_name": "Бармен"}
        message = {
            "message_id": self.sequence,
            "date": 1700000000,
            "chat": {"id": uid, "type": "private"},
            "from": user,
            **extra,
        }
        if photo:
            message["photo"] = [
                {
                    "file_id": photo,
                    "file_unique_id": photo,
                    "width": 10,
                    "height": 10,
                }
            ]
        if text:
            message["text"] = text
        payload = {"message": message}
        if callback:
            payload = {
                "callback_query": {
                    "id": str(self.sequence),
                    "chat_instance": "chat",
                    "from": user,
                    "data": callback,
                    "message": message,
                }
            }
        update = Update.model_validate({"update_id": self.sequence, **payload})
        await main.dp.feed_update(main.bot, update)

    @property
    def replies(self):
        return [
            call.args[1]
            for call in self.api.await_args_list
            if getattr(call.args[1], "chat_id", None) in (10, 11)
        ]

    @property
    def reports(self):
        return [
            call.args[1]
            for call in self.api.await_args_list
            if getattr(call.args[1], "chat_id", None) == -900
        ]

    async def test_access_and_menu(self):
        await self.send("/start", uid=11)
        self.assertEqual(self.replies[-1].text, content.MSG_NOT_EMPLOYEE)
        await self.send("/staff_add 11")
        await self.send("/start", uid=11)
        welcome = self.replies[-1]
        self.assertIn("Засеки", welcome.text)
        self.assertEqual(
            [b.text for row in welcome.reply_markup.keyboard for b in row],
            [
                content.BTN_OPENING,
                content.BTN_CLOSING,
                content.BTN_LINE,
                content.BTN_TTK,
                content.BTN_INVOICES,
                content.BTN_MOVE,
                content.BTN_WRITE_OFF,
                "🛒 Закупки",
                "🚚 Поставщики",
                "📅 График",
                "📌 Смена",
                "👤 Профиль",
                content.BTN_BACK,
            ],
        )
        await self.send("/staff_remove 11")
        await self.send(content.BTN_OPENING, uid=11)
        self.assertEqual(self.replies[-1].text, content.MSG_NOT_EMPLOYEE)

    async def test_opening_and_resume(self):
        await self.send(content.BTN_OPENING)
        await self.send("Да")
        for i in range(12):
            await self.send(photo=f"o{i}")
        self.assertFalse(self.reports)
        db.close()
        await self.send("/start")
        self.assertIn("2/3", self.replies[-1].text)
        await self.send(photo="o12")
        self.assertEqual(
            [p.photo for p in self.reports[1:]], [f"o{i}" for i in range(13)]
        )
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
        for text in [
            content.BTN_MOVE,
            "Чай",
            "Для работы",
            "Сегодня",
            "Склад — бар",
            content.BTN_WRITE_OFF,
            "Чай",
            "Брак",
            "Сегодня",
        ]:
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
        self.assertEqual(db.get("settings", "ttk")["items"], [])

        async def download(document, destination):
            destination.write_text(
                json.dumps(
                    {
                        "categories": [{"id": "test", "title": "Проверка"}],
                        "items": [
                            {
                                "id": "one",
                                "category_id": "test",
                                "category": "Проверка",
                                "title": "Тестовая карта",
                                "ingredients": [{"name": "Ингредиент"}],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

        with patch.object(main.bot, "download", download):
            await self.send(
                caption="/admin_import_ttk",
                document={
                    "file_id": "f",
                    "file_unique_id": "unique",
                    "file_name": "ttk.json",
                },
            )
        self.assertIn("Позиций создано: 1", self.replies[-1].text)
        await self.send(content.BTN_TTK)
        self.assertEqual(
            self.replies[-1].reply_markup.inline_keyboard[0][0].text, "Проверка"
        )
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
            self.assertEqual(db.get("settings", "ttk")["items"], [])

    def outbound(self, chat_id):
        return [
            r.args[1]
            for r in self.api.await_args_list
            if getattr(r.args[1], "chat_id", None) == chat_id
        ]

    async def test_roles_and_groups(self):
        await self.send("/role 11 senior")
        self.assertEqual(db.role(11), 2)
        await self.send(callback="w:newvendor", uid=11)
        self.assertIn("Недостаточно", self.replies[-1].text)
        await self.send("/role 11 bar")
        await self.send(callback="w:history", uid=11)
        self.assertIn("Недостаточно", self.replies[-1].text)
        await self.send("/summary", uid=11)
        self.assertIn("Недостаточно", self.replies[-1].text)
        await self.send("/routes")
        self.assertIn("-902", self.replies[-1].text)
        await self.send(callback="w:probe")
        self.assertIn("Закупки", self.outbound(-902)[-1].text)
        await self.send("/id", chat={"id": -1111, "type": "supergroup"})
        self.assertIn("-1111", self.outbound(-1111)[-1].text)
        await self.send("/summary", chat={"id": -1111, "type": "supergroup"})
        self.assertEqual(len(self.outbound(-1111)), 1)

    async def test_distinct_routes(self):
        with patch.dict(config.CHAT_IDS, OPENING=-700, CLOSING=-701, LINE=-702):
            await self.send(content.BTN_OPENING)
            for i in range(13):
                await self.send(photo=str(i))
            await self.send(content.BTN_LINE)
            for i in range(3):
                await self.send(photo=str(i))
            await self.send(callback="line_rate:4")
            await self.send(content.BTN_CLOSING)
            for i in range(10):
                await self.send(photo=str(i))
            for ans in ["1", "2", "Проверить аппарат", "Яблоки"]:
                await self.send(ans)
            self.assertEqual(
                [len(self.outbound(x)) for x in (-700, -701, -702, -901, -902, -900)],
                [14, 16, 5, 1, 1, 0],
            )

    async def test_order_and_receiving(self):
        await self.send("/role 11 bar")
        await self.send(callback="w:newvendor")
        await self.send("Тест | контакт | пн | 1000 | 15:00 | Привет, заказ")
        k = next(iter(db.rows("vendors")))
        await self.send(callback="w:product:" + k)
        await self.send("Вода | шт | 50")
        await self.send(callback="w:catalog:" + k, uid=11)
        qty = self.replies[-1].reply_markup.inline_keyboard[0][0].callback_data
        await self.send(callback=qty, uid=11)
        await self.send("10", uid=11)
        self.assertIn("10 шт", self.outbound(-902)[-1].text)
        await self.send(callback="w:review:" + k)
        token = db.get("sessions", 10)["review"]["token"]
        await self.send(callback="w:sent:" + token)
        self.assertFalse(db.rows("cart"))
        await self.send(callback="w:partial:" + token, uid=11)
        await self.send("8", uid=11)
        self.assertEqual(db.get("orders", token)["missing"][0]["qty"], "2")
        await self.send(callback="w:requeue:" + token)
        await self.send(callback="w:requeue:" + token)
        self.assertEqual(next(iter(db.rows("cart").values()))["qty"], "2")
        await self.send(callback="w:invoice:" + token, uid=11)
        await self.send("42 | 23.12.2026 | 400 | Вода | 2 шт", uid=11)
        await self.send(photo="1", uid=11)
        await self.send(photo="2", uid=11)
        self.assertIn("#тест", self.reports[-3].text)
        await self.send(callback="w:find")
        await self.send("42")
        self.assertIn("400", self.replies[-1].reply_markup.inline_keyboard[0][0].text)

    async def test_tasks_and_board(self):
        await self.send("/role 11 bar")
        await self.send(callback="w:tasknew")
        await self.send("11 | 10.02.2098 10:00 | 7 | Вымыть стойку")
        task = next(iter(db.rows("tasks")))
        await self.send(callback="w:proof:" + task, uid=11)
        await self.send(photo="taskphoto", uid=11)
        self.assertEqual(db.get("tasks", task)["status"], "на проверке")
        await self.send(callback="w:approve:" + task, uid=11)
        self.assertEqual(db.get("tasks", task)["status"], "на проверке")
        await self.send(callback="w:approve:" + task)
        self.assertEqual(len(db.rows("tasks")), 2)
        await self.send(callback="w:note:STOP")
        await self.send("Лимонад")
        await self.send(callback="w:issue")
        await self.send(photo="fault", caption="Срочно | Блендер")
        await self.send(callback="w:prep")
        await self.send("Сироп | 1 л | 01.01.2025 09:00 | 24")
        self.assertEqual(len(db.rows("entries")), 3)
        from bot.work.notifications import tick

        await tick(main.bot)
        await tick(main.bot)
        self.assertEqual(
            sum("Срок истёк" in (getattr(m, "text", "") or "") for m in self.reports), 1
        )

    async def test_manual_shift_unknown_employee_and_retry(self):
        opening = "123456789 | 25.12.2026 | 11:00 | 23:00 | открытие"
        closing = "123456789 | 26.12.2026 | 15:00 | 02:00 | закрытие"
        await self.send(callback="w:newshift")
        for line in (opening, closing):
            await self.send(line)
            self.assertIn("с ID 123456789 нет в команде", self.replies[-1].text)
        self.assertFalse(db.rows("shifts"))
        self.assertFalse(self.reports)
        await self.send(opening.replace("123456789", "Я"))
        self.assertEqual(next(iter(db.rows("shifts").values()))["uid"], 10)
        await self.send("/role 123456789 bar")
        for line in (opening, closing):
            await self.send(callback="w:newshift")
            await self.send(line)
            self.assertEqual(self.replies[-1].text, "Смена добавлена.")
        times = {
            (s["start"], s["end"])
            for s in db.rows("shifts").values()
            if s["uid"] == 123456789
        }
        self.assertEqual(
            times,
            {
                ("2026-12-25T11:00", "2026-12-25T23:00"),
                ("2026-12-26T15:00", "2026-12-27T02:00"),
            },
        )

    async def test_manual_shift_errors_keep_form_open(self):
        await self.send(callback="w:newshift")
        await self.send("я | 26.12.2026 | 15:00 | 02:00 | Закрытие")
        await self.send(callback="w:newshift")
        for line, reason in [
            ("я | 26.12.2026", "пять полей"),
            ("@user | 27.12.2026 | 10:00 | 22:00 | смена", "числовой"),
            ("я | 31.02.2026 | 10:00 | 22:00 | смена", "дату"),
            ("я | 27.12.2026 | 25:00 | 22:00 | смена", "время"),
            ("я | 27.12.2026 | 12:00 | 12:00 | смена", "совпадают"),
            ("я | 27.12.2026 | 10:00 | 22:00 | выход", "тип смены"),
            ("я | 26.12.2026 | 10:00 | 12:00 | смена", "уже есть смена"),
            ("я | 27.12.2026 | 01:00 | 12:00 | смена", "пересекаются"),
        ]:
            await self.send(line)
            self.assertIn(reason, self.replies[-1].text)
            self.assertEqual(len(db.rows("shifts")), 1)
        await self.send("я | 27.12.2026 | 02:00 | 12:00 | смена")
        self.assertEqual(len(db.rows("shifts")), 2)

    async def test_excel_unknown_employee_reports_row(self):
        from bot.work.sheets import build

        with self.assertRaisesRegex(ValueError, "Строка 7.*ID 123456789 нет в команде"):
            build(
                "shifts",
                [(7, ["123456789", "25.12.2026", "11:00", "23:00", "открытие"])],
            )

    async def test_excel_and_swaps(self):
        from bot.work.sheets import excel, read_excel

        await self.send("/role 11 bar")
        await self.send("/role 12 bar")
        rows = [
            ["11", "10.02.2098", "15:00", "02:00", "закрытие"],
            ["12", "13.02.2098", "11:00", "22:00", "открытие"],
        ]
        raw = excel("shifts", rows, [])
        self.assertEqual(read_excel("shifts", raw)[0][1], rows[0])

        async def download(doc, destination):
            destination.write(raw)

        await self.send(callback="w:importshifts")
        with patch.object(main.bot, "download", download):
            await self.send(
                document={
                    "file_id": "f",
                    "file_unique_id": "f",
                    "file_name": "shifts.xlsx",
                }
            )
        self.assertFalse(db.rows("shifts"))
        await self.send(callback="w:apply:" + db.get("sessions", 10)["staged"]["token"])
        a, b = db.rows("shifts")
        self.assertIn("2098-02-11", db.get("shifts", a)["end"])
        await self.send(callback=f"w:offer:{a}:{b}", uid=11)
        key = next(iter(db.rows("swaps")))
        await self.send(callback="w:yes:partner:" + key, uid=12)
        self.assertEqual(db.get("shifts", a)["uid"], 11)
        await self.send(callback="w:yes:manager:" + key)
        self.assertEqual(db.get("shifts", a)["uid"], 12)
        self.assertEqual(db.get("shifts", b)["uid"], 11)

    async def test_migration_and_pin_restore(self):
        from types import SimpleNamespace

        from cryptography.exceptions import InvalidTag

        config.ALLOWED_USERS_PATH.write_text('{"users":[{"user_id":11}]}')
        config.SESSIONS_PATH.write_text('{"sessions":{"11":{"step":3}}}')
        config.SHIFT_REMINDERS_PATH.write_text('{"state":{"opening_done":true}}')
        config.TTK_PATH.write_text('{"categories":[],"items":[{"id":"test"}]}')
        bot = AsyncMock()
        bot.id = 1000
        pin = SimpleNamespace(text=backups.FIRST_PIN, document=None, message_id=1)
        bot.send_document.return_value = SimpleNamespace(message_id=2)
        bot.get_chat.return_value = SimpleNamespace(
            type="supergroup", username=None, pinned_message=pin
        )
        with (
            patch.object(config, "BACKUP_CHAT_ID", -111),
            patch.object(config, "BACKUP_KEY", os.urandom(32).hex()),
        ):
            await backups.initialize(bot)
            self.assertEqual(db.role(11), 1)
            pin.message_id = 2
            db.add("orders", title="Тест")
            await backups.send(bot)
            file = bot.send_document.await_args.args[1].data
            self.assertNotIn(b"SQLite", file)
            self.assertEqual(bot.pin_chat_message.await_count, 2)
            pin.document = SimpleNamespace(file_size=len(file))
            pin.date = db.now()

            async def download(doc, destination):
                destination.write(file)

            bot.download.side_effect = download
            db.close()
            config.DB_PATH.unlink()
            backups._ready = False
            with (
                patch.object(config, "BACKUP_KEY", os.urandom(32).hex()),
                self.assertRaises(InvalidTag),
            ):
                await backups.initialize(bot)
            self.assertFalse(config.DB_PATH.exists())
            self.assertEqual(bot.pin_chat_message.await_count, 2)
            await backups.initialize(bot)
            self.assertEqual(db.get("sessions", 11)["step"], 3)
            self.assertTrue(db.get("settings", "shift")["opening_done"])
            self.assertEqual(len(db.rows("orders")), 1)
            self.assertEqual(db.get("settings", "ttk")["items"][0]["id"], "test")
            self.assertEqual(db.role(11), 1)

    async def test_invalid_backup_configuration_and_pin(self):
        from types import SimpleNamespace

        bot = AsyncMock()
        bot.get_chat.return_value = SimpleNamespace(
            type="supergroup", username=None, pinned_message=None
        )
        with (
            patch.object(config, "BACKUP_CHAT_ID", -111),
            patch.object(config, "BACKUP_KEY", os.urandom(32).hex()),
        ):
            with self.assertRaises(RuntimeError):
                await backups.initialize(bot)
            self.assertFalse(config.DB_PATH.exists())
            bot.send_document.assert_not_awaited()

    async def test_price_upload_aliases_and_no_automatic_send(self):
        from bot.work.sheets import build, excel, read_excel

        await self.send(callback="w:newvendor")
        await self.send("Тест | контакт | пн | 1000 | 15:00 | Привет, заказ")
        k, v = next(iter(db.rows("vendors").items()))
        db.put("vendors", k, {**v, "chat": -555})
        data = excel("catalog", [["Тест", "Мята", "кг", "150,50"]], [])

        async def download(doc, destination):
            destination.write(data)

        await self.send(callback="w:prices")
        with patch.object(main.bot, "download", download):
            await self.send(
                document={
                    "file_id": "f",
                    "file_unique_id": "f",
                    "file_name": "price.xlsx",
                }
            )
        token = db.get("sessions", 10)["staged"]["token"]
        await self.send(callback="w:apply:" + token)
        self.assertEqual(next(iter(db.rows("catalog").values()))["price"], "150.50")
        with self.assertRaises(ValueError):
            build("catalog", [(2, ["Нет", "Мята", "кг", "160"])])
        self.assertEqual(read_excel("catalog", data)[0][1][1], "Мята")
        await self.send(callback="w:need:" + k)
        await self.send("Лайм | 2 | кг")
        await self.send(callback="w:review:" + k)
        self.assertFalse(self.outbound(-555))
        send = "w:send:" + db.get("sessions", 10)["review"]["token"]
        await self.send(callback=send)
        await self.send(callback=send)
        self.assertEqual(len(self.outbound(-555)), 1)

    async def test_failed_pin_preserves_old_copy(self):
        from types import SimpleNamespace

        bot = AsyncMock()
        bot.id = 1000
        bot.get_chat.return_value = SimpleNamespace(
            type="supergroup",
            username=None,
            pinned_message=SimpleNamespace(
                text=backups.FIRST_PIN, document=None, message_id=1
            ),
        )
        bot.pin_chat_message.side_effect = RuntimeError()
        with (
            patch.object(config, "BACKUP_CHAT_ID", -111),
            patch.object(config, "BACKUP_KEY", os.urandom(32).hex()),
        ):
            with self.assertRaises(RuntimeError):
                await backups.initialize(bot)
            self.assertFalse(backups._ready)
            bot.unpin_chat_message.assert_not_awaited()

    async def test_real_backup_api_arguments(self):
        from types import SimpleNamespace

        marker = SimpleNamespace(text=backups.FIRST_PIN, document=None, message_id=21)
        chat = SimpleNamespace(type="supergroup", username=None, pinned_message=marker)
        self.api.side_effect = [chat, chat, SimpleNamespace(message_id=22), True, True]
        with (
            patch.object(config, "BACKUP_CHAT_ID", -111),
            patch.object(config, "BACKUP_KEY", os.urandom(32).hex()),
        ):
            await backups.initialize(main.bot)
        calls = [call.args[1] for call in self.api.await_args_list]
        self.assertEqual(
            [type(call).__name__ for call in calls],
            [
                "GetChat",
                "GetChat",
                "SendDocument",
                "PinChatMessage",
                "UnpinChatMessage",
            ],
        )
        self.assertEqual(calls[-2].message_id, 22)
        self.assertEqual(calls[-1].message_id, 21)
        self.assertIsNone(calls[-1].business_connection_id)

    async def test_reminder_and_personal_summary(self):
        from bot.work.notifications import tick

        await self.send("/role 11 bar")
        db.add(
            "shifts",
            uid=11,
            start="2098-02-11T11:00",
            end="2098-02-11T23:00",
            duty="оба",
        )
        with patch.object(
            db, "now", return_value=datetime(2098, 2, 10, 20, 1, tzinfo=db.TZ)
        ):
            await tick(main.bot)
            await tick(main.bot)
        self.assertEqual(len(self.outbound(11)), 1)
        self.assertIn("Завтра", self.outbound(11)[0].text)
        self.api.reset_mock()
        with (
            patch.object(
                db, "now", return_value=datetime(2098, 2, 11, 9, 1, tzinfo=db.TZ)
            ),
            patch.object(config, "GROUP_SUMMARY", False),
        ):
            await tick(main.bot)
            await tick(main.bot)
        self.assertEqual(len(self.outbound(10)), 1)
        self.assertFalse(self.outbound(11))
        self.assertFalse(self.reports)

    async def test_reject_stale_order_and_stale_privileges(self):
        await self.send("/role 11 senior")
        await self.send(callback="w:newvendor")
        await self.send("Тест | контакт | пн | 1000 | 15:00 | Привет, заказ")
        k = next(iter(db.rows("vendors")))
        await self.send(callback="w:need:" + k)
        await self.send("Лайм | 2 | кг")
        await self.send(callback="w:review:" + k, uid=11)
        token = db.get("sessions", 11)["review"]["token"]
        await self.send(callback="w:need:" + k)
        await self.send("Лайм | 1 | кг")
        await self.send(callback="w:sent:" + token, uid=11)
        self.assertFalse(db.rows("orders"))
        await self.send(callback="w:review:" + k, uid=11)
        token = db.get("sessions", 11)["review"]["token"]
        await self.send("/role 11 bar")
        await self.send(callback="w:sent:" + token, uid=11)
        self.assertFalse(db.rows("orders"))
        self.assertEqual(next(iter(db.rows("cart").values()))["qty"], "3")

    async def test_daily_summary_in_forum_topic(self):
        from bot.work.notifications import tick

        with (
            patch.object(
                db, "now", return_value=datetime(2098, 2, 11, 9, 1, tzinfo=db.TZ)
            ),
            patch.object(config, "GROUP_SUMMARY", True),
            patch.dict(config.CHAT_IDS, SUMMARY=config.ADMIN_GROUP_CHAT_ID),
            patch.dict(config.THREADS, SUMMARY=39),
        ):
            await tick(main.bot)
            await tick(main.bot)
            self.assertEqual(len(self.reports), 1)
            self.assertEqual(self.reports[0].message_thread_id, 39)
            self.assertEqual(len(self.outbound(10)), 1)
            await self.send("/routes")
            self.assertIn("Сводка · -900 · тема 39", self.replies[-1].text)
