"use strict";
const $ = (s) => document.querySelector(s);
const store = {
  get(k, d) { try { return localStorage.getItem(k) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch {} },
};

async function api(path, { method = "GET", body } = {}) {
  const r = await fetch(path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  const d = await r.json().catch(() => ({}));
  if (r.status === 401 && d.locked) { siteLock.show(); throw new Error("上锁了"); }
  if (!r.ok) throw new Error(d.error || `出错了（${r.status}）`);
  return d;
}

let toastTimer;
function toast(text) {
  const t = $("#toast");
  t.textContent = text; t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 2200);
}

// 点了要等的按钮：显示"……中"，结束后一定弹结果
async function busy(btn, label, fn) {
  const old = btn.textContent;
  btn.disabled = true; btn.textContent = label;
  try { const msg = await fn(); if (msg) toast(msg); }
  catch (err) { toast(err.message); }
  finally { btn.disabled = false; btn.textContent = old; }
}

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// ---------- 外人模式（前端这层只管藏；真正拦的是服务器） ----------
function isGuest() { return document.documentElement.dataset.guest === "1"; }
function setGuest(on) {
  if (on) document.documentElement.dataset.guest = "1"; else delete document.documentElement.dataset.guest;
  store.set("cgm-guest", on ? "1" : "0");
}

// ---------- 整站锁（数字键盘） ----------
// mode: unlock 解锁 · set 设新的（输两遍） · off 关锁前确认 · guestset 设外人 passcode · exit 退出外人模式
const siteLock = {
  mode: "unlock", code: "", len: 0, first: "", done: null,
  el: () => $("#site-lock"),
  dots() {
    const n = this.len || Math.max(4, this.code.length);
    $("#sl-dots").innerHTML = Array.from({ length: n }, (_, i) => `<i class="${i < this.code.length ? "on" : ""}"></i>`).join("");
    $("#sl-ok").hidden = !(this.mode === "set" && !this.len && this.code.length >= 4);
  },
  sub(t, err) { const s = $("#sl-sub"); s.textContent = t; s.classList.toggle("err", !!err); },
  open(mode, { len = 0, title = "输入 passcode", sub = "", cancel = false, done = null } = {}) {
    Object.assign(this, { mode, code: "", len, first: "", done });
    $("#sl-title").textContent = title;
    $("#sl-cancel").classList.toggle("ghost-key", !cancel);
    this.sub(sub);
    this.dots();
    this.el().hidden = false;
  },
  async show() {
    if (!this.el().hidden && this.mode === "unlock") return;
    let len = 0;
    try { len = (await fetch("/api/lock").then((r) => r.json())).len || 0; } catch {}
    this.open("unlock", { len });
  },
  close() { this.el().hidden = true; },
  shake(msg) {
    const d = $("#sl-dots");
    d.classList.remove("shake"); void d.offsetWidth; d.classList.add("shake");
    this.code = ""; this.dots(); this.sub(msg, true);
  },
  async submit() {
    const code = this.code;
    if (this.mode === "unlock") {
      try {
        const r = await fetch("/api/lock/unlock", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }) });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) return this.shake(d.error || "不对哦");
        setGuest(d.mode === "guest");
        try { sessionStorage.setItem("cgm-just-unlocked", "1"); } catch {}
        location.reload();                       // 整页重新载入：数据按新模式重新拿
      } catch { this.shake("连不上"); }
      return;
    }
    if (this.mode === "set") {
      if (!this.first) { this.first = code; this.code = ""; this.len = code.length; this.dots(); this.sub("再输一遍"); return; }
      if (code !== this.first) { this.first = ""; this.len = 0; return this.shake("两遍不一样，重新来"); }
      try { await api("/api/lock/set", { method: "POST", body: { code } }); this.close(); toast("锁好了，这台设备已经记住"); this.done?.(); }
      catch (err) { this.first = ""; this.len = 0; this.shake(err.message); }
      return;
    }
    if (this.mode === "off") {
      try { await api("/api/lock/settings", { method: "POST", body: { off: true, code } }); this.close(); toast("整站锁关掉了"); this.done?.(); }
      catch (err) { this.shake(err.message); }
      return;
    }
    if (this.mode === "guestset") {
      if (!this.first) { this.first = code; this.code = ""; this.dots(); this.sub("再输一遍"); return; }
      if (code !== this.first) { this.first = ""; return this.shake("两遍不一样，重新来"); }
      try { await api("/api/lock/guest", { method: "POST", body: { code } }); this.close(); toast("外人 passcode 设好了"); this.done?.(); }
      catch (err) { this.first = ""; this.shake(err.message); }
      return;
    }
    if (this.mode === "exit") {
      try {
        await api("/api/guest/exit", { method: "POST", body: { code } });
        setGuest(false);
        try { sessionStorage.setItem("cgm-just-unlocked", "1"); } catch {}
        location.reload();
      } catch (err) { this.shake(err.message); }
    }
  },
  key(k) {
    if (k === "cancel") { this.close(); return; }
    if (k === "del") { this.code = this.code.slice(0, -1); this.dots(); return; }
    if (k === "ok") { if (this.code.length >= 4) this.submit(); return; }
    if (this.code.length >= (this.len || 6)) return;
    this.code += k;
    if (this.code.length === 1 && $("#sl-sub").classList.contains("err")) this.sub("");
    this.dots();
    // 输满位数自动提交：正常的、外人的一样长，旁边的人看不出是哪个
    if (this.len && this.code.length === this.len) setTimeout(() => this.submit(), 120);
    else if (!this.len && this.mode === "set" && this.code.length === 6) setTimeout(() => this.submit(), 120);
  },
};
$("#sl-pad").addEventListener("click", (e) => { const b = e.target.closest("[data-k]"); if (b) siteLock.key(b.dataset.k); });
$("#sl-ok").addEventListener("click", () => siteLock.key("ok"));

