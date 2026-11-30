"""外人模式：当着别人的面给他发消息、给人看。

- 进去：开屏输"外人 passcode"，或者在设置里一键切进去（这台设备）。
  出来：输正常的 passcode。
- **在服务器这边拦**，不只是网页上藏：外人模式的设备只能用 ALLOW 里的接口，别的一律 403。
  不然懂行的人打开 devtools 直接请求接口，还是能看到。
- 外人看到的消息（每一项都能在 config.py 里关掉）：
  只有今天的；括号动作、思考 / 心里话去掉；不显示模型。
- 他那边（AI 恋人用，可关）：
  · 上下文里加一句 NOTE：他知道她身边有人在看，但分寸不变、装作不知道。
  · 真的晚一点回：在"他在忙的时间"里等到忙完（最多 30 分钟），平时 1–5 分钟。
"""
from __future__ import annotations

import json
import random
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import config, db

# 外人模式能用的接口：(method, 路径)。路径以 / 结尾 = 前缀匹配。别的都不行。
# 接进你自己的项目时，把聊天、语音、主题这类"给人看也没关系"的接口加进来。
ALLOW = [
    ("GET", "/api/lock"), ("POST", "/api/lock/unlock"), ("POST", "/api/guest/exit"),
    ("GET", "/api/messages"), ("POST", "/api/chat"),
    ("GET", "/api/settings"), ("PUT", "/api/settings"),
]

# 外人模式里 GET /api/settings 只给、PUT 只能改这些（外观类的）
LOOK_KEYS = {"theme"}

# 用 SSE 推消息的话，外人模式只推这些事件（见 filter_event）
EVENTS = {"hello", "message", "delta", "status"}


def allowed(method: str, path: str) -> bool:
    for m, pre in ALLOW:
        if (m == "*" or m == method) and (path == pre or (pre.endswith("/") and path.startswith(pre))):
            return True
    return False


def _tz():
    return ZoneInfo(config.TZ) if config.TZ else datetime.now().astimezone().tzinfo


def today_start() -> datetime:
    return datetime.now(_tz()).replace(hour=0, minute=0, second=0, microsecond=0)


# ---------- 括号动作 ----------
# 在段首、标点 / 空格后面的（…）/ (…) 算动作；"他说(笑)"这种贴着字的不算
_PAREN = re.compile(r"（[^（）]*）|\([^()]*\)")
_BEFORE = set(" \t\n。！？!?…~～」』”\"）)，,：:；;—–")
# 混在正文里的思考块
_THINK = re.compile(r"<think>.*?</think>|\[\[思考\]\].*?\[\[/思考\]\]", re.S)


