from __future__ import annotations

import html
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from aiogram import Router
from aiogram.filters import BaseFilter, Command
from aiogram.types import Message

from bot import config, db
from bot.config import DATA_DIR, TTK_SEED_PATH
from bot.storage import ensure_data_dir
from bot.ttk_data import import_ttk_from_path, load_ttk_store

router = Router()
logger = logging.getLogger(__name__)


class IsBotAdmin(BaseFilter):
    async def __call__(self, message: Message) -> bool:
        from bot.config import ADMIN_USER_IDS

        u = message.from_user
        return u is not None and u.id in ADMIN_USER_IDS


async def _load_users_raw() -> dict[str, Any]:
    return {"users": db.staff()}


async def save_allowed_users(users):
    db.put("settings", "staff", users)


def _uname_key(s: str) -> str:
    return s.lstrip("@").strip().lower()


@router.message(Command("staff_list"), IsBotAdmin())
async def staff_list(message: Message) -> None:
    try:
        data = await _load_users_raw()
    except Exception:
        logger.exception("staff_list read failed")
        await message.answer("Не удалось прочитать список 😕")
        return
    users = data.get("users") or []
    if not users:
        await message.answer("Список пуст 📋")
        return
    lines = []
    for e in users:
        uid = e.get("user_id")
        un = e.get("username")
        nm = e.get("name") or ""
        parts = ["старший" if e.get("role") == "senior" else "бармен"]
        if uid is not None:
            parts.append(f"id:<code>{uid}</code>")
        if un:
            parts.append(f"@{html.escape(str(un).lstrip('@'))}")
        if nm:
            parts.append(html.escape(str(nm)))
        lines.append(
            " — ".join(parts)
            if parts
            else html.escape(json.dumps(e, ensure_ascii=False))
        )
    await message.answer("👥 <b>Whitelist</b>\n" + "\n".join(lines), parse_mode="HTML")


