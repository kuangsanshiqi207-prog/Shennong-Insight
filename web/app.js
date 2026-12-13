/* ========== 神农智鉴 · 前端逻辑 ========== */
// API 基址：默认 /api（本地 dev_server.py）；接 FastAPI 时设为 "/v1"
const API = window.__API_BASE__ || "/api";
const PAGE_SIZE = 24;

const state = {
  herbs: { page: 0, q: "", tox: "", total: 0 },
  formulas: { page: 0, q: "", total: 0 },
  selection: null,
};

/* ---------- 登录态 ---------- */
const TOKEN_KEY = "sn_token";
const USER_KEY = "sn_user";

function getToken() { return localStorage.getItem(TOKEN_KEY) || ""; }
function currentUser() {
  try { return JSON.parse(localStorage.getItem(USER_KEY) || "null"); }
  catch { return null; }
}
function setAuth(token, user) {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
  renderAuth();
  switchHistory();
}
function clearAuth() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
  renderAuth();
  switchHistory();
}

function escapeHtml(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

/* ---------- 请求封装 ---------- */
function authHeaders(extra) {
  const h = Object.assign({}, extra || {});
  if (getToken()) h["Authorization"] = "Bearer " + getToken();
  return h;
}
async function apiGet(path) {
  const res = await fetch(API + path, { headers: authHeaders() });
  if (!res.ok) throw new Error("HTTP " + res.status);
  return res.json();
}
async function apiPost(path, body) {
  const res = await fetch(API + path, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error("HTTP " + res.status);
  return res.json();
}

/* 后端信封接口：解析 {code,message,data}，code!==0 抛带 message 的错误 */
async function envelopePost(path, body) {
  const res = await fetch(API + path, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(body || {}),
  });
  const json = await res.json().catch(() => ({}));
  if (!res.ok || json.code !== 0) throw new Error(json.message || json.error || "HTTP " + res.status);
  return json.data;
}
async function envelopeGet(path) {
  const res = await fetch(API + path, { headers: authHeaders() });
  const json = await res.json().catch(() => ({}));
  if (!res.ok || json.code !== 0) throw new Error(json.message || json.error || "HTTP " + res.status);
  return json.data;
}

/* ---------- Tab 切换 ---------- */
document.querySelectorAll(".tab").forEach((el) => {
  el.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((x) => x.classList.remove("active"));
    el.classList.add("active");
    document.getElementById("searchInput").placeholder = el.dataset.tab === "classics"
      ? "搜索古籍片段，如：甘草 蜜草" : "搜索药材，如：人参、桑叶、地黄";
    document.getElementById("tab-" + el.dataset.tab).classList.add("active");
    if (el.dataset.tab === "qa") qaHistory.scrollTop = qaHistory.scrollHeight;
  });
});

/* ---------- 顶部搜索 ---------- */
document.getElementById("searchBtn").addEventListener("click", doSearch);
document.getElementById("searchInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter") doSearch();
});
document.getElementById("libSearch").addEventListener("input", (e) => {
  state.herbs.q = e.target.value.trim();
  state.herbs.page = 0;
  loadHerbs();
});

function doSearch() {
  const q = document.getElementById("searchInput").value.trim();
  if (document.getElementById("tab-classics").classList.contains("active")) {
    document.getElementById("bookQuery").value = q;
    document.getElementById("bookForm").requestSubmit();
    return;
  }
  if (!q) return;
  document.querySelector('.tab[data-tab="library"]').click();
  document.getElementById("libSearch").value = q;
  state.herbs.q = q;
  state.herbs.page = 0;
  loadHerbs();
}

