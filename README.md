# 整站锁 + 外人模式

给自建 AI 恋人前端（或者任何私人小网站）用的一把锁：

- **整站锁**：没解锁的设备只看得到数字键盘，接口一律 401。
- **两个 passcode，进两种模式**：输正常的 → 正常模式；输"外人 passcode" → 外人模式。两个一样长、输满自动提交，旁边的人看不出你输的是哪个。
- **外人模式**：当着朋友的面给他发消息、给人看。只显示今天的聊天，括号动作、💭 思考、模型名都藏起来，看不到他的记忆和设置。
- **在服务器这边拦**，不只是网页上藏：外人模式的设备只能用白名单里的接口，别的一律 403。打开 devtools 直接请求接口也看不到。
- **他也配合**（可关）：上下文里多一句"她身边有人在看，你知道但装作不知道"；还会按"他在忙的时间"**真的晚一点回**。

![正常模式 / 锁屏 / 外人模式](docs/screens.png)

<sub>左：正常模式（昨天的消息、括号、💭、模型都在）· 中：锁屏 · 右：输外人 passcode 进来的样子</sub>

这个仓库是一个能直接跑的小演示站：Python（Starlette）+ SQLite + 纯 HTML/JS，没有构建步骤。"他"是个假的回复机器人，不用 API key。

---

## 跑起来

要 Python 3.10 以上。

```bash
git clone https://github.com/Sylvie0u0/GuestMode.git
cd GuestMode
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 本机 http 试玩：关掉 cookie 的 Secure；外人模式的等待时间缩短到 2%
COOKIE_SECURE=0 GUEST_DELAY_SCALE=0.02 uvicorn app.main:app --port 8000
```

打开 http://localhost:8000 。数据存在 `data/app.db`，删掉就是重来。

> Safari 在 http 下不收带 Secure 的 cookie，所以本机试玩要 `COOKIE_SECURE=0`。真的用的时候请走 HTTPS（比如 `tailscale serve`），不要设这个。

## 试一下

1. ⚙︎ → 整站锁 → **设一个 passcode**（4–6 位，输两遍）。
2. 外人模式 → **设外人 passcode**（和正常的一样长、不能一样）。
3. 换一个浏览器（或者无痕窗口）打开：只有数字键盘。
4. 输**外人 passcode** → 外人模式：只有今天的消息，括号和 💭 都没了，左上角的 🧠（他的记忆）也没了。发一条消息，他过一会儿才回，而且回的时候不写括号。
5. ⚙︎ → **退出外人模式**：输外人的不行，输正常的才行。
6. 也可以不用外人 passcode：正常模式里点 **现在进入外人模式**，这台设备直接切过去。
7. 想让自己的手机每次打开都要输（才有机会输外人的那个）：勾上 **每次打开都要输 passcode（这台设备）**。离开 10 分钟回来也会弹键盘。

跑测试：

```bash
python tests/test_api.py
```

## 文件

```
app/
  lock.py     整站锁：passcode 哈希、记住设备、两个 passcode → 两种模式、防瞎猜
  guest.py    外人模式：接口白名单、消息过滤、去括号、他在忙的时间、给他的那句话
  main.py     演示站：路由 + SiteLock 中间件（401 / 403 在这里）
  bot.py      假的"他"（这里换成你调模型的地方）
  db.py       SQLite（key/value + 演示用的消息表）
  config.py   所有开关（环境变量）
web/
  index.html  页面 + 第一帧就按外人模式藏好的小脚本
  app.js      数字键盘、聊天、设置
  style.css
tests/
  test_api.py
```

## 接进你自己的项目

核心只有两个文件：`app/lock.py` 和 `app/guest.py`。存储换成你自己的话，它们只用到 `db.get_kv / set_kv / del_kv` 和一张 `lock_devices` 表。

**1. 中间件（最重要的一步）**：所有 `/api/` 请求先过这一层。抄 `main.py` 里的 `SiteLock`：

