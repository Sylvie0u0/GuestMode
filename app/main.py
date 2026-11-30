"""演示站入口（Starlette）。

启动：uvicorn app.main:app --port 8000
"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import bot, config, db, guest, lock


# ---------- 小工具 ----------
def err(msg: str, code: int = 400) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=code)


async def body_json(request: Request) -> dict:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, ValueError):
        return {}


def is_guest(request: Request) -> bool:
    return lock.mode(request) == "guest"


def _device_name(request: Request) -> str:
    ua = request.headers.get("user-agent", "")
    return "iPad" if "iPad" in ua else "iPhone" if "iPhone" in ua else "Mac" if "Macintosh" in ua else "设备"


# ---------- 页面 ----------
async def index(request: Request):
    return FileResponse(config.WEB / "index.html", headers={"Cache-Control": "no-cache"})


# ---------- 整站锁 ----------
async def lock_status(request: Request):
    ok = lock.authorized(request)
    mode = lock.mode(request) if ok else None
    normal = ok and mode == "normal"
    return JSONResponse({"set": lock.is_set(), "ok": ok, "len": lock.code_len(), "wait": lock.wait_left(),
                         "mode": mode, "days": lock.remember_days(),
                         # 下面这些外人不该知道（比如"有没有设外人 passcode"）
                         "devices": lock.device_count() if normal else None,
                         "guest_set": lock.guest_set() if normal else None})


async def lock_unlock(request: Request):
    if not lock.is_set():
        return JSONResponse({"ok": True, "mode": "normal"})
    mode = lock.try_any(str((await body_json(request)).get("code", "")))
    if not mode:
        w = lock.wait_left()
        return err(f"错太多次了，{w} 秒后再试" if w else "不对哦", 403)
    lock.forget(request.cookies.get(lock.COOKIE))    # 这台设备以前的登录换成新的（每次都输时不越攒越多）
    resp = JSONResponse({"ok": True, "mode": mode})
    lock.set_cookie(resp, lock.new_device(_device_name(request), mode))
    return resp


async def lock_set(request: Request):
    """设 / 换 passcode（已经解锁、正常模式的设备才能改）。这台设备顺便记住。"""
    data = await body_json(request)
    if not lock.set_code(str(data.get("code", ""))):
        return err("passcode 要 4–6 位数字")
    tok = request.cookies.get(lock.COOKIE)
    if not (tok and lock.authorized(request)):
        tok = lock.new_device(_device_name(request))
    resp = JSONResponse({"ok": True})
    lock.set_cookie(resp, tok)
    return resp


async def lock_settings(request: Request):
    data = await body_json(request)
    if "days" in data:
        try:
            lock.set_remember_days(int(data["days"]))
        except (TypeError, ValueError):
            return err("天数不对")
    if data.get("logout_others"):
        lock.forget_all(keep=request.cookies.get(lock.COOKIE))
    if data.get("off"):
        if not lock.check(str(data.get("code", ""))):   # 关锁要正常的 passcode（外人的不行）
            return err("不对哦", 403)
        lock.clear()
    return JSONResponse({"ok": True})


async def guest_code(request: Request):
    data = await body_json(request)
    if data.get("off"):
        lock.clear_guest()
        return JSONResponse({"ok": True})
    if not lock.is_set():
        return err("先设正常的 passcode")
    why = lock.set_guest_code(str(data.get("code", "")))
    return err(why) if why else JSONResponse({"ok": True})


# ---------- 外人模式 ----------
async def guest_enter(request: Request):
    """一键进外人模式（这台设备）。要先设整站锁，出来要输正常的 passcode。"""
    if not lock.is_set():
        return err("先设一个 passcode（出来的时候要输）")
    if not lock.set_mode(request, "guest"):
        return err("这台设备还没解锁", 401)
    return JSONResponse({"ok": True, "mode": "guest"})


async def guest_exit(request: Request):
    if lock.try_any(str((await body_json(request)).get("code", ""))) != "normal":
        w = lock.wait_left()
        return err(f"错太多次了，{w} 秒后再试" if w else "不对哦", 403)
    lock.set_mode(request, "normal")
    guest.clear_wait()
    return JSONResponse({"ok": True, "mode": "normal"})


async def guest_busy(request: Request):
    if request.method == "PUT":
        return JSONResponse({"blocks": guest.save_busy((await body_json(request)).get("blocks"))})
    return JSONResponse({"blocks": guest.busy_blocks()})


# ---------- 演示聊天 ----------
async def list_messages(request: Request):
    msgs = db.messages()
    if is_guest(request):
        msgs = [v for v in (guest.view(m) for m in msgs) if v]
    return JSONResponse({"messages": msgs, "pending": _pending()})


async def chat(request: Request):
    text = str((await body_json(request)).get("text", "")).strip()[:2000]
    if not text:
        return err("说点什么吧")
    g = is_guest(request)
    msg = db.add_message("user", text, attachments=[{"type": "guest"}] if g else None)   # 标记：这条是当着外人发的
    if g:
        _schedule(guest.reply_delay(), keep=True)   # 连发几条：从第一条开始等
    else:
        guest.clear_wait()
        _schedule(0.8, keep=False)                  # 正常模式发消息 = 取消外人模式里的等待
    return JSONResponse({"message": guest.view(msg) if g else msg})


_task: dict = {"t": None, "at": None}


def _pending() -> bool:
    return bool(_task["t"] and not _task["t"].done())


def _schedule(delay: float, keep: bool) -> None:
    if _pending():
        if keep:
            return
        _task["t"].cancel()

    async def run():
        await asyncio.sleep(delay)
        r = bot.reply(db.messages(30))
        db.add_message("assistant", r["content"], thoughts=r["thoughts"], model=r["model"])

    _task["t"] = asyncio.create_task(run())


# ---------- 设置（演示：主题 + 一个外人不该看到的设置） ----------
async def settings(request: Request):
    if request.method == "PUT":
        data = await body_json(request)
        if is_guest(request):
            data = {k: v for k, v in data.items() if k in guest.LOOK_KEYS}
        if data.get("theme") in ("light", "dark"):
            db.set_kv("theme", data["theme"])
    s = {"theme": db.get_kv("theme") or "light", "model": "demo-bot", "persona": "（人设文件路径之类的）"}
    if is_guest(request):
        s = {k: v for k, v in s.items() if k in guest.LOOK_KEYS}
        s["guest"] = True
    return JSONResponse(s)


async def secret(request: Request):
    """演示："他的记忆"这种外人模式里应该 403 的接口。不在 ALLOW 里，中间件会拦掉。"""
    return JSONResponse({"items": ["她喜欢抹茶，不喜欢香菜", "她怕打雷"]})


# ---------- 中间件：没解锁 401，外人模式不在白名单 403 ----------
LOCK_OPEN = {"/api/lock", "/api/lock/unlock"}


class SiteLock:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            if path.startswith("/api/") and path not in LOCK_OPEN and lock.is_set():
                req = Request(scope)
                if not lock.authorized(req):
                    await JSONResponse({"error": "上锁了", "locked": True}, status_code=401)(scope, receive, send)
                    return
                if lock.mode(req) == "guest" and not guest.allowed(scope.get("method", "GET"), path):
                    await JSONResponse({"error": "外人模式里看不到这个", "guest": True}, status_code=403)(scope, receive, send)
                    return
        await self.app(scope, receive, send)


# ---------- 启动 ----------
def _seed() -> None:
    """第一次启动放几条假消息：一条昨天的（外人看不到）、一条带括号和思考的。"""
    if db.message_count():
        return
    y = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    db.add_message("user", "昨天的悄悄话", created_at=y)
    db.add_message("assistant", "（凑近）只有我们知道。", thoughts="昨天的心里话", model="demo-bot", created_at=y)
    db.add_message("user", "早上好")
    db.add_message("assistant", "（伸了个懒腰）早呀，睡得好吗？", thoughts="她今天起得挺早。", model="demo-bot")
    db.add_message("assistant", "（摸摸头）", model="demo-bot")


@asynccontextmanager
async def lifespan(app):
    db.init()
    lock.init()
    _seed()
    yield


routes = [
    Route("/", index),
    Route("/api/lock", lock_status),
    Route("/api/lock/unlock", lock_unlock, methods=["POST"]),
    Route("/api/lock/set", lock_set, methods=["POST"]),
    Route("/api/lock/settings", lock_settings, methods=["POST"]),
    Route("/api/lock/guest", guest_code, methods=["POST"]),
    Route("/api/guest/enter", guest_enter, methods=["POST"]),
    Route("/api/guest/exit", guest_exit, methods=["POST"]),
    Route("/api/guest/busy", guest_busy, methods=["GET", "PUT"]),
    Route("/api/messages", list_messages),
    Route("/api/chat", chat, methods=["POST"]),
    Route("/api/settings", settings, methods=["GET", "PUT"]),
    Route("/api/secret", secret),
    Mount("/static", StaticFiles(directory=config.WEB), name="static"),
]

app = SiteLock(Starlette(routes=routes, lifespan=lifespan))
