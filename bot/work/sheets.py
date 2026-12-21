"""Small, bounded XLSX imports. Changes are staged per manager before application."""

import asyncio
from datetime import datetime, time
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

from aiogram.types import BufferedInputFile
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from bot import db
from bot.work.purchases import number, update_price
from bot.work.schedule import parse, validate
from bot.work.ui import action, direct, require

HEADERS = {
    "shifts": ["Telegram ID", "Дата", "Начало", "Конец", "Роль на смене"],
    "catalog": ["Поставщик", "Позиция", "Единица", "Цена, ₽"],
}


def excel(kind, rows, reference):
    wb = Workbook()
    tab = wb.active
    tab.title = "График" if kind == "shifts" else "Прайс"
    tab.append(HEADERS[kind])
    for row in rows:
        tab.append(row)
    guide = wb.create_sheet("Справка")
    guide.append(["Telegram ID", "Сотрудник"] if kind == "shifts" else ["Поставщики"])
    for row in reference:
        guide.append(row)
    for ws in wb:
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        ws.sheet_view.showGridLines = False
        for row in ws:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                cell.number_format = "@"
                if cell.row == 1:
                    cell.fill = PatternFill("solid", fgColor="145459")
                    cell.font = Font(color="FFFFFF", bold=True)
                elif cell.row % 2 == 0:
                    cell.fill = PatternFill("solid", fgColor="E9F5F1")
        for idx, w in enumerate([26, 38, 19, 18, 24][: ws.max_column], 1):
            ws.column_dimensions[get_column_letter(idx)].width = w
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def cell_text(v):
    if isinstance(v, datetime):
        return v.strftime("%d.%m.%Y")
    if isinstance(v, time):
        return v.strftime("%H:%M")
    return str(v or (0 if v == 0 else "")).strip()


def read_excel(kind, raw):
    with ZipFile(BytesIO(raw)) as z:
        require(
            sum(x.file_size for x in z.infolist()) < 12_000_000
            and len(z.infolist()) < 200
        )
    book = load_workbook(BytesIO(raw), read_only=True, keep_links=False)
    try:
        tab = book.worksheets[0]
        require((tab.max_column or 0) <= 12 and (tab.max_row or 0) <= 1500)
        rows = tab.iter_rows(max_col=len(HEADERS[kind]), max_row=1500)
        require([cell.value for cell in next(rows)] == HEADERS[kind])
        result = []
        for idx, row in enumerate(rows, 2):
            require(all(cell.data_type != "f" for cell in row))
            vals = [cell_text(x.value) for x in row]
            if any(vals):
                result.append((idx, vals))
        return require(result)
    finally:
        book.close()


@action("shiftfile", 3)
async def shiftfile(c):
    rows = [
        [
            str(s["uid"]),
            datetime.fromisoformat(s["start"]).strftime("%d.%m.%Y"),
            s["start"][11:],
            s["end"][11:],
            s["duty"],
        ]
        for s in db.rows("shifts").values()
    ]
    data = excel("shifts", rows, [(str(k), v) for k, v in db.people().items()])
    await c.m.answer_document(
        BufferedInputFile(data, filename="grafik.xlsx"),
        caption="Дата ДД.ММ.ГГГГ, время ЧЧ:ММ. Роль — открытие, закрытие, оба или смена. Один выход на сотрудника в день. ID на втором листе.",
    )


@action("pricefile", 3)
async def pricefile(c):
    vendors = db.rows("vendors")
    rows = [
        [vendors[p["vendor"]]["name"], p["title"], p["unit"], p["price"]]
        for p in db.rows("catalog").values()
    ]
    data = excel("catalog", rows, [(v["name"],) for v in vendors.values()])
    await c.m.answer_document(
        BufferedInputFile(data, filename="price.xlsx"),
        caption="Названия поставщиков на втором листе. Цена в рублях без символа валюты.",
    )


