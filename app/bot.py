"""演示用的"他"：不调模型，回一句固定格式的话。

接进你自己的项目时，把 reply() 换成你调模型的地方；
要点只有一个：note 不是 None 的时候，把它加进 system prompt。
"""
from __future__ import annotations

import random

from . import guest

_ACTIONS = ["（揉了揉你的头发）", "（把手机拿近一点）", "（笑了一下）", "（靠在椅背上）"]


def reply(history: list[dict]) -> dict:
    note = guest.prompt_note(history)          # ← 真的项目里：if note: system_prompt += "\n" + note
    last = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
    if note:
        content = f"收到啦：「{last}」"           # 有人在看：不写括号动作
    else:
        content = f"{random.choice(_ACTIONS)}收到啦：「{last}」"
    thoughts = "她说的这句我记下了。" + ("（上下文里有外人模式那句）" if note else "")
    return {"content": content, "thoughts": thoughts, "model": "demo-bot"}
