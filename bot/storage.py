import asyncio
from typing import Any

from bot import config, db

_session_locks = {}


def ensure_data_dir():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)


async def load_allowed_users():
    return db.staff()


async def load_sessions():
    return db.rows("sessions")


def session_lock(key: str) -> asyncio.Lock:
    lock = _session_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _session_locks[key] = lock
    return lock


def default_session() -> dict[str, Any]:
    return {
        "flow": "idle",
        "step": 0,
        "pending_switch": None,
        "opening": [],
        "opening_item_photos": [],
        "closing_photos": [],
        "closing_texts": [],
        "line_photos": [],
        "line_rating": None,
        "invoices": {},
        "invoice_photos": [],
        "move": {},
        "write_off": {},
        "write_off_photo": None,
    }