@action("importshifts", 3, "Отправьте заполненный шаблон графика XLSX до 2 МБ.")
async def importshifts(c):
    await stage(c, "shifts")


@action("prices", 3, "Отправьте заполненный шаблон прайса XLSX до 2 МБ.")
async def prices(c):
    await stage(c, "catalog")


def build(kind, rows):
    data = db.rows(kind)
    vendors = {v["name"].casefold(): k for k, v in db.rows("vendors").items()}
    keys = (
        {(s["uid"], s["start"][:10]): k for k, s in data.items()}
        if kind == "shifts"
        else {}
    )
    changes = {}
    details = []
    for idx, vals in rows:
        try:
            if kind == "shifts":
                s = parse(*vals)
                key = keys.get(
                    (s["uid"], s["start"][:10]), f"{s['uid']}-{s['start'][:10]}"
                )
                require(key not in changes)
                changes[key] = s
            else:
                name, title, unit, price = vals
                require(0 < len(title) <= 60 and 0 < len(unit) <= 12)
                v = vendors[name.casefold()]
                key = f"{v}:{title.casefold()}:{unit.casefold()}"
                require(key not in changes)
                changes[key] = {
                    "vendor": v,
                    "title": title,
                    "unit": unit,
                    "price": number(price, True),
                }
                if key in data and data[key]["price"] != changes[key]["price"]:
                    details.append(f"{title} · {data[key]['price']} → {price} ₽")
        except (ValueError, KeyError, OverflowError):
            raise ValueError(f"Ошибка в строке {idx}. Проверьте ID, значения и дубли.")
    if kind == "shifts":
        try:
            validate({**data, **changes})
        except ValueError:
            raise ValueError("Есть пересечение смен одного сотрудника.")
    return {
        k: v
        for k, v in changes.items()
        if not all(data.get(k, {}).get(field) == value for field, value in v.items())
    }, details


async def stage(c, kind):
    doc = c.m.document
    require(
        doc
        and (doc.file_name or "").lower().endswith(".xlsx")
        and (doc.file_size or 0) <= 2_000_000
    )
    buf = BytesIO()
    await c.bot.download(doc, destination=buf)
    try:
        rows = await asyncio.to_thread(read_excel, kind, buf.getvalue())
    except Exception as exc:
        raise ValueError("Не удалось прочитать Excel") from exc
    try:
        changes, details = build(kind, rows)
    except ValueError as exc:
        return await c.show(str(exc) + " Загрузите файл заново.")
    if not changes:
        return await c.show("Изменений нет.")
    token = uuid4().hex[:12]
    c.session["staged"] = {
        "kind": kind,
        "rows": rows,
        "token": token,
        "before": db.rows(kind),
    }
    await c.show(
        f"Будет добавлено или обновлено строк — {len(changes)}. Пропущенные строки сохранятся.\n"
        + "\n".join(details[:30]),
        [("Применить", "apply:" + token), ("Отменить", "discard:" + token)],
    )


@action("discard", 3)
async def discard(c):
    require(c.session.get("staged", {}).get("token") == c.arg)
    c.session.pop("staged")
    await c.show("Импорт отменён.")


@action("apply", 3)
async def apply(c):
    staged = require(c.session.get("staged"))
    require(staged["token"] == c.arg)
    kind = staged["kind"]
    require(db.rows(kind) == staged["before"])
    changes, _ = build(kind, staged["rows"])
    with db.atomic():
        for key, row in changes.items():
            if kind == "shifts":
                db.put(kind, key, row)
            else:
                update_price(**row)
    c.session.pop("staged")
    text = (
        "Обновлён график" if kind == "shifts" else "Обновлён прайс"
    ) + f" · {len(changes)} строк"
    await c.show(text)
    await c.publish("SCHEDULE" if kind == "shifts" else "SUPPLIERS", text)
    if kind == "shifts":
        for uid in {s["uid"] for s in changes.values()}:
            await direct(c.bot, uid, "📅 Ваш график обновлён.", [("Мои смены", "mine")])
