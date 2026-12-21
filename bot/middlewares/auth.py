from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject, Update

from bot import db
from bot.content import MSG_NOT_EMPLOYEE
from bot.middlewares._event import user_from_event


async def _send_not_employee(event: TelegramObject) -> None:
    if isinstance(event, Update):
        if event.message:
            await event.message.answer(MSG_NOT_EMPLOYEE)
        elif event.callback_query:
            await event.callback_query.answer(MSG_NOT_EMPLOYEE, show_alert=True)
    elif isinstance(event, Message):
        await event.answer(MSG_NOT_EMPLOYEE)
    elif isinstance(event, CallbackQuery):
        await event.answer(MSG_NOT_EMPLOYEE, show_alert=True)


class AuthMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = user_from_event(event)

        msg = event.message if isinstance(event, Update) else event
        cb = event.callback_query if isinstance(event, Update) else None
        chat = getattr(cb.message if cb else msg, "chat", None)
        if not user or not chat:
            return None
        cmd = (getattr(msg, "text", None) or "").split("@")[0]
        if cmd in ("/id", "/chatid"):
            await msg.answer(f"ID чата <code>{chat.id}</code>")
            return None
        if chat.type != "private":
            return None
        role = db.role(user.id, user.username)
        if not role:
            await _send_not_employee(event)
            return None
        data["level"] = role
        db.put("names", user.id, user.full_name)
        return await handler(event, data)
