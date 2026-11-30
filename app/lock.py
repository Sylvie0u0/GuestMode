"""整站锁：两个 passcode，一个进正常模式，一个进外人模式。

- passcode 4–6 位数字，只存加盐的 PBKDF2 哈希。
- 解锁以后这台设备记住 N 天（默认 30 天）：发一个 HttpOnly cookie，里面是随机 token；
  服务器只存它的 SHA-256 和这台设备的模式（normal / guest）。
  所以"现在是哪个模式"记在服务器上——外人在浏览器里改 localStorage 也切不回去。
- 连错 5 次要等 60 秒。（计数是全局的、不分设备：简单，个人用、只在 Tailscale 里够了；
  代价是有人乱猜的时候，你自己也要等一分钟。）
- 没设 passcode = 不锁。
- 外人 passcode 必须和正常的一样长（键盘输满位数就自动提交，旁边的人看不出你输的是哪个），
  而且不能一样。

这是防"别人拿起你的手机随手翻"的隐私屏，不能代替"服务器不暴露在公网"（比如只在 Tailscale 里）。
4–6 位数字，如果有人拷走了你的数据库，离线很快就能试出来。
"""
from __future__ import annotations

import hashlib
import secrets
import time

from . import config, db

COOKIE = "cgm_dev"
MAX_TRIES, WAIT = 5, 60
_fails = {"n": 0, "until": 0.0}

SCHEMA = """
CREATE TABLE IF NOT EXISTS lock_devices (
    token_hash  TEXT PRIMARY KEY,
    name        TEXT NOT NULL DEFAULT '',
    mode        TEXT NOT NULL DEFAULT 'normal',
    created_at  REAL NOT NULL,
    last_seen   REAL NOT NULL
);
"""


def init() -> None:
    with db._lock:
        db.conn().executescript(SCHEMA)
        db.conn().commit()


