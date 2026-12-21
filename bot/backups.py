"""Authenticated, bot-specific SQLite snapshots for a dedicated private Telegram chat."""

import asyncio
import logging
import os
import sqlite3
import time
import zlib
from io import BytesIO

from aiogram.exceptions import TelegramAPIError
from aiogram.types import BufferedInputFile
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from bot import config as cfg
from bot import db

log = logging.getLogger(__name__)
MAX_FILE = 19_000_000
FIRST_PIN = "ЗАСЕКИ СТАРТ"
_lock = asyncio.Lock()
last_revision = None
last_success = 0
last_error = None
_last_notice = 0
_ready = False
_last_pin = None


def encrypt(raw, key, bot_id):
    nonce = os.urandom(12)
    return nonce + AESGCM(bytes.fromhex(key)).encrypt(
        nonce, zlib.compress(raw), f"zaseki-v1-{bot_id}".encode()
    )


def decrypt(data, key, bot_id):
    compressed = AESGCM(bytes.fromhex(key)).decrypt(
        data[:12], data[12:], f"zaseki-v1-{bot_id}".encode()
    )
    raw = zlib.decompress(compressed)
    if not raw.startswith(b"SQLite format 3\0"):
        raise ValueError("Формат SQLite")
    return raw


def snapshot():
    target = sqlite3.connect(":memory:")
    try:
        db.open_db().backup(target)
        return db.check(target), target.serialize()
    finally:
        target.close()


def restore(raw):
    """Existing local data always wins, unless snapshots conflict (then block startup)."""
    cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = cfg.DB_PATH.with_suffix(".restore")
    try:
        tmp.write_bytes(raw)
        con = sqlite3.connect(tmp)
        try:
            instance, rev = db.check(con)
        finally:
            con.close()
        if cfg.DB_PATH.exists():
            local, revision = db.version()
            if instance != local or rev > revision:
                raise RuntimeError("Конфликт локальной базы и закреплённой копии")
        else:
            tmp.replace(cfg.DB_PATH)
        return instance, rev
    finally:
        tmp.unlink(missing_ok=True)


async def notify(bot):
    global _last_notice
    if time.time() - _last_notice < 900:
        return
    _last_notice = time.time()
    for uid in cfg.ADMIN_USER_IDS:
        try:
            await bot.send_message(
                uid,
                "⚠️ Ошибка резервного копирования или восстановления. Проверьте логи, закреплённый файл, ключ и права бота. До проверки не обновляйте приложение.",
            )
        except (TelegramAPIError, OSError):
            log.warning("Не удалось уведомить администратора")


async def initialize(bot):
    global _ready, last_revision, last_success, _last_pin
    if _ready:
        return
    if cfg.BACKUP_CHAT_ID:
        try:
            chat = await bot.get_chat(cfg.BACKUP_CHAT_ID)
            if chat.type not in ("group", "supergroup") or chat.username:
                raise ValueError("Для копий нужна закрытая группа")
            pin = chat.pinned_message
            if pin and pin.document:
                if (pin.document.file_size or 0) > MAX_FILE:
                    raise ValueError("Превышен размер файла")
                buf = BytesIO()
                await bot.download(pin.document, destination=buf)
                raw = await asyncio.to_thread(
                    decrypt, buf.getvalue(), cfg.BACKUP_KEY, bot.id
                )
                last_revision = restore(raw)
                last_success = pin.date.timestamp()
                _last_pin = pin.message_id
            elif pin and pin.text == FIRST_PIN:
                db.open_db()
                await send(bot, initial=True)
            else:
                raise RuntimeError(
                    "Нет закреплённой копии. Для первого запуска закрепите ЗАСЕКИ СТАРТ"
                )
        except Exception:
            await notify(bot)
            raise
    db.open_db()
    _ready = True


async def send(bot, initial=False):
    global last_revision, last_success, last_error, _last_pin
    if not cfg.BACKUP_CHAT_ID or not (_ready or initial):
        raise RuntimeError("Резервирование не настроено")
    async with _lock:
        try:
            chat = await bot.get_chat(cfg.BACKUP_CHAT_ID)
            current = chat.pinned_message
            if (
                chat.username
                or not current
                or (initial and current.text != FIRST_PIN)
                or (not initial and current.message_id != _last_pin)
            ):
                raise RuntimeError(
                    "Изменился закреп или доступ к группе. Проверьте копию."
                )
            revision, raw = snapshot()
            data = await asyncio.to_thread(encrypt, raw, cfg.BACKUP_KEY, bot.id)
            if len(data) > MAX_FILE:
                raise ValueError("Копия превышает 19 МБ. Предыдущий закреп сохранён")
            stamp = db.now().strftime("%Y-%m-%d_%H-%M-%S")
            doc = BufferedInputFile(data, filename=f"zaseki_{stamp}.enc")
            msg = await bot.send_document(
                cfg.BACKUP_CHAT_ID,
                doc,
                caption=f"🔐 Засеки · {stamp} МСК · версия {revision[1]}",
            )
            await bot.pin_chat_message(
                cfg.BACKUP_CHAT_ID, msg.message_id, disable_notification=True
            )
            _last_pin = msg.message_id
            try:
                await bot.unpin_chat_message(
                    cfg.BACKUP_CHAT_ID, message_id=current.message_id
                )
            except (TelegramAPIError, OSError):
                log.warning("Предыдущий закреп остался в группе")
            last_revision = revision
            last_success = time.time()
            last_error = None
        except Exception as e:
            last_error = type(e).__name__
            await notify(bot)
            raise


async def loop(bot):
    while True:
        await asyncio.sleep(cfg.BACKUP_INTERVAL)
        if (
            _ready
            and cfg.BACKUP_CHAT_ID
            and (last_revision != db.version() or time.time() - last_success >= 86400)
        ):
            try:
                await send(bot)
            except Exception:
                log.exception("Не удалось закрепить копию")