/* ---------- 药材库 ---------- */
async function loadHerbs() {
  const { page, q, tox } = state.herbs;
  const params = new URLSearchParams({
    q, page: String(page), size: String(PAGE_SIZE), tox,
  });
  try {
    const data = await apiGet("/herbs?" + params.toString());
    state.herbs.total = data.total;
    document.getElementById("herbCount").textContent = `共 ${data.total} 味药材`;
    renderHerbGrid(data.items);
    const totalPages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
    document.getElementById("pageInfo").textContent = `${page + 1} / ${totalPages}`;
    document.getElementById("prevPage").disabled = page <= 0;
    document.getElementById("nextPage").disabled = page + 1 >= totalPages;
  } catch (e) {
    document.getElementById("herbGrid").innerHTML = `<p class="muted">加载失败：${e.message}</p>`;
  }
}

function renderHerbGrid(items) {
  const grid = document.getElementById("herbGrid");
  if (!items.length) {
    grid.innerHTML = '<p class="muted">没有匹配的药材</p>';
    return;
  }
  grid.innerHTML = items.map((h) => `
    <div class="herb-card" data-id="${h.herb_id}">
      <div class="name">${h.name}</div>
      <div class="latin">${h.latin_name || ""}</div>
      <div class="tags">
        ${h.toxic ? `<span class="tag toxic">${h.toxicity || "有毒"}</span>`
                  : '<span class="tag safe">无毒</span>'}
        ${h.part ? `<span class="tag">${h.part}</span>` : ""}
        ${h.seasons && h.seasons.length ? `<span class="tag">${h.seasons.join("/")}采</span>` : ""}
      </div>
      <div class="desc">${(h.effects || []).join("、") || "暂无功效数据"}</div>
    </div>
  `).join("");
  grid.querySelectorAll(".herb-card").forEach((el) => {
    el.addEventListener("click", () => openHerb(el.dataset.id));
  });
}

document.getElementById("prevPage").addEventListener("click", () => {
  if (state.herbs.page > 0) { state.herbs.page--; loadHerbs(); }
});
document.getElementById("nextPage").addEventListener("click", () => {
  state.herbs.page++; loadHerbs();
});
document.getElementById("toxFilter").addEventListener("change", (e) => {
  state.herbs.tox = e.target.value;
  state.herbs.page = 0;
  loadHerbs();
});

/* ---------- 方剂 ---------- */
async function loadFormulas() {
  const { page, q } = state.formulas;
  const params = new URLSearchParams({ q, page: String(page), size: String(PAGE_SIZE) });
  try {
    const data = await apiGet("/formulas?" + params.toString());
    state.formulas.total = data.total;
    document.getElementById("formulaCount").textContent = `共 ${data.total} 个方剂`;
    const grid = document.getElementById("formulaGrid");
    if (!data.items.length) {
      grid.innerHTML = '<p class="muted">没有匹配的方剂</p>';
    } else {
      grid.innerHTML = data.items.map((f) => `
        <div class="formula-card" data-id="${f.formula_id}">
          <div class="name">${f.name}</div>
          <div class="comp">${(f.composition || []).slice(0, 6).join("、")}${(f.composition || []).length > 6 ? "…" : ""}</div>
          ${f.has_taboo ? `<div class="taboo">⚠ ${f.contraindications}</div>` : ""}
        </div>
      `).join("");
      grid.querySelectorAll(".formula-card").forEach((el) => {
        el.addEventListener("click", () => openFormula(el.dataset.id));
      });
    }
    const totalPages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
    document.getElementById("fPageInfo").textContent = `${page + 1} / ${totalPages}`;
    document.getElementById("fPrevPage").disabled = page <= 0;
    document.getElementById("fNextPage").disabled = page + 1 >= totalPages;
  } catch (e) {
    document.getElementById("formulaGrid").innerHTML = `<p class="muted">加载失败：${e.message}</p>`;
  }
}

document.getElementById("formulaSearch").addEventListener("input", (e) => {
  state.formulas.q = e.target.value.trim();
  state.formulas.page = 0;
  loadFormulas();
});
document.getElementById("fPrevPage").addEventListener("click", () => {
  if (state.formulas.page > 0) { state.formulas.page--; loadFormulas(); }
});
document.getElementById("fNextPage").addEventListener("click", () => {
  state.formulas.page++; loadFormulas();
});