// ---------- 聊天（演示：每 2.5 秒拉一次） ----------
let messages = [];
let pending = false;

function localDay(iso) { return new Date(iso).toLocaleDateString("zh-CN", { month: "long", day: "numeric", weekday: "short" }); }
function hhmm(iso) { return new Date(iso).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" }); }

function render() {
  const box = $("#chat");
  const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  let html = "", day = "";
  for (const m of messages) {
    const d = localDay(m.created_at);
    if (d !== day) { html += `<div class="day">${escapeHtml(d)}</div>`; day = d; }
    if (m.role === "assistant" && m.thoughts) html += `<button type="button" class="thought">💭 他想了想 <span>${escapeHtml(m.thoughts)}</span></button>`;
    html += `<div class="msg ${m.role}">${escapeHtml(m.content)}</div>`;
    html += `<div class="meta ${m.role}">${hhmm(m.created_at)}${m.model ? " · " + escapeHtml(m.model) : ""}</div>`;
  }
  if (pending && !isGuest()) html += `<div class="typing">他正在输入…</div>`;
  box.innerHTML = html;
  if (nearBottom) box.scrollTop = box.scrollHeight;
  setStatus();
}
$("#chat").addEventListener("click", (e) => { const t = e.target.closest(".thought"); if (t) t.classList.toggle("open"); });

// 外人模式里他不是一直在线：按他最后一条消息算"几分钟前在线"
function setStatus() {
  if (!isGuest()) { $("#status").textContent = pending ? "正在输入…" : "在线"; return; }
  const last = messages.filter((m) => m.role === "assistant").map((m) => new Date(m.created_at).getTime()).pop();
  if (!last) { $("#status").textContent = "离线"; return; }
  const min = Math.round((Date.now() - last) / 60000);
  $("#status").textContent = min < 2 ? "在线" : min < 60 ? `${min} 分钟前在线` : `上次在线 ${hhmm(new Date(last).toISOString())}`;
}

async function loadMessages() {
  try {
    const d = await api("/api/messages");
    const changed = JSON.stringify(d.messages) !== JSON.stringify(messages) || d.pending !== pending;
    messages = d.messages; pending = d.pending;
    if (changed) render(); else setStatus();
  } catch {}
}

$("#composer").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("#text").value.trim();
  if (!text) return;
  $("#text").value = "";
  try { const d = await api("/api/chat", { method: "POST", body: { text } }); messages.push(d.message); pending = true; render(); }
  catch (err) { toast(err.message); $("#text").value = text; }
});

