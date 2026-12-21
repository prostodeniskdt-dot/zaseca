"""Supplier catalogue, shared shopping list, order review and receiving."""

from datetime import datetime
from decimal import Decimal

from aiogram.exceptions import TelegramAPIError
from aiogram.types import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup

from bot import config as cfg
from bot import db
from bot.work.ui import action, direct, fields, require


def number(value, zero=False):
    s = str(value).replace(",", ".")
    require(
        s.replace(".", "", 1).isdigit()
        and len(s) <= 10
        and len(s.partition(".")[2]) <= 3
    )
    v = Decimal(s)
    require(v >= 0 if zero else v > 0)
    return str(v)


def amount(v):
    return f"{v:.2f}"


def line(x):
    return f"{x['title']} — {x['qty']} {x['unit']}"


def total(items):
    return sum(Decimal(i["qty"]) * Decimal(i["price"]) for i in items)


def cart(vendor):
    return {k: x for k, x in db.rows("cart").items() if x["vendor"] == vendor}


def insert_item(uid, vendor, title, qty, unit, price="0"):
    same = next(
        (
            (k, i)
            for k, i in cart(vendor).items()
            if (i["title"].casefold(), i["unit"].casefold(), i["price"])
            == (title.casefold(), unit.casefold(), price)
        ),
        None,
    )
    if same:
        k, i = same
        i["qty"] = str(Decimal(i["qty"]) + Decimal(qty))
        db.put("cart", k, i)
        return
    db.add("cart", uid=uid, vendor=vendor, title=title, qty=qty, unit=unit, price=price)


@action("vendors")
async def vendors(c):
    opts = (
        [
            ("➕ Новый поставщик", "newvendor"),
            ("📥 Загрузить прайс", "prices"),
            ("📄 Шаблон прайса", "pricefile"),
        ]
        if c.level == 3
        else []
    )
    await c.page(
        "🚚 Поставщики",
        [(v["name"], "vendor:" + k) for k, v in db.rows("vendors").items()],
        "vendors",
        opts,
    )


@action(
    "newvendor",
    3,
    "Отправьте через | название, контакт, условия и дни доставки, минимальную сумму, время отсечки и начало сообщения.\nСтар Бар | @manager | Пн, ср, пт, оплата при приёмке | 5000 | 17:00 | Привет! Заказ на бар «Засеки»!",
)
async def newvendor(c):
    name, contact, terms, minimum, cutoff, hello = fields(c.text, 6)
    require(len(name) <= 60)
    cutoff = datetime.strptime(cutoff, "%H:%M").strftime("%H:%M")
    old = db.rows("vendors")
    key = next(
        (k for k, v in old.items() if v["name"].casefold() == name.casefold()), None
    )
    payload = {
        "name": name,
        "contact": contact,
        "terms": terms,
        "minimum": number(minimum, True),
        "cutoff": cutoff,
        "hello": hello,
    }
    if key:
        db.put("vendors", key, {**old[key], **payload})
    else:
        key = db.add("vendors", **payload)
    await c.publish("SUPPLIERS", f"🚚 Обновлена карточка · {name}")
    c.arg = key
    await vendor(c)


@action("vendor")
async def vendor(c):
    k = c.arg
    v = require(db.get("vendors", k))
    opts = [("📋 Ассортимент", "catalog:" + k), ("➕ Добавить вручную", "need:" + k)]
    info = f"🚚 {v['name']}\n{v['contact']}\n{v['terms']}\nЗаказы до {v['cutoff']}"
    if c.level >= 2:
        info += f"\nМинимум {v['minimum']} ₽"
        opts += [
            ("🧾 Накладные", "find:" + k),
            ("🛒 Проверить заказ", "review:" + k),
            ("История заказов", "history:" + k),
            ("История цен", "pricelog:" + k),
        ]
    if c.level == 3:
        info += f"\nПолучатель · {v.get('chat') or 'вручную'}"
        opts.extend(
            [("Задать чат поставщика", "bind:" + k), ("Добавить товар", "product:" + k)]
        )
    await c.show(info, opts)