/* ---------- 药材详情弹层 ---------- */
const modal = document.getElementById("modal");
const modalContent = document.getElementById("modalContent");
document.getElementById("modalClose").addEventListener("click", closeModal);
modal.querySelector(".modal-mask").addEventListener("click", closeModal);

function closeModal() { modal.classList.add("hidden"); }

async function openHerb(herbId) {
  try {
    const data = await apiGet("/herb/" + encodeURIComponent(herbId));
    selectSubject({kind: "herb", name: data.name, id: herbId});
    renderHerbDetail(data);
    modal.classList.remove("hidden");
  } catch (e) {
    alert("加载药材失败：" + e.message);
  }
}

function field(k, v) {
  if (v === null || v === undefined || v === "" || (Array.isArray(v) && !v.length)) return "";
  return `<div class="field"><span class="k">${k}</span><span class="v">${v}</span></div>`;
}

function chipList(arr) {
  if (!arr || !arr.length) return '<span class="muted">暂无数据</span>';
  return `<div class="chip-list">${arr.map((x) => `<span class="chip">${x}</span>`).join("")}</div>`;
}

function renderHerbDetail(h) {
  const formulas = h.related_formulas || [];
  modalContent.innerHTML = `
    <div class="detail-title">${h.name}</div>
    <div class="detail-latin">${h.latin_name || ""} ${h.plant ? "· 基原：" + h.plant : ""}</div>

    <div class="tags">
      ${h.toxic ? `<span class="tag toxic">${h.toxicity || "有毒"}</span>` : '<span class="tag safe">无毒</span>'}
      ${h.part ? `<span class="tag">${h.part}</span>` : ""}
      ${h.seasons && h.seasons.length ? `<span class="tag">${h.seasons.join("/")}采</span>` : ""}
    </div>

    <div class="detail-section">
      <h3>性味归经</h3>
      ${field("性味", h.nature)}
      ${field("归经", (h.meridian || []).join("、"))}
    </div>

    <div class="detail-section">
      <h3>功效</h3>
      ${chipList(h.effects)}
    </div>

    <div class="detail-section">
      <h3>主治</h3>
      ${chipList(h.indications)}
    </div>

    ${h.contraindications && h.contraindications.length ? `
    <div class="detail-section">
      <h3>禁忌</h3>
      ${chipList(h.contraindications)}
    </div>` : ""}

    <div class="detail-section">
      <h3>加工与贮存</h3>
      ${field("炮制", h.processing)}
      ${field("贮藏", h.storage)}
      ${field("采收", h.harvest)}
    </div>

    ${h.identification ? `
    <div class="detail-section">
      <h3>鉴别</h3>
      <p style="font-size:13px;color:#555;line-height:1.8">${h.identification}</p>
    </div>` : ""}

    <div class="detail-section">
      <h3>含该药的经典方剂（${formulas.length}）</h3>
      ${formulas.length ? formulas.slice(0, 10).map((f) => `
        <div class="field">
          <span class="v"><b>${f.name}</b></span>
          <div style="font-size:12px;color:#888">${f.indications || ""}</div>
        </div>`).join("") : '<span class="muted">暂无经典方剂</span>'}
    </div>

    <div class="detail-section">
      <h3>数据来源</h3>
      <p style="font-size:12px;color:#999">${h.source || ""}</p>
    </div>
  `;
}

