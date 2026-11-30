"""很小的 SQLite 层：一张 key/value 表，加一张给演示聊天用的 messages 表。

换成你自己的存储也行：lock.py 和 guest.py 只用到 get_kv / set_kv / del_kv，
外加一张 `lock_devices` 表。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone

from . import config

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    role        TEXT NOT NULL,              -- 'user' 她 | 'assistant' 他
    content     TEXT NOT NULL DEFAULT '',
    thoughts    TEXT,                       -- 他的思考，正常模式里显示成 💭
    model       TEXT,
    attachments TEXT,                       -- JSON 列表，比如 [{"type": "guest"}]
    created_at  TEXT NOT NULL               -- ISO 8601，带时区
);
"""


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        config.DATA.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
    return _conn


def init() -> None:
    with _lock:
        conn().executescript(SCHEMA)
        conn().commit()


# ---------- key / value ----------
def get_kv(key: str) -> str | None:
    with _lock:
        r = conn().execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
    return r[0] if r else None


def set_kv(key: str, value: str) -> None:
    with _lock:
        conn().execute("INSERT INTO kv (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                       (key, value))
        conn().commit()


def del_kv(key: str) -> None:
    with _lock:
        conn().execute("DELETE FROM kv WHERE key = ?", (key,))
        conn().commit()


# ---------- 消息（演示用） ----------
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["attachments"] = json.loads(d["attachments"]) if d.get("attachments") else None
    return d


def add_message(role: str, content: str, thoughts: str | None = None, model: str | None = None,
                attachments: list | None = None, created_at: str | None = None) -> dict:
    with _lock:
        cur = conn().execute(
            "INSERT INTO messages (role, content, thoughts, model, attachments, created_at) VALUES (?,?,?,?,?,?)",
            (role, content, thoughts, model, json.dumps(attachments, ensure_ascii=False) if attachments else None,
             created_at or now_iso()))
        conn().commit()
        r = conn().execute("SELECT * FROM messages WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _row(r)


def messages(limit: int = 100) -> list[dict]:
    with _lock:
        rows = conn().execute("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_row(r) for r in reversed(rows)]


def message_count() -> int:
    with _lock:
        return conn().execute("SELECT COUNT(*) FROM messages").fetchone()[0]
