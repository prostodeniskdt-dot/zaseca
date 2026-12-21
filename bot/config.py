import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent


def _parse_int(name: str, *, default: int | None = None) -> int:
    """Читает целое из env. Если переменной нет — использует default (для деплоя без лишних секретов)."""
    raw = os.getenv(name, "").strip()
    if not raw:
        if default is None:
            raise RuntimeError(f"Переменная окружения {name} не задана")
        return default
    return int(raw)


def _parse_float(name: str, *, default: float | None = None) -> float:
    raw = os.getenv(name, "").strip().replace(",", ".")
    if not raw:
        if default is None:
            raise RuntimeError(f"Переменная окружения {name} не задана")
        return default
    return float(raw)


def _parse_bool(name: str, *, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "y", "on"}


def _parse_admin_group_chat_id() -> int:
    """ID группы/супергруппы для Bot API — всегда отрицательный. Частая ошибка: вставить число без минуса."""
    raw = os.getenv("ADMIN_GROUP_CHAT_ID", "").strip()
    if not raw:
        raise RuntimeError("Переменная окружения ADMIN_GROUP_CHAT_ID не задана")
    val = int(raw)
    if not val:
        raise RuntimeError("Укажите Telegram ID группы в ADMIN_GROUP_CHAT_ID")
    if val > 0:
        val = -val
    return val


BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN не задан")

ADMIN_GROUP_CHAT_ID = _parse_admin_group_chat_id()


def _thread_id(name: str, default: int | None = None) -> int | None:
    """Без номера темы сообщения отправляются в общий чат группы."""
    if not os.getenv(name, "").strip():
        return default
    value = _parse_int(name)
    if value <= 0:
        raise RuntimeError(f"{name} должен быть положительным номером темы")
    return value


# Сетевые настройки для Telegram API (чтобы переживать нестабильную сеть на хостинге).
TELEGRAM_CONNECT_TIMEOUT_S = _parse_float("TELEGRAM_CONNECT_TIMEOUT_S", default=30.0)
TELEGRAM_REQUEST_TIMEOUT_S = _parse_float("TELEGRAM_REQUEST_TIMEOUT_S", default=120.0)
TELEGRAM_POOL_LIMIT = _parse_int("TELEGRAM_POOL_LIMIT", default=20)
# Необязательно: HTTP/SOCKS5-прокси до api.telegram.org, если хостинг блокирует Telegram.
# Пример: http://user:pass@host:8080  или  socks5://host:1080
TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY", "").strip() or None

# Настройки FastAPI webhook.
APP_HOST = os.getenv("APP_HOST", "0.0.0.0").strip() or "0.0.0.0"
APP_PORT = _parse_int("PORT", default=8000)
WEBHOOK_PATH = (
    os.getenv("WEBHOOK_PATH", "/telegram/webhook").strip() or "/telegram/webhook"
)
if not WEBHOOK_PATH.startswith("/"):
    WEBHOOK_PATH = "/" + WEBHOOK_PATH

WEBHOOK_BASE_URL = os.getenv("WEBHOOK_BASE_URL", "").strip().rstrip("/")
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").strip()
if not WEBHOOK_URL and WEBHOOK_BASE_URL:
    WEBHOOK_URL = f"{WEBHOOK_BASE_URL}{WEBHOOK_PATH}"
WEBHOOK_SECRET_TOKEN = os.getenv("WEBHOOK_SECRET_TOKEN", "").strip() or None
WEBHOOK_DROP_PENDING_UPDATES = _parse_bool(
    "WEBHOOK_DROP_PENDING_UPDATES", default=False
)
DELETE_WEBHOOK_ON_SHUTDOWN = _parse_bool("DELETE_WEBHOOK_ON_SHUTDOWN", default=False)
WEBHOOK_MAX_CONNECTIONS = _parse_int("WEBHOOK_MAX_CONNECTIONS", default=40)
WEBHOOK_WATCHDOG_INTERVAL_S = _parse_float("WEBHOOK_WATCHDOG_INTERVAL_S", default=120.0)

# Режим получения обновлений:
# - webhook — только входящий POST от Telegram (как у «рабочего» бота на Timeweb)
# - polling — long polling (бот сам забирает обновления; надёжнее, если webhook не доставляет)
# - auto — webhook 2 мин, если POST не приходят → polling
_bot_update_mode = os.getenv("BOT_UPDATE_MODE", "polling").strip().lower()
USE_POLLING = _bot_update_mode in ("polling", "poll", "long_polling")
USE_WEBHOOK = _bot_update_mode in ("webhook", "hook")
USE_AUTO_UPDATE_MODE = not USE_POLLING and not USE_WEBHOOK
if USE_WEBHOOK and not WEBHOOK_URL:
    raise RuntimeError("Укажите WEBHOOK_BASE_URL или WEBHOOK_URL")
if not USE_POLLING and WEBHOOK_URL and not WEBHOOK_SECRET_TOKEN:
    raise RuntimeError("Для webhook задайте WEBHOOK_SECRET_TOKEN")

