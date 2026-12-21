from datetime import datetime, timedelta
from decimal import Decimal

from bot import db
from bot.work.ui import action, direct, fields, require

LABELS = {
    "HANDOVER": "Передача смены",
    "ISSUES": "Поломки",
    "STOP": "Стоп-лист",
    "GOLIST": "Гоу-лист",
    "PREP": "Заготовки",
}


@action("board")
async def board(c):
    opts = [("✅ Задачи", "tasks")] + [
        (label, "list:" + key) for key, label in LABELS.items()
    ]
    await c.show("📌 Смена", opts)


@action("list")
async def entries(c):
    kind, _, page = c.arg.partition(":")
    label = LABELS[kind]
    items = [
        (i["text"], "entry:" + k)
        for k, i in db.rows("entries").items()
        if i["kind"] == kind and not i.get("done")
    ]
    await c.page(
        label + f" · {len(items)}",
        items[::-1],
        "list:" + kind,
        [
            (
                "➕ Добавить",
                {"PREP": "prep", "ISSUES": "issue"}.get(kind, "note:" + kind),
            )
        ],
        int(page or 0),
    )


@action("note", 1, "Введите позицию или заметку следующей смене.")
async def note(c):
    require(c.arg in ("STOP", "GOLIST", "HANDOVER") and 0 < len(c.text) <= 500)
    await add_entry(c, c.arg, c.text)


@action(
    "issue",
    1,
    "Опишите поломку или пришлите фото с подписью.\nСрочность | что случилось\nСрочно | Не работает холодильник",
)
async def issue(c):
    urgency, desc = fields(c.text, 2)
    await add_entry(c, "ISSUES", urgency + " · " + desc, photo=c.photo)


@action(
    "prep",
    1,
    "Заготовка | объём | дата и время приготовления | срок по ТТК в часах\nКордиал | 2 л | 23.12.2026 10:00 | 72",
)
async def prep(c):
    title, qty, start, h = fields(c.text, 4)
    hours = int(h)
    require(0 < hours <= 87600)
    when = datetime.strptime(start, "%d.%m.%Y %H:%M")
    require(when <= db.now().replace(tzinfo=None))
    deadline = when + timedelta(hours=hours)
    await add_entry(
        c,
        "PREP",
        f"{title} · {qty} · до {deadline:%d.%m %H:%M}",
        deadline=deadline.isoformat(),
        made=start,
    )


async def add_entry(c, kind, text, **extra):
    db.add("entries", uid=c.uid, kind=kind, text=text, **extra)
    await c.publish(kind, LABELS[kind] + "\n" + text, extra.get("photo"))
    c.arg = kind
    await entries(c)


@action("entry")
async def entry(c):
    i = require(db.get("entries", c.arg))
    name = db.get("names", i["uid"], str(i["uid"]))
    opts = []
    if not i.get("done"):
        if i["kind"] == "PREP":
            opts = [
                ("Использована", "finish:used:" + c.arg),
                ("Списана", "finish:waste:" + c.arg),
            ]
            if datetime.fromisoformat(i["deadline"]) <= db.now().replace(tzinfo=None):
                opts = opts[1:]
        elif i["kind"] == "HANDOVER":
            opts = [("Прочитано", "finish:read:" + c.arg)]
        elif i["kind"] != "ISSUES" or c.level >= 2:
            opts = [("Закрыть", "finish:closed:" + c.arg)]
    if i.get("photo"):
        await c.bot.send_photo(c.uid, i["photo"])
    await c.show(f"{i['text']}\n{name} · {i['time'][:16]}\n" + i.get("done", ""), opts)


@action("finish")
async def finish(c):
    state, k = c.arg.split(":")
    i = require(db.get("entries", k))
    require(not i.get("done"))
    kind = i["kind"]
    if kind == "ISSUES":
        require(c.level >= 2)
    if kind == "PREP":
        require(
            state == "waste"
            or (
                state == "used"
                and datetime.fromisoformat(i["deadline"])
                > db.now().replace(tzinfo=None)
            )
        )
    else:
        require(state == ("read" if kind == "HANDOVER" else "closed"))
    label = {
        "read": "Прочитано",
        "used": "Использована",
        "waste": "Списана",
        "closed": "Закрыто",
    }[state]
    db.put("entries", k, {**i, "done": label, "by": c.uid})
    await c.publish(kind, label + " · " + i["text"])
    await c.show(
        label + (". Оформите акт через «Списание»." if state == "waste" else "")
    )


@action("tasks")
async def tasks(c):
    opts = [("➕ Поставить задачу", "tasknew")] if c.level >= 2 else []
    items = [
        (t["status"] + " · " + t["text"], "task:" + k)
        for k, t in db.rows("tasks").items()
        if t["status"] != "принята" and (c.level >= 2 or c.uid == t["uid"])
    ]
    await c.page("✅ Открытые задачи", items, "tasks", opts)