@action(
    "bind",
    3,
    "Числовой ID согласованного чата поставщика. 0 отключает отправку. Перед привязкой проверьте ID.",
)
async def bind(c):
    v = require(db.get("vendors", c.arg))
    target = int(c.text)
    require(
        abs(target) < 2**53
        and (
            target == 0
            or target
            not in {*cfg.CHAT_IDS.values(), cfg.ADMIN_GROUP_CHAT_ID, cfg.BACKUP_CHAT_ID}
        )
    )
    if target:
        try:
            chat = await c.bot.get_chat(target)
        except (TelegramAPIError, OSError, ValueError):
            return await c.show(
                "Чат недоступен. Добавьте бота в группу или попросите поставщика запустить бота."
            )
        await c.show("Получатель · " + str(chat.title or chat.full_name))
    db.put("vendors", c.arg, {**v, "chat": target})
    await vendor(c)


def update_price(vendor, title, unit, price):
    k = f"{vendor}:{title.casefold()}:{unit.casefold()}"
    item = db.get("catalog", k)
    if item and item["price"] != price:
        db.add("prices", **{**item, "time": db.now().isoformat(), "new": price})
    db.put(
        "catalog", k, {"vendor": vendor, "title": title, "unit": unit, "price": price}
    )


@action("product", 3, "Название | единица | цена за единицу в рублях\nТоник | шт | 95")
async def product(c):
    title, unit, price = fields(c.text, 3)
    require(len(title) <= 60 and len(unit) <= 12)
    update_price(c.arg, title, unit, number(price, True))
    await vendor(c)


@action("catalog")
async def catalog(c):
    k, _, page = c.arg.partition(":")
    products = [(key, i) for key, i in db.rows("catalog").items() if i["vendor"] == k]
    opts = []
    for key, i in products:
        label = i["title"] + " · " + i["unit"]
        if c.level >= 2:
            label += f" · {i['price']} ₽"
        opts.append((label, "qty:" + product_id(key)))
    await c.page(
        "Выберите позицию" if opts else "Прайс пока пуст",
        opts,
        "catalog:" + k,
        [("Своя позиция", "need:" + k)],
        int(page or 0),
    )


def product_id(key):
    from uuid import NAMESPACE_URL, uuid5

    return uuid5(NAMESPACE_URL, key).hex


@action("qty", 1, "Введите количество в единицах прайса. Например, 2 или 0,5.")
async def qty(c):
    item = next(
        (v for k, v in db.rows("catalog").items() if product_id(k) == c.arg), None
    )
    require(item)
    await save_need(c, **item, qty=number(c.text))


@action("need", 1, "Название | количество | единица измерения\nЛимон | 2,5 | кг")
async def need(c):
    title, q, unit = fields(c.text, 3)
    require(len(title) <= 60 and len(unit) <= 12)
    await save_need(c, c.arg or "other", title, number(q), unit)


async def save_need(c, vendor, title, qty, unit, price="0"):
    insert_item(c.uid, vendor, title, qty, unit, price)
    v = db.get("vendors", vendor, {"name": "Без поставщика"})
    await c.publish("PURCHASES", f"🛒 {v['name']} · {title} — {qty} {unit}")
    c.arg = ""
    await buy(c)


@action("buy")
async def buy(c):
    vendors = db.rows("vendors")
    items = db.rows("cart")
    opts = [
        ("➕ По поставщику", "vendors"),
        ("➕ Без поставщика", "need"),
        ("📦 Принять поставку", "receive"),
    ]
    if c.level >= 2:
        opts += [("✏️ Изменить список", "edit"), ("📜 Заказы", "history")]
        opts.extend(
            ("Заказ · " + v["name"], "review:" + k)
            for k, v in vendors.items()
            if cart(k)
        )
    await c.show(
        "🛒 Общий список закупок\n"
        + (
            "\n".join(
                f"{vendors.get(i['vendor'], {}).get('name', 'Без поставщика')} · {line(i)}"
                for i in items.values()
            )
            or "Список пуст"
        ),
        opts,
    )