async function openFormula(formulaId) {
  try {
    const f = await apiGet("/formula/" + encodeURIComponent(formulaId));
    selectSubject({kind: "formula", name: f.name, id: formulaId});
    modalContent.innerHTML = `
      <div class="detail-title">${f.name}</div>
      <div class="detail-latin">出处：${f.source || "—"}</div>

      <div class="detail-section">
        <h3>组成（${f.herb_count} 味）</h3>
        ${chipList((f.herb_list || []).map((x) => x.name))}
      </div>

      <div class="detail-section">
        <h3>功能与主治</h3>
        <p style="font-size:14px;line-height:1.8">${f.indications || "暂无"}</p>
      </div>

      ${f.contraindications ? `
      <div class="detail-section">
        <h3>注意</h3>
        <p style="color:var(--red);font-size:14px">${f.contraindications}</p>
      </div>` : ""}

      <div class="detail-section">
        <h3>数据来源</h3>
        <p style="font-size:12px;color:#999">${f.source || ""}</p>
      </div>
    `;
    modal.classList.remove("hidden");
  } catch (e) {
    alert("加载方剂失败：" + e.message);
  }
}

/* ---------- 识别 ---------- */
const dropZone = document.getElementById("dropZone");
const fileInput = document.getElementById("fileInput");
const preview = document.getElementById("preview");
const previewImg = document.getElementById("previewImg");
const recognizeBtn = document.getElementById("recognizeBtn");
const recognizeStatus = document.getElementById("recognizeStatus");
const recognizeResult = document.getElementById("recognizeResult");
let selectedFile = null;

dropZone.addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", (e) => {
  if (e.target.files.length) selectFile(e.target.files[0]);
});
["dragover", "dragenter"].forEach((ev) =>
  dropZone.addEventListener(ev, (e) => { e.preventDefault(); dropZone.style.borderColor = "#ff5000"; })
);
["dragleave", "drop"].forEach((ev) =>
  dropZone.addEventListener(ev, (e) => { e.preventDefault(); dropZone.style.borderColor = ""; })
);
dropZone.addEventListener("drop", (e) => {
  if (e.dataTransfer.files.length) selectFile(e.dataTransfer.files[0]);
});

function selectFile(file) {
  if (!file.type.startsWith("image/")) { alert("请选择图片文件"); return; }
  selectedFile = file;
  previewImg.src = URL.createObjectURL(file);
  preview.classList.remove("hidden");
  dropZone.classList.add("hidden");
  recognizeBtn.disabled = false;
  recognizeStatus.textContent = "";
}

document.getElementById("clearBtn").addEventListener("click", () => {
  selectedFile = null;
  fileInput.value = "";
  preview.classList.add("hidden");
  dropZone.classList.remove("hidden");
  recognizeBtn.disabled = true;
  recognizeResult.classList.add("hidden");
  recognizeStatus.textContent = "";
});

