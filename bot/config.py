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


THREAD_OPENING = _thread_id("THREAD_OPENING")
THREAD_CLOSING = _thread_id("THREAD_CLOSING")
THREAD_LINE = _thread_id("THREAD_LINE")
THREAD_INVOICES = _thread_id("THREAD_INVOICES")
THREAD_MOVE = _thread_id("THREAD_MOVE")
THREAD_WRITE_OFF = _thread_id("THREAD_WRITE_OFF")
THREAD_GOLIST = _thread_id("THREAD_GOLIST", default=THREAD_LINE)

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
WEBHOOK_PATH = os.getenv("WEBHOOK_PATH", "/telegram/webhook").strip() or "/telegram/webhook"
if not WEBHOOK_PATH.startswith("/"):
    WEBHOOK_PATH = "/" + WEBHOOK_PATH

WEBHOOK_BASE_URL = os.getenv("WEBHOOK_BASE_URL", "").strip().rstrip("/")
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").strip()
if not WEBHOOK_URL and WEBHOOK_BASE_URL:
    WEBHOOK_URL = f"{WEBHOOK_BASE_URL}{WEBHOOK_PATH}"
WEBHOOK_SECRET_TOKEN = os.getenv("WEBHOOK_SECRET_TOKEN", "").strip() or None
WEBHOOK_DROP_PENDING_UPDATES = _parse_bool("WEBHOOK_DROP_PENDING_UPDATES", default=False)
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

# Как часто сбрасывать sessions.json на диск (debounce).
SESSIONS_FLUSH_DELAY_S = _parse_float("SESSIONS_FLUSH_DELAY_S", default=1.0)

_data_dir = os.getenv("DATA_DIR", "").strip()
if _data_dir:
    DATA_DIR = Path(_data_dir).resolve()
else:
    DATA_DIR = (ROOT / "data").resolve()

ALLOWED_USERS_PATH = DATA_DIR / "allowed_users.json"
SESSIONS_PATH = DATA_DIR / "sessions.json"

ALLOWED_USERS_EXAMPLE_SOURCE = (ROOT / "data" / "allowed_users.example.json").resolve()

REMINDER_TIMEZONE = "Europe/Moscow"

# Список user_id админов (команды whitelist). Через запятую.
_admin_ids_raw = os.getenv("ADMIN_USER_IDS", "").strip()
ADMIN_USER_IDS = frozenset(int(p) for p in _admin_ids_raw.split(",") if p.strip())
if not ADMIN_USER_IDS or min(ADMIN_USER_IDS) <= 0:
    raise RuntimeError("Укажите положительные Telegram ID администраторов в ADMIN_USER_IDS")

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