@action("edit", 2)
async def edit(c):
    await c.page(
        "Выберите строку",
        [(line(i), "change:" + k) for k, i in db.rows("cart").items()],
        "edit",
    )


@action(
    "change",
    2,
    "Введите новое количество или 0 для удаления. Чтобы назначить поставщика, укажите количество и название через |.\n3 | Стар Бар",
)
async def change(c):
    i = require(db.get("cart", c.arg))
    q, _, name = c.text.partition("|")
    i["qty"] = number(q.strip(), True)
    if name:
        v = next(
            (
                k
                for k, v in db.rows("vendors").items()
                if v["name"].casefold() == name.strip().casefold()
            ),
            None,
        )
        i["vendor"] = require(v)
        product = db.get(
            "catalog", f"{v}:{i['title'].casefold()}:{i['unit'].casefold()}", {}
        )
        i["price"] = product.get("price", "0")
    if Decimal(i["qty"]) == 0:
        db.remove("cart", c.arg)
    else:
        db.put("cart", c.arg, i)
    await c.publish("PURCHASES", "Изменение заявки · " + line(i))
    await buy(c)


@action("review", 2)
async def review(c):
    v = require(db.get("vendors", c.arg))
    items = cart(c.arg)
    if not items:
        return await c.show("Нет позиций для заказа.")
    body = (
        v["hello"]
        + "\n\n"
        + "\n".join("• " + line(i) for i in items.values())
        + "\n\nПодтвердите, пожалуйста, наличие и доставку. Спасибо!"
    )
    if len(body) > 3900:
        return await c.show("Заказ длиннее одного сообщения. Разделите список.")
    value = total(items.values())
    info = f"{v['name']} · до {v['cutoff']} · {v['terms']}\nСумма по известным ценам {amount(value)} ₽"
    if value < Decimal(v["minimum"]):
        info += f"\n⚠️ Минимум {v['minimum']} ₽"
    if any(not Decimal(i["price"]) for i in items.values()):
        info += "\n⚠️ Есть позиции без цены."
    await c.show(info)
    from uuid import uuid4

    token = uuid4().hex[:12]
    c.session["review"] = {
        "token": token,
        "vendor": c.arg,
        "v": v,
        "items": items,
        "body": body,
    }
    opts = [("✅ Я отправил вручную", "sent:" + token), ("Изменить список", "edit")]
    if v.get("chat"):
        opts.append((f"📤 Отправить в {v['chat']}", "send:" + token))
    if len(body) <= 256:
        await c.m.answer(
            body,
            parse_mode=None,
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="Скопировать", copy_text=CopyTextButton(text=body)
                        )
                    ]
                ]
            ),
        )
    else:
        await c.show(body)
    await c.show("Подтвердите способ отправки", opts)


async def finalize(c, auto):
    d = c.session.get("review", {})
    if (
        d.get("token") != c.arg
        or d["items"] != cart(d["vendor"])
        or db.get("vendors", d["vendor"]) != d["v"]
    ):
        return await c.show("Состав изменился. Проверьте заказ ещё раз.")
    if db.get("orders", c.arg):
        return await c.show("Заказ уже зарегистрирован.")
    v = d["v"]
    if auto:
        require(v.get("chat"))
    order = {
        **d,
        "uid": c.uid,
        "time": db.now().isoformat(),
        "status": "проверить отправку" if auto else "отправлен",
    }
    with db.atomic():
        db.put("orders", c.arg, order)
        for k in d["items"]:
            db.remove("cart", k)
    c.session.pop("review", None)
    if auto:
        try:
            if v["chat"] in {
                cfg.BACKUP_CHAT_ID,
                cfg.ADMIN_GROUP_CHAT_ID,
                *cfg.CHAT_IDS.values(),
            }:
                raise ValueError("Этот чат используется для отчётов")
            await c.bot.send_message(v["chat"], d["body"], parse_mode=None)
        except (TelegramAPIError, OSError, ValueError):
            await c.show(
                "⚠️ Отправка не подтверждена. Проверьте чат и при необходимости отправьте вручную через историю."
            )
        else:
            order["status"] = "отправлен"
            db.put("orders", c.arg, order)
    await c.publish("ORDERS", f"📦 {v['name']} · {order['status']}\n{order['body']}")
    await c.show("Заказ сохранён · " + order["status"], [("История", "history")])