@router.message(Command("staff_add"), IsBotAdmin())
async def staff_add(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else ""
    if not arg:
        await message.answer(
            "Использование: <code>/staff_add 123456789</code> или "
            "<code>/staff_add @username</code> или оба через пробел 📌",
            parse_mode="HTML",
        )
        return
    tokens = arg.split()
    new_uid: int | None = None
    new_username: str | None = None
    for t in tokens:
        tn = t.strip()
        if tn.startswith("@"):
            new_username = tn[1:]
        elif tn.lstrip("-").isdigit():
            new_uid = int(tn)
        elif not tn.lstrip("-").isdigit():
            new_username = tn
    if new_uid is not None and not 0 < new_uid < 2**53:
        return await message.answer("Укажите положительный Telegram ID сотрудника.")
    if new_uid is None and not new_username:
        await message.answer("Укажите числовой user_id или @username ⚠️")
        return
    try:
        data = await _load_users_raw()
    except Exception:
        logger.exception("staff_add read failed")
        await message.answer("Не удалось прочитать файл 😕")
        return
    users: list[dict[str, Any]] = list(data.get("users") or [])
    entry: dict[str, Any] = {}
    if new_uid is not None:
        entry["user_id"] = new_uid
    if new_username:
        entry["username"] = new_username

    def _match(existing: dict[str, Any]) -> bool:
        ex_uid = existing.get("user_id")
        ex_un = existing.get("username")
        if new_uid is not None and ex_uid is not None and int(ex_uid) == int(new_uid):
            return True
        if new_username and ex_un:
            return _uname_key(str(ex_un)) == _uname_key(new_username)
        return False

    if any(_match(x) for x in users):
        await message.answer("Такая запись уже есть ✅")
        return
    users.append(entry)
    try:
        await save_allowed_users(users)
    except Exception:
        logger.exception("staff_add save failed")
        await message.answer("Не удалось записать файл 😕")
        return
    await message.answer(
        f"Добавлено: <code>{html.escape(json.dumps(entry, ensure_ascii=False))}</code>",
        parse_mode="HTML",
    )


@router.message(Command("staff_remove"), IsBotAdmin())
async def staff_remove(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else ""
    if not arg:
        await message.answer(
            "Использование: <code>/staff_remove 123456789</code> или <code>/staff_remove @nick</code> 🗑️",
            parse_mode="HTML",
        )
        return
    targ = arg.split()[0]
    try:
        data = await _load_users_raw()
    except Exception:
        logger.exception("staff_remove read failed")
        await message.answer("Не удалось прочитать файл 😕")
        return
    users = list(data.get("users") or [])
    if targ.startswith("@"):
        key = _uname_key(targ)
        users_new = [
            x
            for x in users
            if not (x.get("username") and _uname_key(str(x.get("username"))) == key)
        ]
    elif targ.removeprefix("-").isdigit():
        rid = int(targ)
        if (
            rid
            in config.ADMIN_USER_IDS
            | config.SENIOR_USER_IDS
            | config.BARTENDER_USER_IDS
        ):
            return await message.answer(
                "Доступ этого сотрудника задан в переменных Timeweb. Уберите его ID там."
            )
        users_new = [
            x
            for x in users
            if not (x.get("user_id") is not None and int(x["user_id"]) == rid)
        ]
    else:
        await message.answer("Нужен @username или числовой id ⚠️")
        return
    if len(users_new) == len(users):
        await message.answer("Такого в списке не нашлось 🤷")
        return
    try:
        await save_allowed_users(users_new)
    except Exception:
        logger.exception("staff_remove save failed")
        await message.answer("Не удалось записать файл 😕")
        return
    await message.answer("Запись удалена ✅")


@router.message(Command("admin_import_ttk"), IsBotAdmin())
async def admin_import_ttk(message: Message) -> None:
    doc = message.document
    if doc is not None:
        suffix = (doc.file_name or "").lower()
        if not suffix.endswith(".json"):
            await message.answer("Нужен файл .json с полями categories и items 📎")
            return
        try:
            ensure_data_dir()
            with TemporaryDirectory(dir=DATA_DIR) as tmp:
                import_path = Path(tmp) / "ttk.json"
                await message.bot.download(doc, destination=import_path)
                stats, name = await import_ttk_from_path(import_path)
        except Exception:
            logger.exception("admin_import_ttk document failed")
            await message.answer("Не удалось импортировать JSON 😕")
            return
        await message.answer(_format_ttk_import_result(stats, name))
        return

    if not TTK_SEED_PATH.is_file():
        await message.answer(
            "Отправьте файл JSON с массивами categories и items. В подписи укажите /admin_import_ttk 📎",
        )
        return
    try:
        stats, name = await import_ttk_from_path(TTK_SEED_PATH)
    except Exception:
        logger.exception("admin_import_ttk seed failed")
        await message.answer("Не удалось импортировать из seed 😕")
        return
    await message.answer(_format_ttk_import_result(stats, name))


def _format_ttk_import_result(stats: Any, filename: str) -> str:
    empty = len(stats.empty_ingredients)
    return (
        "✅ ТТК обновлены\n"
        f"Файл: {html.escape(filename)}\n"
        f"Категорий создано: {stats.categories_created}\n"
        f"Категорий обновлено: {stats.categories_updated}\n"
        f"Позиций создано: {stats.items_created}\n"
        f"Позиций обновлено: {stats.items_updated}\n"
        f"Старых скрыто: {stats.items_archived}\n"
        f"Пустых составов: {empty}"
    )


@router.message(Command("ttk_check"), IsBotAdmin())
async def ttk_check(message: Message) -> None:
    store = await load_ttk_store()
    source_meta = store.meta.get("source")
    if isinstance(source_meta, dict):
        source = (
            source_meta.get("file")
            or source_meta.get("file_name")
            or source_meta.get("role")
        )
    else:
        source = store.meta.get("import_source") or source_meta
    all_categories = store.meta.get("all_categories") or store.categories
    lines = [
        "📋 <b>Проверка ТТК</b>",
        "",
        f"Источник: {html.escape(str(source or 'не указан'))}",
        f"Дата обновления: {html.escape(str(store.meta.get('updated_at') or 'не указана'))}",
        f"Активных карточек: {len(store.active_items)}",
        f"Разделов в меню: {len(store.categories)}",
        "",
    ]
    errors = 0
    empty_sections: list[str] = []
    for cat in all_categories:
        cat_id = str(cat.get("id") or "")
        count = len(store.items_in_category(cat_id))
        expected = int(cat.get("items_count") or cat.get("item_count") or 0)
        title = html.escape(str(cat.get("title") or cat_id))
        lines.append(
            f"{title} — {count}" + (f" (ожид. {expected})" if expected else "")
        )
        if expected and count != expected:
            errors += 1
        if count == 0:
            empty_sections.append(title)

    empty_ings = [
        str(item.get("title") or item.get("id"))
        for item in store.active_items
        if not item.get("ingredients")
    ]
    from collections import Counter

    title_counts = Counter(
        str(item.get("title") or "").strip().lower()
        for item in store.active_items
        if item.get("title")
    )
    dupes = [title for title, cnt in title_counts.items() if cnt > 1]
    long_cards = 0
    try:
        from bot.renderers.ttk_renderer import ttk_card_is_long

        long_cards = sum(1 for item in store.active_items if ttk_card_is_long(item))
    except Exception:
        logger.exception("ttk_check long cards failed")

    lines.extend(
        [
            "",
            f"Пустые разделы: {', '.join(empty_sections) if empty_sections else 'нет'}",
            f"Без ингредиентов: {len(empty_ings)}",
            f"Дубли названий: {len(dupes)}",
            f"Длинные карточки: {long_cards}",
            f"Старые скрытые позиции: {store.archived_count}",
            f"Ошибки сверки разделов: {errors}",
        ]
    )
    await message.answer("\n".join(lines), parse_mode="HTML")