recognizeBtn.addEventListener("click", async () => {
  if (!selectedFile) return;
  recognizeBtn.disabled = true;
  recognizeStatus.textContent = "识别中…";

  const fd = new FormData();
  fd.append("files", selectedFile);
  fd.append("top_k", "3");

  try {
    const res = await fetch(API + "/recognize", {
      method: "POST",
      headers: authHeaders(),
      body: fd,
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok || json.code !== 0) {
      throw new Error(json.message || json.error || "HTTP " + res.status);
    }
    renderRecognizeResult(json);
    recognizeStatus.textContent = "";
  } catch (e) {
    recognizeStatus.textContent = "识别失败：" + e.message;
  } finally {
    recognizeBtn.disabled = false;
  }
});

function renderRecognizeResult(json) {
  const data = json.data || json;
  recognizeResult.classList.remove("hidden");

  if (data.refused) {
    recognizeResult.innerHTML = `
      <div class="upload-card">
        <h3 style="color:var(--red)">未能识别</h3>
        <p class="muted">原因：${data.reason || "置信度不足"}</p>
      </div>`;
    return;
  }

  const results = data.results || [];
  const card = data.card;

  recognizeResult.innerHTML = `
    <div class="section-head"><h2>识别结果</h2><span class="muted">耗时 ${data.latency_ms || 0} ms</span></div>
    <div class="grid">
      ${results.map((r, i) => `
        <div class="herb-card" data-herb="${r.herb_id || ""}">
          <div class="name">${r.name} ${i === 0 ? '<span class="tag">Top1</span>' : ""}</div>
          <div class="latin">${r.plant_id || ""}</div>
          <div class="desc">置信度 ${(r.confidence * 100).toFixed(1)}%</div>
        </div>
      `).join("")}
    </div>
    ${card ? `
      <div class="section-head" style="margin-top:28px"><h2>知识卡片</h2></div>
      <div class="upload-card" id="cardSlot"></div>
    ` : ""}
  `;

  if (card) {
    const slot = document.getElementById("cardSlot");
    slot.innerHTML = `
      <div class="detail-title">${card.name}</div>
      <div class="detail-latin">${card.latin_name || ""}</div>
      <div class="detail-section"><h3>功效</h3>${chipList(card.effects)}</div>
      <div class="detail-section"><h3>主治</h3>${chipList(card.indications)}</div>
      <button class="btn-ghost" id="openCardBtn">查看完整详情</button>
    `;
    document.getElementById("openCardBtn").addEventListener("click", () => openHerb(card.herb_id));
  }

  recognizeResult.querySelectorAll("[data-herb]").forEach((el) => {
    if (el.dataset.herb) el.addEventListener("click", () => openHerb(el.dataset.herb));
  });
}

/* ---------- 问答 ---------- */
const qaHistory = document.getElementById("qaHistory");
const qaInput = document.getElementById("qaInput");
document.getElementById("qaSend").addEventListener("click", askQuestion);
qaInput.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) askQuestion(); });

const defaultHint = qaInput.placeholder;
let storageKey;
function switchHistory() {
  const id = currentUser()?.user_id;
  const next = id ? "shennong.qa.v1.user." + id : "shennong.qa.v1";
  if (storageKey === next) return;
  storageKey = next;
  threads.clear();
  drafts.clear();
  pending.clear();
  qaInput.value = "";
  active = "free";
  restoreThreads();
}
window.addEventListener("storage", e => {
  if (e.key === USER_KEY || e.key === null) {
    renderAuth();
    switchHistory();
  }
});
const threads = new Map();
const drafts = new Map();
const pending = new Map();
const welcome = qaHistory.textContent.trim();
let active = "free";
function threadKey(subject) {
  if (!subject) return "free";
  return subject.kind === "formula" ? "formula:" + subject.id : "herb:" + subject.name;
}
function getThread(subject) {
  const key = threadKey(subject);
  if (!threads.has(key)) threads.set(key, {subject, turns: [], updated: 0});
  return threads.get(key);
}
function saveThreads() {
  try {
    const saved = [...threads.values()].filter(t => t.turns.length || threadKey(t.subject) === active);
    localStorage.setItem(storageKey, JSON.stringify({active, saved}));
  } catch {
    document.getElementById("qaStorage").textContent = "本地保存失败，当前修改仅在此页面有效";
  }
}
function restoreThreads() {
  getThread(null);
  try {
    const data = JSON.parse(localStorage.getItem(storageKey) || "null");
    for (const t of data?.saved || []) {
      if (Array.isArray(t.turns) && (!t.subject || ["herb","formula"].includes(t.subject.kind))) {
        threads.set(threadKey(t.subject), t);
      }
    }
    if (threads.has(data?.active)) active = data.active;
  } catch {
    document.getElementById("qaStorage").textContent = "无法读取浏览器历史";
  }
  selectSubject(threads.get(active).subject);
}
function renderThreads() {
  const list = document.getElementById("qaThreads");
  list.replaceChildren();
  const sorted = [...threads.values()].sort((a,b) => b.updated - a.updated);
  for (const t of [threads.get("free"), ...sorted.filter(t => t.subject)]) {
    const key = threadKey(t.subject);
    if (key !== active && t.subject && !t.turns.length && !pending.has(key)) continue;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.setAttribute("aria-pressed", String(key === active));
    const label = document.createElement("strong");
    label.textContent = t.subject ? (t.subject.kind === "formula" ? "方剂 · " : "药材 · ") + t.subject.name : "自由问答";
    const preview = document.createElement("small");
    preview.textContent = pending.get(key) || t.turns.at(-1)?.q || "开始提问";
    btn.append(label, preview);
    btn.onclick = () => selectSubject(t.subject);
    list.append(btn);
  }
}
function renderConversation() {
  const t = threads.get(active);
  qaHistory.replaceChildren();
  document.getElementById("qaTitle").textContent = t.subject?.name || "自由问答";
  document.getElementById("qaErase").disabled = !t.turns.length && !pending.has(active);
  if (!t.turns.length && !pending.has(active)) addQaMsg(t.subject ? "已选择" + t.subject.name + "，可以直接追问。" : welcome, "bot");
  for (const turn of t.turns) {
    addQaMsg(turn.q, "user");
    addQaMsg(turn.answer, "bot", turn.cite);
  }
  if (pending.has(active)) addQaMsg(pending.get(active), "user");
  const send = document.getElementById("qaSend");
  send.disabled = pending.has(active);
  send.textContent = send.disabled ? "检索中…" : "发送";
  renderThreads();
}
function selectSubject(subject) {
  drafts.set(active, qaInput.value);
  active = threadKey(subject);
  getThread(subject);
  qaInput.value = drafts.get(active) || "";
  state.selection = subject;
  saveThreads();
  renderConversation();
  document.getElementById("qaContext").hidden = !subject;
  const formula = subject?.kind === "formula";
  document.getElementById("qaKind").textContent = formula ? "当前方剂" : "当前药材";
  document.getElementById("qaName").textContent = subject?.name || "";
  document.getElementById("qaHint").textContent = formula ? "可追问组成、主治、注意事项和出处" : "可追问别名、归经、主治、禁忌等";
  qaInput.placeholder = !subject ? defaultHint : formula ? "例如：它由哪些药材组成？" : "例如：它有哪些别名？";
}
document.getElementById("qaClear").addEventListener("click", () => {
  selectSubject(null);
  qaInput.focus();
});