// ---------- 他的记忆（外人模式里服务器会 403） ----------
$("#mem-btn").addEventListener("click", async () => {
  try {
    const d = await api("/api/secret");
    $("#mem-list").innerHTML = d.items.map((x) => `<li>${escapeHtml(x)}</li>`).join("");
    $("#mem").hidden = false;
  } catch (err) { toast(err.message); }
});
$("#mem-close").addEventListener("click", () => { $("#mem").hidden = true; });

// ---------- 设置 ----------
function chipRow(box, items, current, onPick) {
  box.innerHTML = items.map(([v, label]) => `<button type="button" data-v="${v}" class="${v === current ? "on" : ""}">${label}</button>`).join("");
  box.onclick = (e) => {
    const b = e.target.closest("[data-v]"); if (!b) return;
    box.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    onPick(b.dataset.v);
  };
}

async function openSettings() {
  $("#sheet").hidden = false;
  try {
    const s = await api("/api/settings");
    applyTheme(s.theme);
    chipRow($("#theme-chips"), [["light", "浅色"], ["dark", "深色"]], s.theme, async (v) => {
      applyTheme(v);
      try { await api("/api/settings", { method: "PUT", body: { theme: v } }); } catch (err) { toast(err.message); }
    });
  } catch {}
  if (!isGuest()) loadLockCard();
}
function applyTheme(t) { document.documentElement.dataset.theme = t; store.set("cgm-theme", t); }
$("#set-btn").addEventListener("click", openSettings);
$("#sheet-close").addEventListener("click", () => { $("#sheet").hidden = true; });

let lockLen = 0;
async function loadLockCard() {
  let s;
  try { s = await api("/api/lock"); } catch { return; }
  lockLen = s.set ? s.len : 0;
  $("#lock-state").textContent = s.set
    ? `已经锁上了（${s.len} 位）。没解锁的设备只能看到数字键盘。现在记住的设备：${s.devices ?? "—"} 台。`
    : "现在没上锁：谁打开都能看到。设一个 passcode 以后，每台设备第一次打开要输一次。";
  $("#lock-setbtn").textContent = s.set ? "换一个 passcode" : "设一个 passcode";
  $("#lock-on").hidden = $("#lock-on2").hidden = !s.set;
  $("#lock-every").checked = store.get("cgm-lock-every", "0") === "1";
  chipRow($("#lock-days"), [["1", "1 天"], ["7", "7 天"], ["30", "30 天"], ["90", "90 天"]], String(s.days), async (v) => {
    try { await api("/api/lock/settings", { method: "POST", body: { days: Number(v) } }); toast(`记住 ${v} 天`); } catch (err) { toast(err.message); }
  });
  $("#guest-code").textContent = s.guest_set ? "换外人 passcode" : "设外人 passcode";
  $("#guest-code-off").hidden = !s.guest_set;
  $("#guest-state").textContent = !s.set ? "要先设上面的 passcode（出来的时候要输）。"
    : s.guest_set ? "打开时输外人 passcode 也能直接进外人模式。" : "还没设外人 passcode：现在只能用下面的按钮进。";
  loadBusy();
}