@action(
    "tasknew",
    2,
    "ID сотрудника | срок | период в днях (0 разово, 7 еженедельно) | задача\n123456 | 25.12.2026 14:00 | 7 | Вымыть холодильник",
)
async def tasknew(c):
    uid, when, days, text = fields(c.text, 4)
    deadline = datetime.strptime(when, "%d.%m.%Y %H:%M")
    require(
        db.role(int(uid))
        and 0 <= int(days) <= 365
        and deadline > db.now().replace(tzinfo=None)
    )
    await assign(
        c,
        {
            "uid": int(uid),
            "creator": c.uid,
            "deadline": deadline.isoformat(),
            "period": int(days),
            "text": text,
            "status": "в работе",
        },
    )


async def assign(c, t):
    k = db.add("tasks", **t)
    text = f"✅ Задача · {t['text']}\nСрок {t['deadline'][:16]} · {t['uid']}"
    await c.publish("TASKS", text)
    ok = await direct(c.bot, t["uid"], text, [("Открыть", "task:" + k)])
    await c.show(
        "Задача создана." if ok else "Сохранено, личное уведомление не доставлено."
    )


@action("task")
async def task(c):
    t = require(db.get("tasks", c.arg))
    require(c.level >= 2 or c.uid == t["uid"])
    opts = []
    if t["status"] == "в работе" and c.uid == t["uid"]:
        opts.append(("Приложить фото", "proof:" + c.arg))
    if t["status"] == "на проверке" and c.level >= 2:
        opts += [("Принять", "approve:" + c.arg), ("Вернуть", "reject:" + c.arg)]
    if t.get("photo"):
        await c.bot.send_photo(c.uid, t["photo"])
    await c.show(
        f"{t['text']}\n{t['status']} · до {t['deadline'][:16]} · {t['uid']}", opts
    )


@action("proof", 1, "Пришлите фото выполненной задачи.")
async def proof(c):
    t = require(db.get("tasks", c.arg))
    require(t["uid"] == c.uid and t["status"] == "в работе" and c.photo)
    t.update(status="на проверке", photo=c.photo)
    db.put("tasks", c.arg, t)
    await c.publish("TASKS", "На проверке · " + t["text"], c.photo)
    if db.role(t["creator"]) >= 2:
        await direct(
            c.bot, t["creator"], "Проверьте задачу", [("Проверить", "task:" + c.arg)]
        )
    await c.show("Отправлено на проверку.")


@action("approve", 2)
async def approve(c):
    await result(c, True)


@action("reject", 2)
async def reject(c):
    await result(c, False)


async def result(c, accepted):
    t = require(db.get("tasks", c.arg))
    require(t["status"] == "на проверке")
    t["status"] = "принята" if accepted else "в работе"
    db.put("tasks", c.arg, t)
    text = t["text"] + " · " + t["status"]
    await c.publish("TASKS", text)
    await c.show(text)
    await direct(c.bot, t["uid"], text)
    if accepted and t["period"] and db.role(t["uid"]):
        when = datetime.fromisoformat(t["deadline"])
        step = timedelta(days=t["period"])
        when += step
        while when <= db.now().replace(tzinfo=None):
            when += step
        await assign(
            c,
            {
                "uid": t["uid"],
                "creator": t["creator"],
                "deadline": when.isoformat(),
                "period": t["period"],
                "text": t["text"],
                "status": "в работе",
            },
        )


def digest(day):
    events = [r for r in db.rows("reports").values() if r["time"].startswith(day)]
    invoices = [r["data"]["invoices"] for r in events if r["action"] == "invoices"]
    value = sum(Decimal(x.get("amount", "0")) for x in invoices)
    lines = [f"📊 Засеки · {day} МСК"]
    for k, title in [
        ("opening", "Открытие"),
        ("line", "Лайн-чек"),
        ("closing", "Закрытие"),
        ("move", "Перемещения"),
        ("write_off", "Списания"),
    ]:
        selected = [r for r in events if r["action"] == k]
        info = (
            str(len(selected))
            if k in ("move", "write_off")
            else ", ".join(r["time"][11:16] for r in selected) or "нет отчёта"
        )
        lines.append(f"{title} · {info}")
    lines.append(f"Накладных · {len(invoices)} · известная сумма {value} ₽")
    lines.append(f"Строк в закупках · {len(db.rows('cart'))}")
    lines.append(
        f"Не закрыто задач · {sum(v['status'] != 'принята' for v in db.rows('tasks').values())}"
    )
    lines.append(
        f"Недостач за день · {sum(o.get('accepted_at', '').startswith(day) and bool(o.get('missing')) for o in db.rows('orders').values())}"
    )
    for i in db.rows("entries").values():
        if not i.get("done") and (
            i["kind"] == "ISSUES"
            or (
                i.get("deadline")
                and i["deadline"] <= (db.now() + timedelta(days=1)).isoformat()
            )
        ):
            lines.append(i["text"])
    from bot.work.schedule import describe

    lines.append("Сегодня работают")
    lines.extend(
        describe(s)
        for s in db.rows("shifts").values()
        if s["start"].startswith(db.now().date().isoformat())
    )
    return "\n".join(lines)


@action("summary", 3)
async def summary(c):
    day = (db.now() - timedelta(days=int(c.arg or 0))).date().isoformat()
    await c.show(digest(day), [("Вчера", "summary:1"), ("Сегодня", "summary:0")])
