"""One process, short synchronous SQLite transactions. No awaits inside atomic()."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from bot import config as cfg

TZ = ZoneInfo(cfg.REMINDER_TIMEZONE)
_connection = None


def now():
    return datetime.now(TZ)


def close():
    global _connection
    if _connection is not None:
        _connection.close()
        _connection = None


def check(con):
    if con.execute("PRAGMA integrity_check").fetchone() != ("ok",):
        raise ValueError("Повреждён файл SQLite")
    row = con.execute("SELECT instance,revision,version FROM meta").fetchone()
    if not row or row[2] != 1:
        raise ValueError("Неизвестный формат базы")
    con.execute("SELECT bucket,id,payload FROM records LIMIT 1")
    return row[:2]


def legacy(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def create(path):
    tmp = path.with_suffix(".new")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    try:
        with con:
            con.execute(
                "CREATE TABLE meta(instance TEXT,revision INTEGER,version INTEGER)"
            )
            con.execute("INSERT INTO meta VALUES (?,1,1)", (uuid4().hex,))
            con.execute(
                "CREATE TABLE records(bucket TEXT,id TEXT,payload TEXT NOT NULL, PRIMARY KEY(bucket,id))"
            )
            data = {
                "staff": legacy(cfg.ALLOWED_USERS_PATH, {"users": []})["users"],
                "shift": legacy(cfg.SHIFT_REMINDERS_PATH, {}).get("state", {}),
                "ttk": legacy(
                    cfg.TTK_PATH,
                    legacy(cfg.TTK_SEED_PATH, {"categories": [], "items": []}),
                ),
            }
            if not isinstance(data["staff"], list) or not isinstance(
                data["shift"], dict
            ):
                raise TypeError("Проверьте исходные JSON")
            for key, val in data.items():
                con.execute(
                    "INSERT INTO records VALUES('settings',?,?)",
                    (key, json.dumps(val, ensure_ascii=False)),
                )
            for key, val in legacy(cfg.SESSIONS_PATH, {}).get("sessions", {}).items():
                con.execute(
                    "INSERT INTO records VALUES('sessions',?,?)",
                    (key, json.dumps(val, ensure_ascii=False)),
                )
    finally:
        con.close()
    tmp.replace(path)


def open_db():
    global _connection
    if _connection is None:
        cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not cfg.DB_PATH.exists():
            create(cfg.DB_PATH)
        con = sqlite3.connect(cfg.DB_PATH, isolation_level=None)
        try:
            check(con)
        except Exception:
            con.close()
            raise
        _connection = con
    return _connection


@contextmanager
def atomic():
    con = open_db()
    if con.in_transaction:
        yield con
        return
    with con:
        con.execute("BEGIN IMMEDIATE")
        yield con


def version():
    return open_db().execute("SELECT instance,revision FROM meta").fetchone()


def get(bucket, key, default=None):
    row = (
        open_db()
        .execute(
            "SELECT payload FROM records WHERE bucket=? AND id=?", (bucket, str(key))
        )
        .fetchone()
    )
    return json.loads(row[0]) if row else default


def rows(bucket):
    return {
        k: json.loads(v)
        for k, v in open_db().execute(
            "SELECT id,payload FROM records WHERE bucket=? ORDER BY rowid", (bucket,)
        )
    }


def put(bucket, key, value):
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    with atomic() as con:
        cur = con.execute(
            """INSERT INTO records VALUES(?,?,?) ON CONFLICT(bucket,id)
        DO UPDATE SET payload=excluded.payload WHERE payload<>excluded.payload""",
            (bucket, str(key), raw),
        )
        if cur.rowcount and bucket != "notifications":
            con.execute("UPDATE meta SET revision=revision+1")


def add(bucket, **value):
    key = uuid4().hex[:12]
    put(bucket, key, {"time": now().isoformat(timespec="seconds"), **value})
    return key


def remove(bucket, key):
    with atomic() as con:
        if con.execute(
            "DELETE FROM records WHERE bucket=? AND id=?", (bucket, str(key))
        ).rowcount:
            con.execute("UPDATE meta SET revision=revision+1")


def staff():
    return get("settings", "staff", [])


def role(uid, username=None):
    if uid in cfg.ADMIN_USER_IDS:
        return 3
    if uid in cfg.SENIOR_USER_IDS:
        return 2
    if uid in cfg.BARTENDER_USER_IDS:
        return 1
    for person in staff():
        if person.get("user_id") is not None:
            if int(person["user_id"]) == uid:
                return 2 if person.get("role") == "senior" else 1
        elif (
            username
            and person.get("username", "").lower().lstrip("@") == username.lower()
        ):
            return 1
    return 0


def people():
    ids = set(cfg.ADMIN_USER_IDS | cfg.SENIOR_USER_IDS | cfg.BARTENDER_USER_IDS)
    ids.update(int(p["user_id"]) for p in staff() if p.get("user_id"))
    names = rows("names")
    return {i: names.get(str(i), str(i)) for i in sorted(ids)}