@action("sent", 2)
async def sent(c):
    await finalize(c, False)


@action("send", 2)
async def send(c):
    await finalize(c, True)


@action("history", 2)
async def history(c):
    vendor, _, page = c.arg.partition(":")
    orders = [
        (o["time"][:10] + " · " + o["v"]["name"] + " · " + o["status"], "order:" + k)
        for k, o in db.rows("orders").items()
        if not vendor or o["vendor"] == vendor
    ]
    await c.page("История заказов", orders[::-1], "history:" + vendor, n=int(page or 0))


@action("order", 2)
async def order(c):
    o = require(db.get("orders", c.arg))
    opts = [("Повторить в закупки", "repeat:" + c.arg)]
    if o["status"] == "проверить отправку":
        opts.append(("Отправлено вручную", "confirm:" + c.arg))
    await c.show(o["body"], opts)


@action("confirm", 2)
async def confirm(c):
    o = require(db.get("orders", c.arg))
    require(o["status"] == "проверить отправку")
    db.put("orders", c.arg, {**o, "status": "отправлен"})
    await c.publish("ORDERS", "Отправка подтверждена · " + o["v"]["name"])
    await c.show("Отправка подтверждена.")


@action("repeat", 2)
async def repeat(c):
    o = require(db.get("orders", c.arg))
    with db.atomic():
        for i in o["items"].values():
            insert_item(c.uid, i["vendor"], i["title"], i["qty"], i["unit"], i["price"])
    await c.publish("PURCHASES", "Повтор заказа · " + o["v"]["name"])
    await buy(c)


@action("receive")
async def receive(c):
    items = [
        (o["v"]["name"] + " · " + o["time"][:10], "check:" + k)
        for k, o in db.rows("orders").items()
        if o["status"] == "отправлен"
    ]
    await c.page(
        "Выберите заказ" if items else "Ожидаемых поставок нет", items, "receive"
    )


@action("check")
async def check(c):
    o = require(db.get("orders", c.arg))
    await c.show(
        o["body"],
        [("✅ Всё принято", "full:" + c.arg), ("⚠️ Есть недостача", "partial:" + c.arg)],
    )


@action("full")
async def full(c):
    await accept(c, None)


@action(
    "partial",
    1,
    "Введите фактические количества в порядке строк заказа, через пробел. Например, 3 2 0.",
)
async def partial(c):
    await accept(c, [number(x, True) for x in c.text.split()])


async def accept(c, quantities):
    o = require(db.get("orders", c.arg))
    if o["status"] != "отправлен":
        return await c.show("Этот заказ уже обработан.")
    items = list(o["items"].values())
    quantities = quantities if quantities is not None else [x["qty"] for x in items]
    require(len(quantities) == len(items))
    missing = []
    for i, q in zip(items, quantities):
        diff = Decimal(i["qty"]) - Decimal(q)
        require(diff >= 0)
        if diff:
            missing.append({**i, "qty": str(diff)})
    o.update(
        status="недостача" if missing else "принят",
        missing=missing,
        received=quantities,
        accepted_by=c.uid,
        accepted_at=db.now().isoformat(),
    )
    db.put("orders", c.arg, o)
    text = f"📦 {o['v']['name']} · {o['status']}\n" + "\n".join(
        f"{i['title']} · {q}/{i['qty']} {i['unit']}" for i, q in zip(items, quantities)
    )
    await c.publish("RECEIPTS", text)
    if missing:
        for uid in db.people():
            if db.role(uid) >= 2:
                await direct(
                    c.bot,
                    uid,
                    text,
                    [("Вернуть недостачу в закупки", "requeue:" + c.arg)],
                )
    await c.show(text, [("Добавить накладную", "invoice:" + c.arg)])