POLLING_TIMEOUT_S = _parse_int("POLLING_TIMEOUT_S", default=30)
# Сколько обновлений обрабатывать параллельно (на Timeweb — 1, иначе очередь забивает API).
UPDATE_CONCURRENCY = _parse_int("UPDATE_CONCURRENCY", default=1)
# Сколько ждать первый POST webhook в режиме auto перед переключением на polling.
WEBHOOK_DELIVERY_CHECK_S = _parse_float("WEBHOOK_DELIVERY_CHECK_S", default=120.0)

_data_dir = os.getenv("DATA_DIR", "").strip()
if _data_dir:
    DATA_DIR = Path(_data_dir).resolve()
else:
    DATA_DIR = (ROOT / "data").resolve()

ALLOWED_USERS_PATH = DATA_DIR / "allowed_users.json"
SESSIONS_PATH = DATA_DIR / "sessions.json"


REMINDER_TIMEZONE = "Europe/Moscow"

# Список user_id админов (команды whitelist). Через запятую.
_admin_ids_raw = os.getenv("ADMIN_USER_IDS", "").strip()
ADMIN_USER_IDS = frozenset(int(p) for p in _admin_ids_raw.split(",") if p.strip())
if not ADMIN_USER_IDS or min(ADMIN_USER_IDS) <= 0:
    raise RuntimeError(
        "Укажите положительные Telegram ID администраторов в ADMIN_USER_IDS"
    )

# ТТК: JSON с техкартами.
TTK_SEED_PATH = ROOT / "ttk_seed_data.json"
_ttk = os.getenv("TTK_PATH", "").strip()
if _ttk:
    TTK_PATH = Path(_ttk).resolve()
else:
    TTK_PATH = (DATA_DIR / "ttk.json").resolve()
TTK_PAGE_SIZE = _parse_int("TTK_PAGE_SIZE", default=10)

# Файл состояния напоминаний смены (в DATA_DIR).
SHIFT_REMINDERS_PATH = DATA_DIR / "shift_reminders.json"

# Интервал фонового цикла напоминаний, сек.
REMINDER_LOOP_INTERVAL_S = _parse_float("REMINDER_LOOP_INTERVAL_S", default=55.0)

DB_PATH = DATA_DIR / "zaseki.sqlite3"
BACKUP_CHAT_ID = _parse_int("BACKUP_CHAT_ID", default=0)
BACKUP_KEY = os.getenv("BACKUP_KEY", "").strip()
BACKUP_INTERVAL = max(60, _parse_int("BACKUP_INTERVAL_S", default=300))
SENIOR_USER_IDS = frozenset(
    int(x) for x in os.getenv("SENIOR_USER_IDS", "").split(",") if x.strip()
)
BARTENDER_USER_IDS = frozenset(
    int(x) for x in os.getenv("BARTENDER_USER_IDS", "").split(",") if x.strip()
)

ROUTES = {
    "OPENING": "Открытие",
    "CLOSING": "Закрытие",
    "LINE": "Лайн-чек",
    "INVOICES": "Накладные",
    "MOVE": "Перемещения",
    "WRITE_OFF": "Списания",
    "GOLIST": "Гоу-лист",
    "STOP": "Стоп-лист",
    "PURCHASES": "Закупки",
    "ORDERS": "Заказы",
    "RECEIPTS": "Приёмка",
    "SUPPLIERS": "Поставщики",
    "SCHEDULE": "График",
    "TASKS": "Задачи",
    "ISSUES": "Поломки",
    "HANDOVER": "Передача смены",
    "PREP": "Заготовки",
    "SUMMARY": "Сводка",
}
CHAT_IDS = {k: _parse_int(k + "_CHAT_ID", default=ADMIN_GROUP_CHAT_ID) for k in ROUTES}
THREADS = {k: _thread_id("THREAD_" + k) for k in ROUTES}
if CHAT_IDS["GOLIST"] == CHAT_IDS["LINE"] and not THREADS["GOLIST"]:
    THREADS["GOLIST"] = THREADS["LINE"]
if any(x >= 0 for x in CHAT_IDS.values()):
    raise RuntimeError("Укажите отрицательные ID групп для отчётов")
if BACKUP_CHAT_ID and (
    BACKUP_CHAT_ID >= 0 or BACKUP_CHAT_ID in {*CHAT_IDS.values(), ADMIN_GROUP_CHAT_ID}
):
    raise RuntimeError("BACKUP_CHAT_ID должен быть ID отдельной закрытой группы")
if (BACKUP_CHAT_ID or BACKUP_KEY) and (
    not BACKUP_CHAT_ID or len(BACKUP_KEY) != 64 or len(bytes.fromhex(BACKUP_KEY)) != 32
):
    raise RuntimeError("Задайте BACKUP_CHAT_ID и BACKUP_KEY из 64 hex-символов")
GROUP_SUMMARY = bool(os.getenv("SUMMARY_CHAT_ID", "").strip())


if (
    SENIOR_USER_IDS & BARTENDER_USER_IDS
    or ADMIN_USER_IDS & (SENIOR_USER_IDS | BARTENDER_USER_IDS)
    or any(
        not 0 < x < 2**53 for x in ADMIN_USER_IDS | SENIOR_USER_IDS | BARTENDER_USER_IDS
    )
):
    raise RuntimeError("Укажите для каждого личного Telegram ID ровно одну роль")
