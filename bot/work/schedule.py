from datetime import datetime, timedelta

from bot import config as cfg
from bot import db
from bot.work.ui import InputError, action, direct, fields, require


def parse(uid, day, start, end, duty):
    if not str(uid).isdecimal() or len(str(uid)) > 16 or not 0 < int(uid) < 2**53:
        raise InputError(
            "Нужен числовой Telegram ID сотрудника. Его можно узнать по /id в личке с ботом."
        )
    uid = int(uid)
    if not db.role(uid):
        raise InputError(
            f"Сотрудника с ID {uid} нет в команде. Проверьте ID в разделе «Профиль → Сотрудники и роли»."
        )
    duty = duty.casefold()
    if duty not in ("открытие", "закрытие", "смена", "оба"):
        raise InputError("Укажите тип смены — открытие, закрытие, смена или оба.")
    try:
        date = datetime.strptime(day, "%d.%m.%Y").date()
    except ValueError:
        raise InputError(
            "Проверьте дату смены. Нужна существующая дата в формате ДД.ММ.ГГГГ."
        ) from None
    try:
        a = datetime.combine(date, datetime.strptime(start, "%H:%M").time())
        b = datetime.combine(date, datetime.strptime(end, "%H:%M").time())
    except ValueError:
        raise InputError(
            "Проверьте время начала и конца смены. Используйте формат ЧЧ:ММ, от 00:00 до 23:59."
        ) from None
    if a == b:
        raise InputError("Начало и конец смены совпадают. Укажите разное время.")
    if b < a:
        if date == datetime.max.date():
            raise InputError(
                "Дата окончания ночной смены выходит за допустимые пределы."
            )
        b += timedelta(days=1)
    return {
        "uid": uid,
        "start": a.isoformat(timespec="minutes"),
        "end": b.isoformat(timespec="minutes"),
        "duty": duty,
    }


def validate(shifts):
    last = {}
    for s in sorted(shifts.values(), key=lambda x: x["start"]):
        uid = s["uid"]
        previous = last.get(uid)
        if previous:
            if s["start"][:10] == previous["start"][:10]:
                raise InputError(
                    f"На эту дату уже есть смена. У сотрудника может быть одна смена в день.\n{describe(previous)}\n{describe(s)}"
                )
            if s["start"] < previous["end"]:
                raise InputError(
                    f"Смены пересекаются. Проверьте время.\n{describe(previous)}\n{describe(s)}"
                )
        last[uid] = s


def describe(s):
    name = db.get("names", s["uid"], str(s["uid"]))
    date = datetime.fromisoformat(s["start"]).strftime("%d.%m.%Y")
    overnight = " (+1)" if s["end"][:10] != s["start"][:10] else ""
    return (
        f"{date} · {name} · {s['start'][11:]}–{s['end'][11:]}{overnight} · {s['duty']}"
    )


def upcoming():
    t = db.now().strftime("%Y-%m-%dT%H:%M")
    return sorted(
        ((k, s) for k, s in db.rows("shifts").items() if s["end"] > t),
        key=lambda pair: pair[1]["start"],
    )


@action("schedule")
async def schedule(c):
    opts = [
        ("👤 Мои смены и часы", "mine"),
        ("📆 Общий график", "allshifts"),
        ("Сегодня", "today"),
        ("🔄 Обмен сменами", "swap"),
        ("🏖 Пожелания", "wish"),
        ("Запросы на обмен", "requests"),
    ]
    if c.level == 3:
        opts += [
            ("Добавить смену", "newshift"),
            ("Удалить смену", "remove_shift"),
            ("Скачать график Excel", "shiftfile"),
            ("Загрузить Excel", "importshifts"),
            ("Пожелания команды", "wishes"),
        ]
    await c.show("📅 График · время московское", opts)


@action("mine")
async def mine(c):
    month = db.now().strftime("%Y-%m")
    minutes = sum(
        int(
            (
                datetime.fromisoformat(s["end"]) - datetime.fromisoformat(s["start"])
            ).total_seconds()
            / 60
        )
        for s in db.rows("shifts").values()
        if s["uid"] == c.uid and s["start"].startswith(month)
    )
    await c.show(
        f"План за {month} · {minutes // 60} ч {minutes % 60} мин\n"
        + (
            "\n".join(describe(s) for k, s in upcoming() if s["uid"] == c.uid)
            or "Предстоящих смен нет."
        )
    )


@action("allshifts")
async def allshifts(c):
    await c.show("\n".join(describe(s) for k, s in upcoming()) or "График пока пуст.")


@action("today")
async def today(c):
    day = db.now().date().isoformat()
    await c.show(
        "\n".join(
            describe(s)
            for s in db.rows("shifts").values()
            if s["start"][:10] == day
            or s["start"][:10] < day
            and s["end"] > day + "T00:00"
        )
        or "На сегодня смен нет."
    )


@action(
    "newshift",
    3,
    "Для себя напишите «я», для коллеги укажите его Telegram ID из списка команды.\n"
    "ID | дата | начало | конец | открытие, закрытие, смена или оба\n"
    "я | 27.12.2026 | 15:00 | 02:00 | закрытие",
)
async def newshift(c):
    try:
        employee, *shift = fields(c.text, 5)
    except ValueError:
        raise InputError(
            "Заполните все пять полей и разделите их символом |."
        ) from None
    s = parse(c.uid if employee.casefold() == "я" else employee, *shift)
    validate({**db.rows("shifts"), "new": s})
    db.add("shifts", **s)
    text = "📅 Добавлена смена · " + describe(s)
    await c.publish("SCHEDULE", text)
    await direct(c.bot, s["uid"], text)
    await c.show("Смена добавлена.")