function addQaMsg(text, who, cite) {
  const div = document.createElement("div");
  div.className = "qa-msg " + who;
  div.textContent = text;
  if (cite) {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "查看参考来源";
    const source = document.createElement("div");
    source.textContent = cite;
    details.className = "cite";
    details.append(summary, source);
    div.appendChild(details);
  }
  qaHistory.appendChild(div);
  qaHistory.scrollTop = qaHistory.scrollHeight;
}

document.getElementById("qaErase").onclick = () => {
  const t = threads.get(active);
  if (!confirm("清空「" + (t.subject?.name || "自由问答") + "」的全部记录？其他会话不受影响。")) return;
  threads.delete(active);
  getThread(t.subject);
  pending.delete(active);
  drafts.delete(active);
  qaInput.value = "";
  saveThreads();
  renderConversation();
};

async function askQuestion() {
  const q = qaInput.value.trim();
  const key = active;
  if (!q || pending.has(key)) return;
  const origin = threads.get(key);
  const subject = origin.subject;
  pending.set(key, q);
  qaInput.value = "";
  renderConversation();
  let dest = origin;
  let turn;
  try {
    const res = await apiPost("/qa", {
      question: q,
      entry: subject?.kind === "herb" ? subject.name : origin.entry,
      formula_id: subject?.kind === "formula" ? subject.id : undefined,
    });
    if (threads.get(key) !== origin) return;
    const data = res.data || res;
    if (data.entry && subject?.kind === "herb" && subject.name !== data.entry) {
      dest = getThread({kind: "herb", name: data.entry});
    }
    if (!subject && data.entry) origin.entry = data.entry;
    const sources = (data.citations || []).map((c, i) =>
      typeof c === "string" ? c : "[" + (i + 1) + "] 《" + c.title + "》" + c.section + "\n" + c.snippet);
    turn = {q, answer:data.answer || "（无回答）", cite:sources.join("\n\n")};
  } catch (e) {
    turn = {q, answer:"问答服务暂不可用：" + e.message};
  }
  if (threads.get(key) !== origin) return;
  pending.delete(key);
  dest.turns.push(turn);
  dest.updated = Date.now();
  if (active === key && dest !== origin) selectSubject(dest.subject);
  else {
    saveThreads();
    if (active === key || threads.get(active) === dest) renderConversation();
    else renderThreads();
  }
}

