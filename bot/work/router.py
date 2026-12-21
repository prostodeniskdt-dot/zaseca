import logging
from datetime import datetime

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command

from bot import backups, db
from bot import config as cfg
from bot.handlers.constants import MENU_BUTTONS
from bot.work import board, purchases, schedule, sheets  # noqa: F401
from bot.work.ui import HOME, ROLES, Screen, action, report, require

router = Router()
log = logging.getLogger(__name__)


@router.message(F.text.in_(set(HOME)))
async def home(message, level, session):
    await Screen(message, message.from_user.id, level, session).dispatch(
        HOME[message.text]
    )


@router.callback_query(F.data.startswith("w:"))
async def click(callback, level, session):
    await callback.answer()
    if callback.message:
        await Screen(callback.message, callback.from_user.id, level, session).dispatch(
            callback.data[2:]
        )


@router.message(Command("backup", "routes", "role", "summary", "profile"))
async def shortcut(message, level, session):
    name, _, args = (message.text or message.caption or "")[1:].partition(" ")
    await Screen(
        message, message.from_user.id, level, session, text=args or None
    ).dispatch(name.split("@")[0])


def has_form(message, session):
    return bool(
        session.get("form")
        and message.text not in MENU_BUTTONS
        and not (message.text or "").startswith("/")
    )


@router.message(has_form)
async def answer_form(message, level, session):
    await Screen(
        message,
        message.from_user.id,
        level,
        session,
        text=(message.text or message.caption or "").strip(),
    ).dispatch(session["form"])


@action("profile")
async def profile(c):
    opts = [("Мои смены", "mine"), ("Мои задачи", "tasks")]
    if c.level == 3:
        opts += [
            ("👥 Сотрудники и роли", "staff"),
            ("📊 Сводка", "summary"),
            ("📡 Группы", "routes"),
            ("🔐 Создать копию", "backup"),
        ]
    await c.show(f"{c.name} · {c.uid}\n{ROLES[c.level]}", opts)


@action("staff", 3)
async def staff(c):
    await c.show(
        "Команда\n/staff_remove ID — убрать из списка\n\n"
        + "\n".join(
            f"{name} · {i} · {ROLES[db.role(i)]}" for i, name in db.people().items()
        ),
        [("Добавить или изменить роль", "role")],
    )


@action(
    "role",
    3,
    "Введите числовой Telegram ID и роль через пробел.\nНапример, 123456 senior или 123456 bar",
)
async def role(c):
    key, role = c.text.split()
    uid = int(key)
    require(0 < uid < 2**53 and role in ("senior", "bar"))
    if uid in cfg.ADMIN_USER_IDS | cfg.SENIOR_USER_IDS | cfg.BARTENDER_USER_IDS:
        return await c.show("Этот ID задан в переменных Timeweb. Измените роль там.")
    users = db.staff()
    users = [u for u in users if str(u.get("user_id")) != str(uid)]
    users.append({"user_id": uid, "role": role})
    db.put("settings", "staff", users)
    await staff(c)


@action("routes", 3)
async def routes(c):
    lines = []
    for k, title in cfg.ROUTES.items():
        if k == "SUMMARY" and not cfg.GROUP_SUMMARY:
            lines.append("Сводка · личные сообщения")
            continue
        thread = cfg.THREADS[k]
        lines.append(
            f"{title} · {cfg.CHAT_IDS[k]}" + (f" · тема {thread}" if thread else "")
        )
    lines.append(f"Копии · {cfg.BACKUP_CHAT_ID or 'отключены'}")
    if backups.last_success:
        last = datetime.fromtimestamp(backups.last_success, db.TZ)
        lines.append(f"Последняя копия · {last:%d.%m %H:%M} МСК")
    if backups.last_error:
        lines.append("⚠️ Последняя попытка не удалась.")
    await c.show(
        "\n".join(lines), [("Проверить отправку во все группы отчётов", "probe")]
    )


@action("probe", 3)
async def probe(c):
    errors = []
    active = [k for k in cfg.ROUTES if k != "SUMMARY" or cfg.GROUP_SUMMARY]
    for chat, topic in dict.fromkeys((cfg.CHAT_IDS[k], cfg.THREADS[k]) for k in active):
        routes = [
            k for k in active if (cfg.CHAT_IDS[k], cfg.THREADS[k]) == (chat, topic)
        ]
        titles = ", ".join(cfg.ROUTES[k] for k in routes)
        try:
            await report(c.bot, routes[0], "✅ Тест «Засеки» · " + titles)
        except (TelegramAPIError, OSError):
            errors.append(titles)
    await c.show(
        "Нет доставки\n" + "\n".join(errors)
        if errors
        else "Тестовые сообщения доставлены."
    )


@action("backup", 3)
async def backup(c):
    if not cfg.BACKUP_CHAT_ID:
        return await c.show("Копии отключены. Задайте BACKUP_CHAT_ID и BACKUP_KEY.")
    try:
        await backups.send(c.bot)
    except Exception:
        log.exception("Ошибка резервирования")
        return await c.show(
            "Ошибка копирования. Проверьте права на отправку файлов и закрепление."
        )
    await c.show("🔐 Зашифрованная копия закреплена в закрытой группе.")