@action("requeue", 2)
async def requeue(c):
    o = require(db.get("orders", c.arg))
    if o.get("queued") or not o.get("missing"):
        return await c.show("Недостача уже обработана.")
    with db.atomic():
        for i in o["missing"]:
            insert_item(c.uid, i["vendor"], i["title"], i["qty"], i["unit"], i["price"])
        db.put("orders", c.arg, {**o, "queued": True})
    await c.publish("PURCHASES", "Недостача возвращена в заказ · " + o["v"]["name"])
    await buy(c)


@action(
    "invoice",
    1,
    "Номер | дата | сумма в рублях | что приехало | расхождения или нет\nА-42 | 23.12.2026 | 7800 | Тоник | нет",
)
async def invoice(c):
    from bot.handlers.prompts import send_invoices_prompt

    num, date, value, product, note = fields(c.text, 5)
    datetime.strptime(date, "%d.%m.%Y")
    value = number(value, True)
    order = db.get("orders", c.arg)
    v = order["v"] if order else require(db.get("vendors", c.arg))
    inv = {
        "number": num,
        "date": date,
        "amount": value,
        "product": product,
        "supplier": v["name"],
        "order": c.arg if order else "",
        "difference": note,
        "details": f"№ {num} · {value} ₽\nРасхождения · {note}",
    }
    c.session.update(flow="invoices_photos", invoices=inv, invoice_photos=[])
    await send_invoices_prompt(c.m, c.session)


@action("invoicelist")
async def invoicelist(c):
    opts = [("🔎 Найти накладную", "find")] if c.level >= 2 else []
    await c.page(
        "🧾 Выберите поставщика",
        [(v["name"], "invoice:" + k) for k, v in db.rows("vendors").items()],
        "invoicelist",
        opts,
    )


@action(
    "find",
    2,
    "Введите номер, дату, сумму или название поставщика. Для последних записей введите *",
)
async def find(c):
    name = db.get("vendors", c.arg, {}).get("name")
    opts = []
    for key, r in reversed(db.rows("reports").items()):
        if r["action"] != "invoices":
            continue
        x = r["data"]["invoices"]
        if name and x["supplier"] != name:
            continue
        if c.text == "*" or c.text.casefold() in " ".join(x.values()).casefold():
            opts.append(
                (
                    f"{x['date']} · {x['supplier']} · № {x.get('number', '—')} · {x.get('amount', '—')} ₽",
                    "viewinvoice:" + key,
                )
            )
        if len(opts) == 15:
            break
    await c.show("Последние совпадения (до 15)" if opts else "Не найдено", opts)


@action("viewinvoice", 2)
async def viewinvoice(c):
    r = require(db.get("reports", c.arg))
    require(r["action"] == "invoices")
    x = r["data"]["invoices"]
    await c.show(
        f"{x['supplier']} · {x['date']}\n{x['product']}\n{x.get('details', '')}\nПринял · {r['uid']}"
    )
    for fid in r["data"]["invoice_photos"]:
        await c.bot.send_photo(c.uid, fid)


@action("manualinvoice")
async def manualinvoice(c):
    from bot.handlers.prompts import send_invoices_prompt

    c.session.update(flow="invoices_product", invoices={}, invoice_photos=[])
    await send_invoices_prompt(c.m, c.session)


@action("pricelog", 2)
async def pricelog(c):
    name = db.get("vendors", c.arg)["name"]
    items = [
        f"{p['time'][:10]} · {p['title']} · {p['price']} → {p['new']} ₽/{p['unit']}"
        for p in db.rows("prices").values()
        if p["vendor"] == c.arg
    ]
    await c.show(
        "Изменения цен · "
        + name
        + "\n"
        + ("\n".join(items[-50:]) or "Пока нет изменений.")
    )