/* ---------- 登录 / 注册 ---------- */
const authModal = document.getElementById("authModal");
const authForm = document.getElementById("authForm");
const authTitle = document.getElementById("authTitle");
const authNicknameRow = document.getElementById("authNicknameRow");
const authSubmit = document.getElementById("authSubmit");
const authSwitch = document.getElementById("authSwitch");
const authError = document.getElementById("authError");
let authMode = "login";

function renderAuth() {
  const area = document.getElementById("authArea");
  const user = currentUser();
  if (user && getToken()) {
    area.innerHTML = `
      <span class="user-name">${escapeHtml(user.nickname || user.account)}</span>
      <button type="button" class="auth-btn ghost" id="logoutBtn">退出</button>
    `;
    document.getElementById("logoutBtn").addEventListener("click", doLogout);
  } else {
    area.innerHTML = `
      <button type="button" class="auth-btn" id="loginBtn">登录</button>
      <button type="button" class="auth-btn ghost" id="registerBtn">注册</button>
    `;
    document.getElementById("loginBtn").addEventListener("click", () => openAuth("login"));
    document.getElementById("registerBtn").addEventListener("click", () => openAuth("register"));
  }
}

function openAuth(mode) {
  authMode = mode;
  const isLogin = mode === "login";
  authTitle.textContent = isLogin ? "登录" : "注册";
  authSubmit.textContent = isLogin ? "登录" : "注册并登录";
  authNicknameRow.classList.toggle("hidden", isLogin);
  authSwitch.textContent = isLogin ? "还没有账号？立即注册" : "已有账号？去登录";
  authError.classList.add("hidden");
  authError.textContent = "";
  authForm.reset();
  authModal.classList.remove("hidden");
  document.getElementById("authAccount").focus();
}

function closeAuth() { authModal.classList.add("hidden"); }

async function submitAuth(e) {
  e.preventDefault();
  const account = document.getElementById("authAccount").value.trim();
  const password = document.getElementById("authPassword").value;
  const nickname = document.getElementById("authNickname").value.trim();
  authError.classList.add("hidden");
  authSubmit.disabled = true;
  try {
    const payload = authMode === "login"
      ? { account, password }
      : { account, password, nickname: nickname || null };
    const data = await envelopePost(authMode === "login" ? "/auth/login" : "/auth/register", payload);
    setAuth(data.token, data.user);
    closeAuth();
  } catch (err) {
    authError.textContent = err.message;
    authError.classList.remove("hidden");
  } finally {
    authSubmit.disabled = false;
  }
}

async function doLogout() {
  try { await envelopePost("/auth/logout", {}); } catch (e) { /* token 已失效也照常清本地 */ }
  clearAuth();
}

async function restoreSession() {
  if (!getToken()) { renderAuth(); return; }
  try {
    const user = await envelopeGet("/auth/me");
    setAuth(getToken(), user);
  } catch (e) {
    clearAuth();
  }
}

document.getElementById("authClose").addEventListener("click", closeAuth);
authModal.querySelector(".modal-mask").addEventListener("click", closeAuth);
authSwitch.addEventListener("click", () => openAuth(authMode === "login" ? "register" : "login"));
authForm.addEventListener("submit", submitAuth);

/* ---------- 启动 ---------- */
renderAuth();
restoreSession().finally(switchHistory);
loadHerbs();
loadFormulas();
