from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

from bot import db
from bot.middlewares._event import user_from_event
from bot.storage import default_session, session_lock


def _normalize_session(session: dict[str, Any]) -> dict[str, Any]:
    normalized = default_session()
    normalized.update(session)
    if not isinstance(normalized.get("step"), int) or normalized["step"] < 0:
        normalized["step"] = 0
    return normalized


class SessionMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = user_from_event(event)
        user_id = user.id if user else None

        if user_id is None:
            data["session"] = default_session()
            return await handler(event, data)

        key = str(user_id)
        async with session_lock(key):
            session = _normalize_session(db.get("sessions", key, {}))
            data["session"] = session
            result = await handler(event, data)
            db.put("sessions", key, session)
            return result