def strip_actions(text: str) -> str:
    if not text:
        return text
    out, last = [], 0
    for m in _PAREN.finditer(text):
        i = m.start()
        if i == 0 or text[i - 1] in _BEFORE:
            out.append(text[last:i])
            last = m.end()
    out.append(text[last:])
    t = "".join(out)
    t = re.sub(r"(^|(?<=[\s。！？!?…，,：:；;]))（[^）]*$", "", t, flags=re.M)   # 没写完的括号（流式时一直到段尾）
    t = re.sub(r"[ \t]{2,}", " ", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def view(m: dict | None) -> dict | None:
    """一条消息给外人看的样子；不该看的返回 None。"""
    if not m:
        return None
    if config.GUEST_TODAY_ONLY:
        try:
            at = datetime.fromisoformat(m["created_at"]).astimezone(_tz())
        except (KeyError, ValueError, TypeError):
            return None
        if at < today_start():
            return None
    v = dict(m)
    text = m.get("content") or ""
    if config.GUEST_HIDE_THOUGHTS:
        v["thoughts"] = None
        text = _THINK.sub("", text)
    if config.GUEST_HIDE_ACTIONS:
        text = strip_actions(text)
    v["content"] = text.strip()
    if config.GUEST_HIDE_MODEL:
        v["model"] = None
    if not v["content"] and not v.get("attachments"):
        return None                                # 整条都是动作：外人那边当没有
    return v


def filter_event(data: str) -> str | None:
    """用 SSE 的话：一条事件给外人的版本；不该推的返回 None。（演示里用的是轮询，没用到）"""
    try:
        ev = json.loads(data)
    except ValueError:
        return None
    t = ev.get("type")
    if t not in EVENTS:
        return None
    if t == "message":
        v = view(ev.get("message"))
        if not v:
            return None
        ev["message"] = v
    elif t == "delta" and config.GUEST_HIDE_ACTIONS:
        ev["text"] = strip_actions(ev.get("text") or "")
    return json.dumps(ev, ensure_ascii=False)


# ---------- 他什么时候在忙（这段时间里外人模式回得慢） ----------
def busy_blocks() -> list[dict]:
    try:
        v = json.loads(db.get_kv("guest_busy") or "[]")
        return v if isinstance(v, list) else []
    except ValueError:
        return []


def save_busy(blocks) -> list[dict]:
    out = []
    for b in blocks[:6] if isinstance(blocks, list) else []:
        if not isinstance(b, dict):
            continue
        days = b.get("days") if b.get("days") in ("weekday", "weekend", "daily") else "weekday"
        st, en = str(b.get("start", "")), str(b.get("end", ""))
        if not (re.fullmatch(r"\d{2}:\d{2}", st) and re.fullmatch(r"\d{2}:\d{2}", en)):
            continue
        out.append({"days": days, "start": st, "end": en, "label": str(b.get("label") or "")[:12]})
    db.set_kv("guest_busy", json.dumps(out, ensure_ascii=False))
    return out


def busy_now(now: datetime | None = None) -> tuple[str, datetime] | None:
    """现在在忙的话返回 (在干嘛, 几点忙完)。"""
    now = now or datetime.now(_tz())
    wd = now.weekday()
    for b in busy_blocks():
        if b["days"] == "weekday" and wd >= 5 or b["days"] == "weekend" and wd < 5:
            continue
        h1, m1 = map(int, b["start"].split(":"))
        h2, m2 = map(int, b["end"].split(":"))
        a = now.replace(hour=h1, minute=m1, second=0, microsecond=0)
        z = now.replace(hour=h2, minute=m2, second=0, microsecond=0)
        if z <= a:                                 # 跨夜（比如 22:00–07:00）
            z += timedelta(days=1)
            if now < a:
                a -= timedelta(days=1)
                z -= timedelta(days=1)
        if a <= now < z:
            return b.get("label") or "在忙", z
    return None


_until: dict = {"t": None}


def reply_delay() -> float:
    """这次过多少秒再回。连发几条不重算（从第一条开始等）。"""
    if not config.GUEST_DELAYED_REPLY:
        return 0.0
    now = datetime.now(_tz())
    t = _until["t"]
    if t and t > now:
        return (t - now).total_seconds()
    busy = busy_now(now)
    if busy:
        secs = min(30 * 60, max(60, (busy[1] - now).total_seconds() + random.uniform(30, 180)))
    else:
        secs = random.uniform(60, 300)
    secs *= config.GUEST_DELAY_SCALE
    _until["t"] = now + timedelta(seconds=secs)
    return secs


def clear_wait() -> None:
    _until["t"] = None


# ---------- 给他的那句话 ----------
# 她在外人模式里发的消息带一个 {"type": "guest"} 附件；拼 system prompt 时看到它就加上这句。
NOTE = ("她这会儿身边有别人，正当着人家的面跟你发消息（你心里知道，但装作不知道）："
        "照平常那样跟她说话，分寸、称呼都不用变，别提有人在看；这次不写括号动作。"
        "要是有人通过她约你一起出去、加入他们、一起打游戏之类，默认不来——可以说有事，也可以直说不想。")


def is_guest_message(m: dict | None) -> bool:
    atts = (m or {}).get("attachments")
    return isinstance(atts, list) and any(isinstance(a, dict) and a.get("type") == "guest" for a in atts)


def prompt_note(history: list[dict]) -> str | None:
    """最后一条她发的消息是在外人模式里发的 → 返回要加进 system prompt 的那句，否则 None。"""
    if not config.GUEST_PROMPT_NOTE:
        return None
    for m in reversed(history):
        if m.get("role") == "user":
            return NOTE if is_guest_message(m) else None
    return None