$("#lock-setbtn").addEventListener("click", () => siteLock.open("set", { title: "设 passcode", sub: "4–6 位数字", cancel: true, done: loadLockCard }));
$("#lock-off").addEventListener("click", () => siteLock.open("off", { len: lockLen, title: "关掉整站锁", sub: "输入正常的 passcode 确认", cancel: true, done: loadLockCard }));
$("#lock-logout").addEventListener("click", (e) => busy(e.currentTarget, "……中", async () => {
  await api("/api/lock/settings", { method: "POST", body: { logout_others: true } });
  await loadLockCard();
  return "其他设备下次打开要重新输";
}));
$("#lock-every").addEventListener("change", (e) => {
  store.set("cgm-lock-every", e.target.checked ? "1" : "0");
  toast(e.target.checked ? "这台设备每次打开都要输" : "记住的时候不用输了");
});
$("#guest-enter").addEventListener("click", (e) => busy(e.currentTarget, "……中", async () => {
  await api("/api/guest/enter", { method: "POST" });
  setGuest(true);
  location.reload();
}));
$("#guest-code").addEventListener("click", () => {
  if (!lockLen) { toast("要先设上面的 passcode"); return; }
  siteLock.open("guestset", { len: lockLen, title: "外人 passcode", sub: `${lockLen} 位数字，和正常的不一样`, cancel: true, done: loadLockCard });
});
$("#guest-code-off").addEventListener("click", (e) => busy(e.currentTarget, "……中", async () => {
  await api("/api/lock/guest", { method: "POST", body: { off: true } });
  await loadLockCard();
  return "外人 passcode 删掉了";
}));
$("#guest-exit").addEventListener("click", async () => {
  let len = 0;
  try { len = (await api("/api/lock")).len || 0; } catch {}
  siteLock.open("exit", { len, title: "退出外人模式", sub: "输入正常的 passcode", cancel: true });
});

// 他在忙的时间
let busyRows = [];
async function loadBusy() {
  try { busyRows = (await api("/api/guest/busy")).blocks || []; } catch { busyRows = []; }
  renderBusy();
}
function renderBusy() {
  const box = $("#busy-rows");
  box.innerHTML = busyRows.length ? "" : `<p class="small">还没有：外人模式里他都是 1–5 分钟回。</p>`;
  busyRows.forEach((b, i) => {
    const row = document.createElement("div");
    row.className = "busy-row";
    row.innerHTML = `<select data-k="days"><option value="weekday">工作日</option><option value="weekend">周末</option><option value="daily">每天</option></select>` +
      `<input data-k="start" type="time" step="300"><span>–</span><input data-k="end" type="time" step="300">` +
      `<input data-k="label" placeholder="在干嘛（上班）" maxlength="12"><button type="button" class="busy-del" aria-label="删掉">✕</button>`;
    for (const k of ["days", "start", "end", "label"]) row.querySelector(`[data-k="${k}"]`).value = b[k] || "";
    row.addEventListener("change", (e) => { const k = e.target.dataset.k; if (k) { busyRows[i][k] = e.target.value; saveBusy(); } });
    row.querySelector(".busy-del").addEventListener("click", () => { busyRows.splice(i, 1); renderBusy(); saveBusy(); });
    box.appendChild(row);
  });
}
async function saveBusy() {
  try { busyRows = (await api("/api/guest/busy", { method: "PUT", body: { blocks: busyRows } })).blocks; } catch (err) { toast(err.message); }
}
$("#busy-add").addEventListener("click", () => { busyRows.push({ days: "weekday", start: "09:00", end: "17:00", label: "" }); renderBusy(); saveBusy(); });

// ---------- "每次打开都要输"：离开 10 分钟回来也弹键盘 ----------
let hiddenAt = 0;
document.addEventListener("visibilitychange", async () => {
  if (document.hidden) { hiddenAt = Date.now(); return; }
  if (hiddenAt && Date.now() - hiddenAt > 10 * 60 * 1000 && store.get("cgm-lock-every", "0") === "1") {
    try { const l = await api("/api/lock"); if (l.set) siteLock.open("unlock", { len: l.len }); } catch {}
  }
  loadMessages();
});

// ---------- 启动 ----------
(async function init() {
  let l = {};
  try { l = await fetch("/api/lock").then((r) => r.json()); } catch {}
  setGuest(!!(l.ok && l.mode === "guest"));      // 以服务器说的为准
  if (l.set && !l.ok) { siteLock.open("unlock", { len: l.len }); return; }   // 没解锁：只给键盘，别的都不加载
  let just = false;
  try { just = sessionStorage.getItem("cgm-just-unlocked") === "1"; sessionStorage.removeItem("cgm-just-unlocked"); } catch {}
  if (l.set && !just && store.get("cgm-lock-every", "0") === "1") { siteLock.open("unlock", { len: l.len }); return; }   // 输完会重新载入
  await loadMessages();
  render();
  setInterval(loadMessages, 2500);
})();