@action("remove_shift", 3)
async def remove_shift(c):
    await c.page(
        "Нажмите смену для удаления",
        [(describe(s), "cancelshift:" + k) for k, s in upcoming()],
        "remove_shift",
    )


@action("cancelshift", 3)
async def cancelshift(c):
    s = require(db.get("shifts", c.arg))
    db.remove("shifts", c.arg)
    text = "Отменена смена · " + describe(s)
    await c.publish("SCHEDULE", text)
    await direct(c.bot, s["uid"], text)
    await c.show(text)


@action("wish", 1, "Напишите желаемые выходные и месяц. Например, 5 и 6 января.")
async def wish(c):
    require(1 <= len(c.text) <= 400)
    db.add("wishes", uid=c.uid, text=c.text)
    await c.publish("SCHEDULE", "🏖 Пожелания · " + c.text)
    await c.show("Пожелание записано.")


@action("wishes", 3)
async def wishes(c):
    names = db.people()
    await c.show(
        "\n".join(
            f"{r['time'][:10]} · {names.get(r['uid'], r['uid'])} · {r['text']}"
            for r in list(db.rows("wishes").values())[-30:]
        )
        or "Пока нет пожеланий."
    )


@action("swap")
async def swap(c):
    await c.page(
        "Выберите свою будущую смену",
        [
            (describe(s), "partner:" + k)
            for k, s in upcoming()
            if s["uid"] == c.uid and future(s)
        ],
        "swap",
    )


def future(s):
    return s["start"] > db.now().strftime("%Y-%m-%dT%H:%M")


@action("partner")
async def partner(c):
    a, _, p = c.arg.partition(":")
    await c.page(
        "На какую смену хотите поменяться?",
        [
            (describe(s), f"offer:{a}:{b}")
            for b, s in upcoming()
            if s["uid"] != c.uid and future(s)
        ],
        "partner:" + a,
        n=int(p or 0),
    )


def options(k, r, uid):
    if (r["stage"] == "partner" and r["b"]["uid"] == uid) or (
        r["stage"] == "manager" and uid in cfg.ADMIN_USER_IDS
    ):
        return [
            ("Согласовать", f"yes:{r['stage']}:{k}"),
            ("Отклонить", f"no:{r['stage']}:{k}"),
        ]
    return []


def pair(r):
    return describe(r["a"]) + " ↔ " + describe(r["b"])


@action("offer")
async def offer(c):
    x, y = c.arg.split(":")
    a, b = db.get("shifts", x), db.get("shifts", y)
    require(
        a
        and b
        and future(a)
        and future(b)
        and a["uid"] == c.uid
        and b["uid"] != c.uid
        and db.role(b["uid"])
    )
    r = {"x": x, "y": y, "a": a, "b": b, "stage": "partner"}
    k = db.add("swaps", **r)
    ok = await direct(
        c.bot, b["uid"], "Обмен сменами\n" + pair(r), options(k, r, b["uid"])
    )
    await c.show(
        "Предложение отправлено."
        if ok
        else "Предложение сохранено в запросах. Личное сообщение не доставлено."
    )


@action("requests")
async def requests(c):
    found = False
    for k, r in db.rows("swaps").items():
        opts = options(k, r, c.uid)
        if opts:
            found = True
            await c.show(pair(r), opts)
    if not found:
        await c.show("Нет запросов на согласование.")


@action("yes")
async def yes(c):
    await decide(c, True)


@action("no")
async def no(c):
    await decide(c, False)


async def decide(c, agreed):
    stage, k = c.arg.split(":")
    r = require(db.get("swaps", k))
    require(stage == r["stage"] and options(k, r, c.uid))
    x, y, a, b = r["x"], r["y"], r["a"], r["b"]
    shifts = db.rows("shifts")
    if (
        shifts.get(x) != a
        or shifts.get(y) != b
        or not all(future(s) and db.role(s["uid"]) for s in (a, b))
    ):
        db.remove("swaps", k)
        return await c.show("Запрос устарел.")
    if agreed and stage == "partner":
        r["stage"] = "manager"
        db.put("swaps", k, r)
        for uid in cfg.ADMIN_USER_IDS:
            await direct(
                c.bot, uid, "Оба сотрудника согласны\n" + pair(r), options(k, r, uid)
            )
        return await c.show("Передано менеджеру.")
    with db.atomic():
        if agreed:
            shifts[x] = {**a, "uid": b["uid"]}
            shifts[y] = {**b, "uid": a["uid"]}
            validate(shifts)
            db.put("shifts", x, shifts[x])
            db.put("shifts", y, shifts[y])
        db.remove("swaps", k)
    text = (
        ("Обмен согласован, график обновлён" if agreed else "Обмен отклонён")
        + "\n"
        + pair(r)
    )
    await c.publish("SCHEDULE", text)
    for uid in {a["uid"], b["uid"], c.uid}:
        await direct(c.bot, uid, text)


@action("ack")
async def ack(c):
    answer, key = c.arg.split(":")
    s = require(db.get("shifts", key))
    require(s["uid"] == c.uid and future(s))
    label = {"yes": "Смена подтверждена", "help": "⚠️ Проблема со сменой"}[answer]
    db.put("confirmations", key, {"shift": s, "answer": answer})
    await c.publish("SCHEDULE", label + " · " + describe(s))
    if answer == "help":
        for uid in cfg.ADMIN_USER_IDS:
            await direct(c.bot, uid, label + " · " + describe(s))
    await c.show("Ответ сохранён.")
