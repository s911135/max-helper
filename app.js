const PASS_GUEST = "8888";
const PASS_OWNER = "9999";
const ROLE_KEY = "max_helper_role_v1";
const API_KEY_STORE = "max_helper_gemini_key_v1";

window.addEventListener("DOMContentLoaded", function() {
  const r = localStorage.getItem(ROLE_KEY);
  if (r === "owner" || r === "guest") applyRole(r);
  const k = localStorage.getItem(API_KEY_STORE);
  if (k) document.getElementById("gemini-key-input").value = k;
  loadData();
});

function handleLogin() {
  const v = document.getElementById("pass-input").value.trim();
  if (v === PASS_OWNER || v === PASS_GUEST) {
    const role = v === PASS_OWNER ? "owner" : "guest";
    localStorage.setItem(ROLE_KEY, role);
    applyRole(role);
  } else {
    document.getElementById("login-err").textContent = "通行碼錯誤，請重新輸入";
  }
}

function applyRole(role) {
  document.getElementById("login-screen").style.display = "none";
  const b = document.getElementById("role-badge");
  b.textContent = role === "owner" ? "主人模式" : "訪客模式";
  b.style.color = role === "owner" ? "#38bdf8" : "#94a3b8";
  document.querySelectorAll(".owner-only").forEach(el => el.style.display = role === "owner" ? "inline-block" : "none");
}

function handleLogout() { localStorage.removeItem(ROLE_KEY); location.reload(); }
function switchTab(idx) {
  document.querySelectorAll(".tab-btn").forEach((b, i) => b.classList.toggle("active", i === idx));
  document.querySelectorAll(".page").forEach((p, i) => p.classList.toggle("active", i === idx));
}

async function loadData() {
  try {
    const res = await fetch("./data.json?t=" + Date.now());
    const data = await res.json();
    document.getElementById("updated-at").textContent = "更新：" + (data.updated_at || "--");
    const sEl = document.getElementById("stock-list");
    sEl.innerHTML = (data.stocks && data.stocks.length) ? data.stocks.map(s => `<div class="stock-row"><div><div class="stock-name">${s.name}</div><div class="stock-code">${s.code}</div></div><div><div class="stock-price ${s.trend}">${s.price}</div><div class="stock-chg ${s.trend}">${s.change_text}</div></div></div>`).join("") : "尚無報價資料";
    const nEl = document.getElementById("news-list");
    nEl.innerHTML = (data.news && data.news.length) ? data.news.map(n => `<div class="card"><div class="news-meta"><span>${n.source}</span><span>${n.time}</span></div><div class="news-title">${n.title}</div><div class="news-oneliner">${n.oneliner}</div><ul class="news-bullets">${(n.bullets||[]).map(b=>`<li>${b}</li>`).join("")}</ul><a class="news-link" href="${n.url}" target="_blank">閱讀原始報導 →</a></div>`).join("") : "";
  } catch (e) { document.getElementById("updated-at").textContent = "資料讀取失敗"; }
}

function saveApiKey() {
  const k = document.getElementById("gemini-key-input").value.trim();
  if (k) { localStorage.setItem(API_KEY_STORE, k); alert("已儲存至本機瀏覽器！"); }
}

async function sendChat() {
  const inp = document.getElementById("chat-input");
  const text = inp.value.trim();
  const key = localStorage.getItem(API_KEY_STORE) || document.getElementById("gemini-key-input").value.trim();
  if (!text) return;
  if (!key) { alert("請先儲存 Google API 金鑰！"); return; }
  appendMsg(text, "user"); inp.value = "";
  const ld = appendMsg("思考中...", "ai");
  const host = ["generativelanguage", "googleapis", "com"].join(".");
  const url = "https://" + host + "/v1beta/models/gemini-2.5-flash:generateContent?key=" + encodeURIComponent(key);
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ systemInstruction: { parts: [{ text: "你是 MaX 的私人隨身助手，請用繁體中文、台灣日常聊天口吻簡潔回答。" }] }, contents: [{ role: "user", parts: [{ text }] }] }) });
    const j = await r.json();
    ld.textContent = j?.candidates?.[0]?.content?.parts?.[0]?.text || "無法取得回覆，請確認金鑰。";
  } catch (err) { ld.textContent = "連線錯誤：" + err.message; }
}

function appendMsg(t, w) {
  const box = document.getElementById("chat-box");
  const d = document.createElement("div");
  d.className = "msg " + w; d.textContent = t; box.appendChild(d); box.scrollTop = box.scrollHeight; return d;
}