```python
if not lock.authorized(req):                     # 没解锁
    return 401
if lock.mode(req) == "guest" and not guest.allowed(method, path):
    return 403                                   # 外人模式，不在白名单
```

**2. 白名单**：改 `guest.ALLOW`，只放"给人看也没关系"的接口（聊天、语音、主题……）。拿不准的就别放，默认就是 403。

**3. 过滤给外人的数据**：白名单里的接口也要过滤内容。

- 消息列表：`guest.view(m)`，返回 `None` 的不给。
- 用 SSE 推消息的话：每条事件过一遍 `guest.filter_event(data)`。
- 设置：只给、只许改 `guest.LOOK_KEYS` 里的。
- 别的"只是一部分能看"的接口（通话记录、语音条……）照这个思路自己加。

**4. 给他的那句话**：她在外人模式里发的消息，存的时候带一个 `{"type": "guest"}` 附件。拼 system prompt 时：

```python
note = guest.prompt_note(history)    # 最后一条她的消息是外人模式里发的 → 返回那句话
if note:
    system_prompt += "\n" + note
```

那句话在 `guest.NOTE`，按你们的习惯改。

**5. 真的晚一点回**：外人模式发消息时用 `guest.reply_delay()` 算等多少秒再回；正常模式发消息时调 `guest.clear_wait()` 取消等待。连发几条从第一条开始算。

**6. 前端**：`index.html` 开头那段小脚本按 `localStorage` 先把外人模式藏好，免得第一帧闪出私密内容；之后以 `/api/lock` 返回的 `mode` 为准。CSS 里 `.normal-only` 的东西外人模式不显示——但这只是"看起来"，真正拦的是第 1 步。

## 开关

全部是环境变量，默认都开着：

| 变量 | 默认 | 作用 |
|---|---|---|
| `GUEST_TODAY_ONLY` | 1 | 外人只看得到今天的消息 |
| `GUEST_HIDE_ACTIONS` | 1 | 去掉（动作）/ (action) 括号描写 |
| `GUEST_HIDE_THOUGHTS` | 1 | 去掉思考 / 心里话（`thoughts` 字段，以及正文里的 `<think>…</think>`、`[[思考]]…[[/思考]]`） |
| `GUEST_HIDE_MODEL` | 1 | 不显示模型名 |
| `GUEST_PROMPT_NOTE` | 1 | 告诉他身边有人在看 |
| `GUEST_DELAYED_REPLY` | 1 | 按"他在忙的时间"晚一点回（忙的时候等到忙完，最多 30 分钟；平时 1–5 分钟） |
| `GUEST_DELAY_SCALE` | 1 | 等待时间乘上这个数（试玩用 0.02） |
| `TZ_NAME` | 服务器本地 | 算"今天"和忙碌时间用的时区，比如 `America/New_York` |
| `COOKIE_SECURE` | 1 | cookie 带 Secure |
| `DATA_DIR` | `./data` | 数据库放哪 |

不是聊天类网站的话，把 AI 那几项关掉，剩下的就是一把"两个密码、两种权限"的锁。

## 安全上要知道的

- 这是防"别人拿起你的手机随手翻"的**隐私屏**，不能代替"服务器不暴露在公网"。建议只在 Tailscale 之类的私有网络里访问。
- passcode 只有 4–6 位数字。在线有防瞎猜（连错 5 次等 60 秒），但如果有人拷走了你的数据库，离线很快就能试出来。
- 防瞎猜的计数是全局的：有人乱输的时候，你自己也要等一分钟。
- "现在是哪个模式"记在服务器上（按设备的 cookie），外人在浏览器里改 localStorage 切不回正常模式。
- 推送通知的文字会显示在锁屏上，这把锁管不到。

## 许可

[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)（署名-非商业性使用）：可以随便改、可以转发，但**要署名**、**不能商用**。

署名的写法，比如：

> 整站锁 + 外人模式 by [Sylvie0u0](https://github.com/Sylvie0u0/GuestMode)，CC BY-NC 4.0（有修改）

细节见 [LICENSE](LICENSE)。
