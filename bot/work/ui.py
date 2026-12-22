"""Common UI. All action, form and upload handlers use the same permission gate."""

import logging
from dataclasses import dataclass

from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import config as cfg
from bot import db

log = logging.getLogger(__name__)
ACTIONS = {}
ROLES = {1: "Бармен", 2: "Старший бармен", 3: "Бар-менеджер"}
HOME = {
    "🛒 Закупки": "buy",
    "🚚 Поставщики": "vendors",
    "📅 График": "schedule",
    "📌 Смена": "board",
    "👤 Профиль": "profile",
}


class InputError(ValueError):
    """Validation message safe to display in the chat."""


def action(name, level=1, prompt=None):
    def register(func):
        if name in ACTIONS:
            raise RuntimeError(name)
        ACTIONS[name] = (level, prompt, func)
        return func

    return register


def buttons(choices):
    if not choices:
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=str(title)[:62], callback_data="w:" + key)]
            for title, key in choices
        ]
    )


async def direct(bot, uid, text, choices=None):
    try:
        await bot.send_message(
            uid, text[:4000], parse_mode=None, reply_markup=buttons(choices)
        )
        return True
    except (TelegramAPIError, OSError):
        log.warning("Личное уведомление не доставлено")
        return False


async def report(bot, route, text, photo=None):
    params = {
        "chat_id": cfg.CHAT_IDS[route],
        "message_thread_id": cfg.THREADS[route],
        "parse_mode": None,
    }
    await bot.send_message(text=text[:4000], **params)
    if photo:
        await bot.send_photo(photo=photo, caption=cfg.ROUTES[route], **params)


@dataclass
class Screen:
    m: Message
    uid: int
    level: int
    session: dict
    arg: str = ""
    text: str | None = None

    @property
    def bot(self):
        return self.m.bot

    @property
    def name(self):
        return db.get("names", self.uid, str(self.uid))

    @property
    def photo(self):
        return self.m.photo[-1].file_id if self.m.photo else None

    async def show(self, text, choices=()):
        for start in range(0, len(text), 3900):
            await self.m.answer(
                text[start : start + 3900],
                parse_mode=None,
                reply_markup=buttons(choices) if start + 3900 >= len(text) else None,
            )

    async def page(self, header, items, base, extra=(), n=None):
        page = int(n if n is not None else self.arg or 0)
        choices = items[page * 10 : page * 10 + 10]
        if page > 0:
            choices.append(("⬅️ Предыдущие", f"{base}:{page - 1}"))
        if len(items) > 10 * (page + 1):
            choices.append(("Дальше ➡️", f"{base}:{page + 1}"))
        await self.show(header, choices + list(extra))

    async def publish(self, route, text, photo=None):
        try:
            await report(self.bot, route, f"{text}\n👤 {self.name} · {self.uid}", photo)
        except Exception:
            log.exception("Ошибка отправки %s", route)
            await self.show(
                f"⚠️ Запись сохранена. Проверьте доставку в группу «{cfg.ROUTES[route]}»."
            )
            return False
        return True

    async def dispatch(self, code):
        name, _, self.arg = code.partition(":")
        if name not in ACTIONS:
            return await self.show("Откройте раздел заново.")
        minimum, prompt, fn = ACTIONS[name]
        if self.level < minimum:
            self.session.pop("form", None)
            return await self.show("Недостаточно прав для этого действия.")
        if self.session["flow"] != "idle" and name not in (
            "backup",
            "routes",
            "probe",
            "summary",
            "profile",
        ):
            return await self.show(
                "Сначала завершите текущий сценарий или нажмите /cancel."
            )
        self.session.pop("form", None)
        if prompt and self.text is None:
            self.session["form"] = code
            return await self.show(prompt + "\n\nОтмена — /cancel")
        try:
            await fn(self)
        except InputError as e:
            if prompt:
                self.session["form"] = code
                return await self.show(f"{e}\n\n{prompt}\n\nОтмена — /cancel")
            await self.show(str(e))
        except (ValueError, KeyError, IndexError) as e:
            if isinstance(e, ValueError) and prompt:
                self.session["form"] = code
                return await self.show("Проверьте ввод и повторите.\n" + prompt)
            await self.show("Данные изменились. Откройте раздел заново.")


def fields(text, n):
    parts = [s.strip() for s in text.split("|")]
    if len(parts) != n or any(not p or len(p) > 250 for p in parts):
        raise ValueError
    return parts


def require(value):
    if not value:
        raise ValueError
    return value
