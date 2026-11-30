"""设置：全部从环境变量读（想用 .env 的话自己 load 进来）。

外人模式里专门给 AI 恋人用的部分，在这里都能单独关掉；
关掉以后，整站锁 + 外人模式也能给不是聊天的网站用。
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DATA = Path(os.getenv("DATA_DIR", ROOT / "data"))
DB_PATH = DATA / "app.db"


def _flag(name: str, default: str = "1") -> bool:
    return os.getenv(name, default).strip().lower() not in ("0", "false", "no", "off", "")


# cookie 默认带 Secure（应该走 HTTPS，比如 `tailscale serve`）。
# 只有在 Safari 上用 http 测试时才设 COOKIE_SECURE=0。
COOKIE_SECURE = _flag("COOKIE_SECURE", "1")

# 算"今天"、"在忙的时间"用的时区，比如 America/New_York。空着 = 服务器本地时间。
TZ = os.getenv("TZ_NAME", "")

# ---------- 外人模式的开关（默认全开） ----------
GUEST_TODAY_ONLY = _flag("GUEST_TODAY_ONLY")          # 外人只看得到今天的消息
GUEST_HIDE_ACTIONS = _flag("GUEST_HIDE_ACTIONS")      # 去掉（动作）/ (action) 这种括号描写
GUEST_HIDE_THOUGHTS = _flag("GUEST_HIDE_THOUGHTS")    # 去掉模型的思考 / 心里话
GUEST_HIDE_MODEL = _flag("GUEST_HIDE_MODEL")          # 不显示是哪个模型回的
GUEST_PROMPT_NOTE = _flag("GUEST_PROMPT_NOTE")        # 告诉 AI：她身边有人在看
GUEST_DELAYED_REPLY = _flag("GUEST_DELAYED_REPLY")    # 真的晚一点回（按"在忙的时间"）

# 外人模式的回复等待时间统一乘上这个数（试玩时设 0.02，就不用真等几分钟）
GUEST_DELAY_SCALE = float(os.getenv("GUEST_DELAY_SCALE", "1"))
