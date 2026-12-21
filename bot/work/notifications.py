"""Minute tick in Moscow time. Persist successful notification keys across restarts."""

import logging
from datetime import datetime, timedelta

from bot import config as cfg
from bot import db
from bot.work.board import digest
from bot.work.schedule import describe
from bot.work.ui import direct, report

log = logging.getLogger(__name__)


async def tick(bot):
    now = db.now().replace(tzinfo=None)
    today = now.date().isoformat()
    recent = db.get("settings", "notices", {})
    sent = {
        k: v
        for k, v in recent.items()
        if v >= (now - timedelta(days=8)).date().isoformat()
    }

    async def once(key, to, text, choices=None):
        key = f"{key}:{to}"
        if key in sent:
            return
        if isinstance(to, int):
            if not db.role(to) or not await direct(bot, to, text, choices):
                return
        else:
            try:
                await report(bot, to, text)
            except Exception:
                log.exception("Ошибка отправки уведомления %s", to)
                return
        sent[key] = today
        db.put("settings", "notices", sent)

    def due(moment, window=10):
        return moment <= now < moment + timedelta(minutes=window)

    if now.hour == 9:
        body = digest((now - timedelta(days=1)).date().isoformat())
        for uid in cfg.ADMIN_USER_IDS:
            await once("daily" + today, uid, body)
        if cfg.GROUP_SUMMARY:
            await once("daily" + today, "SUMMARY", body)
    state = db.get("settings", "shift", {})
    if state.get("day") != today:
        state = {}
    if now.hour == 13 and not state.get("opening_done"):
        await once("missed" + today, "OPENING", "⚠️ К 13:00 не получен отчёт открытия.")
    if now.day == 20 and now.hour == 12:
        for uid in db.people():
            await once(
                "wish" + today,
                uid,
                "Пора отправить пожелания на следующий месяц.",
                [("Пожелания", "wish")],
            )
    for k, s in db.rows("shifts").items():
        start = datetime.fromisoformat(s["start"])
        end = datetime.fromisoformat(s["end"])
        uid = s["uid"]
        key = k + s["start"] + str(uid)
        if due((start - timedelta(days=1)).replace(hour=20, minute=0), 60):
            await once(
                "tomorrow" + key,
                uid,
                "📅 Завтра смена · " + describe(s),
                [("✅ Я помню", "ack:yes:" + k), ("⚠️ Есть проблема", "ack:help:" + k)],
            )
        if due(start - timedelta(minutes=30)):
            await once("soon" + key, uid, "Скоро на смену · " + describe(s))
        if s["duty"] in ("открытие", "оба"):
            if not state.get("opening_done") and (
                due(start)
                or (start <= now < end and now.hour == 12 and 30 <= now.minute < 40)
            ):
                handover = "\n".join(
                    i["text"]
                    for i in db.rows("entries").values()
                    if i["kind"] == "HANDOVER" and not i.get("done")
                )
                await once(
                    ("open" if due(start) else "late") + key,
                    uid,
                    "☀️ Пройдите открытие.\n" + handover,
                )
            if start <= now < end and now.hour == 15 and not state.get("line_done"):
                await once("line" + key, uid, "🍸 Пройдите лайн-чек до 16:00.")
        if s["duty"] in ("закрытие", "оба") and due(end - timedelta(hours=1)):
            await once(
                "close" + key, uid, "🌙 Через час конец смены. Не забудьте закрытие."
            )
    for k, i in db.rows("entries").items():
        if i.get("done") or i["kind"] != "PREP":
            continue
        remaining = datetime.fromisoformat(i["deadline"]) - now
        if remaining <= timedelta():
            await once(
                "expired" + k + today,
                "PREP",
                "⛔ Срок истёк. Проверьте остаток и спишите · " + i["text"],
            )
        elif remaining <= timedelta(hours=12):
            await once("expires" + k, "PREP", "⏳ Осталось до 12 часов · " + i["text"])
    for k, t in db.rows("tasks").items():
        if t["status"] == "в работе" and datetime.fromisoformat(t["deadline"]) <= now:
            await once(
                "task" + k + today, "TASKS", f"Просрочено · {t['text']} · {t['uid']}"
            )
            await once("task" + k + today, t["uid"], "Просрочено · " + t["text"])
    pending = {i["vendor"] for i in db.rows("cart").values()}
    for k, v in db.rows("vendors").items():
        cutoff = datetime.fromisoformat(today + "T" + v["cutoff"])
        if k in pending and due(cutoff - timedelta(hours=1), 60):
            for uid in db.people():
                if db.role(uid) >= 2:
                    await once(
                        "order" + k + today,
                        uid,
                        f"🚚 {v['name']} принимает заказы до {v['cutoff']}. В закупках есть позиции.",
                    )
