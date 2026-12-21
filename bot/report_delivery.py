from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Message

from bot import db

logger = logging.getLogger(__name__)


async def deliver_report(
    *,
    session: dict[str, Any],
    action: str,
    flow: str,
    user_id: int,
    reply_to: Message,
    report: Callable[[], Awaitable[Any]],
    bad_request_detail: str | None = None,
) -> bool:
    detail = bad_request_detail or (
        "Не удалось отправить отчёт в группу. Проверьте, что бот добавлен в группу и может писать."
    )
    try:
        await report()
        from bot.storage import default_session

        payload = {k: session[k] for k in default_session() if k in session}
        with db.atomic():
            db.add("reports", action=action, uid=user_id, data=payload)
            # If Telegram fails while acknowledging success, avoid resubmitting this report.
            db.put("sessions", user_id, default_session())
        logger.info("report_ok action=%s user_id=%s flow=%s", action, user_id, flow)
        return True
    except TelegramBadRequest:
        logger.exception(
            "report_fail action=%s user_id=%s flow=%s err=TelegramBadRequest",
            action,
            user_id,
            flow,
        )
        # Keep the draft so the employee can retry delivery.
        try:
            await reply_to.answer(
                f"{detail}\nПроверьте группу и повторите последний шаг. Часть отчёта могла дойти."
            )
        except Exception:
            logger.exception("deliver_report reply failed")
        return False
    except Exception:
        logger.exception(
            "report_fail action=%s user_id=%s flow=%s", action, user_id, flow
        )
        # Keep the draft so the employee can retry delivery.
        try:
            await reply_to.answer(
                "Ошибка отправки. Повторите последний шаг, часть отчёта могла дойти."
            )
        except Exception:
            logger.exception("deliver_report reply failed")
        return False