def _hash(code: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", code.encode(), salt.encode(), 200_000).hex()


def _th(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


def _match(code: str, prefix: str) -> bool:
    h, salt = db.get_kv(f"{prefix}_hash"), db.get_kv(f"{prefix}_salt")
    return bool(h and salt) and secrets.compare_digest(h, _hash((code or "").strip(), salt))


# ---------- 状态 ----------
def is_set() -> bool:
    return bool(db.get_kv("passcode_hash"))


def guest_set() -> bool:
    return bool(db.get_kv("guest_hash"))


def code_len() -> int:
    return int(db.get_kv("passcode_len") or 0)


def remember_days() -> int:
    return int(db.get_kv("lock_remember_days") or 30)


def set_remember_days(days: int) -> None:
    db.set_kv("lock_remember_days", str(max(1, min(365, int(days)))))


def wait_left() -> int:
    return max(0, int(_fails["until"] - time.time()))


# ---------- 核对 passcode ----------
def check(code: str) -> bool:
    """只认正常的 passcode，不计错误次数（用在关锁这类确认上）。"""
    return _match(code, "passcode")


def try_any(code: str) -> str | None:
    """解锁：正常的 → "normal"，外人的 → "guest"，都不对 → None（带防瞎猜）。"""
    if wait_left():
        return None
    if _match(code, "passcode"):
        _fails["n"] = 0
        return "normal"
    if _match(code, "guest"):
        _fails["n"] = 0
        return "guest"
    _fails["n"] += 1
    if _fails["n"] >= MAX_TRIES:
        _fails["n"], _fails["until"] = 0, time.time() + WAIT
    return None


# ---------- 设 passcode ----------
def set_code(code: str) -> bool:
    code = (code or "").strip()
    if not (code.isdigit() and 4 <= len(code) <= 6):
        return False
    if guest_set() and (len(code) != code_len() or _match(code, "guest")):
        clear_guest()                     # 位数变了 / 撞上外人那个：外人 passcode 作废，要重设
    salt = secrets.token_hex(8)
    db.set_kv("passcode_salt", salt)
    db.set_kv("passcode_hash", _hash(code, salt))
    db.set_kv("passcode_len", str(len(code)))
    return True


def set_guest_code(code: str) -> str | None:
    """返回错误原因；成功返回 None。"""
    code = (code or "").strip()
    if not code.isdigit() or len(code) != code_len():
        return f"要 {code_len()} 位数字（和正常的 passcode 一样长）"
    if check(code):
        return "不能和正常的 passcode 一样"
    salt = secrets.token_hex(8)
    db.set_kv("guest_salt", salt)
    db.set_kv("guest_hash", _hash(code, salt))
    return None


def clear_guest() -> None:
    for k in ("guest_hash", "guest_salt"):
        db.del_kv(k)


def clear() -> None:
    for k in ("passcode_hash", "passcode_salt", "passcode_len"):
        db.del_kv(k)
    clear_guest()
    forget_all()


# ---------- 记住的设备 ----------
def new_device(name: str = "", mode: str = "normal") -> str:
    tok = secrets.token_urlsafe(32)
    now = time.time()
    with db._lock:
        db.conn().execute("INSERT INTO lock_devices (token_hash, name, mode, created_at, last_seen) VALUES (?,?,?,?,?)",
                          (_th(tok), name[:80], mode, now, now))
        db.conn().commit()
    return tok


def forget(tok: str | None) -> None:
    if not tok:
        return
    with db._lock:
        db.conn().execute("DELETE FROM lock_devices WHERE token_hash = ?", (_th(tok),))
        db.conn().commit()


def forget_all(keep: str | None = None) -> None:
    with db._lock:
        if keep:
            db.conn().execute("DELETE FROM lock_devices WHERE token_hash != ?", (_th(keep),))
        else:
            db.conn().execute("DELETE FROM lock_devices")
        db.conn().commit()


def device_count() -> int:
    with db._lock:
        return db.conn().execute("SELECT COUNT(*) FROM lock_devices").fetchone()[0]


def authorized(request) -> bool:
    if not is_set():
        return True
    tok = request.cookies.get(COOKIE, "")
    if not tok:
        return False
    now = time.time()
    with db._lock:
        r = db.conn().execute("SELECT last_seen FROM lock_devices WHERE token_hash = ?", (_th(tok),)).fetchone()
        if not r:
            return False
        if now - r[0] > remember_days() * 86400:
            db.conn().execute("DELETE FROM lock_devices WHERE token_hash = ?", (_th(tok),))
            db.conn().commit()
            return False
        if now - r[0] > 3600:             # 顺延（一小时最多写一次）
            db.conn().execute("UPDATE lock_devices SET last_seen = ? WHERE token_hash = ?", (now, _th(tok)))
            db.conn().commit()
    return True


def mode(request) -> str:
    """这台设备是 normal 还是 guest。没上锁 = normal；认不出的设备 = guest（拿不准就往严里算）。"""
    if not is_set():
        return "normal"
    tok = request.cookies.get(COOKIE, "")
    if not tok:
        return "guest"
    with db._lock:
        r = db.conn().execute("SELECT mode FROM lock_devices WHERE token_hash = ?", (_th(tok),)).fetchone()
    return (r[0] if r else "guest") or "guest"


def set_mode(request, m: str) -> bool:
    tok = request.cookies.get(COOKIE, "")
    if not tok or m not in ("normal", "guest"):
        return False
    with db._lock:
        cur = db.conn().execute("UPDATE lock_devices SET mode = ? WHERE token_hash = ?", (m, _th(tok)))
        db.conn().commit()
    return cur.rowcount > 0


def set_cookie(resp, tok: str) -> None:
    resp.set_cookie(COOKIE, tok, max_age=remember_days() * 86400, httponly=True,
                    secure=config.COOKIE_SECURE, samesite="lax", path="/")
