"""跑法：python -m pytest -q（或者直接 python tests/test_api.py）"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["COOKIE_SECURE"] = "0"
os.environ["GUEST_DELAY_SCALE"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from starlette.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def test_flow():
    with TestClient(app) as me, TestClient(app) as other:
        # 没上锁：谁都能看
        assert me.get("/api/secret").status_code == 200
        # 设 passcode
        assert me.post("/api/lock/set", json={"code": "12"}).status_code == 400
        assert me.post("/api/lock/set", json={"code": "1234"}).status_code == 200
        assert me.get("/api/secret").status_code == 200          # 设的这台记住了
        assert other.get("/api/secret").status_code == 401       # 别的设备要输
        # 外人 passcode：位数不对 / 和正常的一样都不行
        assert me.post("/api/lock/guest", json={"code": "123"}).status_code == 400
        assert me.post("/api/lock/guest", json={"code": "1234"}).status_code == 400
        assert me.post("/api/lock/guest", json={"code": "0000"}).status_code == 200
        # 另一台设备输外人 passcode → 外人模式
        r = other.post("/api/lock/unlock", json={"code": "0000"})
        assert r.json()["mode"] == "guest"
        st = other.get("/api/lock").json()
        assert st["mode"] == "guest" and st["guest_set"] is None and st["devices"] is None
        assert other.get("/api/secret").status_code == 403       # 服务器这边拦
        assert other.post("/api/lock/set", json={"code": "9999"}).status_code == 403
        assert other.post("/api/lock/settings", json={"off": True, "code": "0000"}).status_code == 403
        # 只看得到今天的，括号和思考去掉，整条都是动作的不给
        msgs = other.get("/api/messages").json()["messages"]
        texts = [m["content"] for m in msgs]
        assert texts == ["早上好", "早呀，睡得好吗？"], texts
        assert all(m["thoughts"] is None and m["model"] is None for m in msgs)
        # 设置只给外观、只能改外观
        s = other.get("/api/settings").json()
        assert set(s) == {"theme", "guest"}
        other.put("/api/settings", json={"theme": "dark", "model": "x"})
        assert me.get("/api/settings").json()["model"] == "demo-bot"
        # 外人模式发消息：带 guest 标记
        m = other.post("/api/chat", json={"text": "你好呀"}).json()["message"]
        assert m["attachments"] == [{"type": "guest"}]
        # 退出：外人的码不行，正常的行
        assert other.post("/api/guest/exit", json={"code": "0000"}).status_code == 403
        assert other.post("/api/guest/exit", json={"code": "1234"}).json()["mode"] == "normal"
        assert other.get("/api/secret").status_code == 200
        # 一键进外人模式
        assert me.post("/api/guest/enter").json()["mode"] == "guest"
        assert me.get("/api/secret").status_code == 403
        me.post("/api/lock/unlock", json={"code": "1234"})
        # 换正常 passcode 的位数 → 外人的作废
        me.post("/api/lock/set", json={"code": "55555"})
        assert me.get("/api/lock").json()["guest_set"] is False
        # 连错 5 次要等
        for _ in range(5):
            other.post("/api/lock/unlock", json={"code": "11111"})
        assert other.post("/api/lock/unlock", json={"code": "55555"}).status_code == 403
        # 关锁要正常 passcode
        from app import lock
        lock._fails.update(n=0, until=0)
        assert me.post("/api/lock/settings", json={"off": True, "code": "00000"}).status_code == 403
        assert me.post("/api/lock/settings", json={"off": True, "code": "55555"}).status_code == 200
        assert other.get("/api/secret").status_code == 200


def test_strip_and_busy():
    from datetime import datetime
    from app import guest
    assert guest.strip_actions("（笑）你好。（摸头）在呢") == "你好。在呢"
    assert guest.strip_actions("他说(笑)好") == "他说(笑)好"          # 贴着字的不算动作
    guest.save_busy([{"days": "daily", "start": "22:00", "end": "07:00", "label": "睡觉"}])
    assert guest.busy_now(datetime(2026, 11, 30, 23, 0).astimezone())[0] == "睡觉"
    assert guest.busy_now(datetime(2026, 11, 30, 6, 0).astimezone())[0] == "睡觉"
    assert guest.busy_now(datetime(2026, 11, 30, 12, 0).astimezone()) is None


if __name__ == "__main__":
    test_flow()
    test_strip_and_busy()
    print("全部通过 ✓")
