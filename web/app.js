/* ========== 神农智鉴 · 前端逻辑 ========== */
// API 基址：默认 /api（本地 dev_server.py）；接 FastAPI 时设为 "/v1"
const API = window.__API_BASE__ || "/api";
const PAGE_SIZE = 24;

const state = {
  herbs: { page: 0, q: "", tox: "", total: 0 },
  formulas: { page: 0, q: "", total: 0 },
  selection: null,
};
// 识别建立的上下文与最近点开的卡片挂在“当前对话线程”上，各窗口独立；仅作追问回落，不锁死对话。
// 置信度达标（Top1 ≥ HIGH_CONF）自动单拿；否则让用户从 Top3 中点选一个作追问对象
const HIGH_CONF = 0.80;
function currentThread() { return threads.get(active); }
function renderRecogCtx() {
  const bar = document.getElementById("qaRecogCtx");
  if (!bar) return;
  const recog = currentThread()?.recog || null;
  bar.hidden = !recog;
  if (!recog) return;
  document.getElementById("qaRecogLabel").textContent = "📷 识别上下文"; // 固定展示识别结果，不随每轮提问切换
  document.getElementById("qaRecogName").textContent = recog.name || "";
  document.getElementById("qaRecogConf").textContent = recog.llm
    ? "· 大模型识别" + (recog.hasKg === false ? " · 未关联到知识图谱" : "")
    : (recog.confidence != null ? "· 置信度 " + (recog.confidence * 100).toFixed(1) + "%" : "") + (recog.hasKg === false ? " · 未关联到知识图谱" : "");
  const img = document.getElementById("qaRecogImg");
  if (recog.thumb) { img.src = recog.thumb; img.hidden = false; } else img.hidden = true;
}
function clearRecogCtx() {
  const t = currentThread();
  if (t) { t.context_id = null; t.entry = null; t.recog = null; }
  renderRecogCtx();
}
function applyRecogContext(data, cand, thumb) {
  const name = (cand && (cand.herb_name || cand.name)) || "";
  const t = currentThread();
  if (!t) return;
  if (data && data.context_id) t.context_id = data.context_id;
  if (name) t.entry = name;
  t.recog = {
    name,
    confidence: cand && cand.confidence != null ? cand.confidence : null,
    llm: !!(data && data.llm_fallback),
    hasKg: !!(cand && cand.herb_id),
    thumb: thumb || "",
  };
  renderRecogCtx();
}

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
    <div class="herb-card" data-id="${escapeHtml(h.herb_id)}">
      <div class="name">${escapeHtml(h.name)}</div>
      <div class="latin">${escapeHtml(h.latin_name || "")}</div>
      <div class="tags">
        ${h.toxic ? `<span class="tag toxic">${escapeHtml(h.toxicity || "有毒")}</span>`
                  : '<span class="tag safe">无毒</span>'}
        ${h.part ? `<span class="tag">${escapeHtml(h.part)}</span>` : ""}
        ${h.seasons && h.seasons.length ? `<span class="tag">${escapeHtml(h.seasons.join("/"))}采</span>` : ""}
      </div>
      <div class="desc">${escapeHtml((h.effects || []).join("、") || "暂无功效数据")}</div>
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
        <div class="formula-card" data-id="${escapeHtml(f.formula_id)}">
          <div class="name">${escapeHtml(f.name)}</div>
          <div class="comp">${escapeHtml((f.composition || []).slice(0, 6).join("、"))}${(f.composition || []).length > 6 ? "…" : ""}</div>
          ${f.has_taboo ? `<div class="taboo">⚠ ${escapeHtml(f.contraindications)}</div>` : ""}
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
    // 点卡片只看详情，并记为软提示（问题未明写药名时才生效），不再切线程/定死药材。
    const t = currentThread();
    if (t && data.name) t.entry = data.name;
    renderHerbDetail(data);
    modal.classList.remove("hidden");
  } catch (e) {
    alert("加载药材失败：" + e.message);
  }
}

function field(k, v) {
  if (v === null || v === undefined || v === "" || (Array.isArray(v) && !v.length)) return "";
  return `<div class="field"><span class="k">${escapeHtml(k)}</span><span class="v">${escapeHtml(v)}</span></div>`;
}

function chipList(arr) {
  if (!arr || !arr.length) return '<span class="muted">暂无数据</span>';
  return `<div class="chip-list">${arr.map((x) => `<span class="chip">${escapeHtml(x)}</span>`).join("")}</div>`;
}

/* 毒性提示：单列一行，按毒性等级给出醒目警示。
   等级文案直接取自知识图谱的 toxicity 字段，不额外编造属性。 */
function toxRow(c) {
  const level = String(c.toxicity || "").trim();
  if (!c.toxic) {
    return `<div class="tox-row safe">
      <span class="tox-icon">✔</span>
      <span class="tox-level">毒性：无毒</span>
    </div>`;
  }
  const isHigh = level.includes("大毒");
  const isLow = level.includes("小毒");
  const cls = isHigh ? "danger-high" : isLow ? "danger-low" : "danger-mid";
  const hint = isHigh
    ? "大毒，内服须严格炮制并遵医嘱，切勿自行服用"
    : isLow
      ? "小毒，不宜过量或长期服用"
      : "有毒，内服须炮制并遵医嘱";
  return `<div class="tox-row ${cls}">
    <span class="tox-icon">⚠</span>
    <span class="tox-level">毒性：${escapeHtml(level || "有毒")}</span>
    <span class="tox-hint">${escapeHtml(hint)}</span>
  </div>`;
}

/* 同一植物的其它入药部位：识别只给植物名时，把全部候选摆出来，供用户选择。 */
function plantPartsBlock(c) {
  const list = (c.plant_herbs || []).filter((x) => x && x.herb_id);
  if (list.length < 2) return "";
  const items = list.map((x) => {
    const label = escapeHtml(x.herb || "") + (x.part ? `（${escapeHtml(x.part)}）` : "");
    return x.current
      ? `<span class="plant-part current">${label}</span>`
      : `<button type="button" class="plant-part" data-plant-herb="${escapeHtml(x.herb_id)}">${label}</button>`;
  }).join("");
  return `<div class="plant-parts">
    <div class="plant-parts-title">同一植物的入药部位（${list.length}）</div>
    <div class="plant-parts-list">${items}</div>
    <div class="plant-parts-hint">识别只给出植物名、无法确定药用部位时，以上为该植物的全部可能，点击查看对应药材。</div>
  </div>`;
}

function bindPlantParts(root, handler) {
  if (!root) return;
  const onPick = typeof handler === "function" ? handler : openHerb;
  root.querySelectorAll("[data-plant-herb]").forEach((el) => {
    el.addEventListener("click", () => onPick(el.dataset.plantHerb));
  });
}

function renderHerbDetail(h) {
  const formulas = h.related_formulas || [];
  modalContent.innerHTML = `
    ${h.image ? `<div class="detail-image"><img src="${escapeHtml(h.image)}" alt="${escapeHtml(h.name)}" loading="lazy"></div>` : ""}
    <div class="detail-title">${escapeHtml(h.name)}</div>
    <div class="detail-latin">${escapeHtml(h.latin_name || "")} ${h.plant ? "· 基原：" + escapeHtml(h.plant) : ""}</div>

    ${toxRow(h)}

    <div class="tags">
      ${h.part ? `<span class="tag">${escapeHtml(h.part)}</span>` : ""}
      ${h.seasons && h.seasons.length ? `<span class="tag">${escapeHtml(h.seasons.join("/"))}采</span>` : ""}
    </div>

    ${plantPartsBlock(h)}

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
      <p style="font-size:13px;color:#555;line-height:1.8">${escapeHtml(h.identification)}</p>
    </div>` : ""}

    <div class="detail-section">
      <h3>含该药的经典方剂（${formulas.length}）</h3>
      ${formulas.length ? formulas.slice(0, 10).map((f) => `
        <div class="field">
          <span class="v"><b>${escapeHtml(f.name)}</b></span>
          <div style="font-size:12px;color:#888">${escapeHtml(f.indications || "")}</div>
        </div>`).join("") : '<span class="muted">暂无经典方剂</span>'}
    </div>

    <div class="detail-section">
      <h3>数据来源</h3>
      <p style="font-size:12px;color:#999">${escapeHtml(h.source || "")}</p>
    </div>
  `;
  bindPlantParts(modalContent);
}

async function openFormula(formulaId) {
  try {
    const f = await apiGet("/formula/" + encodeURIComponent(formulaId));
    const t = currentThread();
    if (t && f.name) t.entry = f.name;
    modalContent.innerHTML = `
      <div class="detail-title">${escapeHtml(f.name)}</div>
      <div class="detail-latin">出处：${escapeHtml(f.source || "—")}</div>

      <div class="detail-section">
        <h3>组成（${f.herb_count} 味）</h3>
        ${chipList((f.herb_list || []).map((x) => x.name))}
      </div>

      <div class="detail-section">
        <h3>功能与主治</h3>
        <p style="font-size:14px;line-height:1.8">${escapeHtml(f.indications || "暂无")}</p>
      </div>

      ${f.contraindications ? `
      <div class="detail-section">
        <h3>注意</h3>
        <p style="color:var(--red);font-size:14px">${escapeHtml(f.contraindications)}</p>
      </div>` : ""}

      <div class="detail-section">
        <h3>数据来源</h3>
        <p style="font-size:12px;color:#999">${escapeHtml(f.source || "")}</p>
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
const previewThumbs = document.getElementById("previewThumbs");
const recognizeBtn = document.getElementById("recognizeBtn");
const recognizeStatus = document.getElementById("recognizeStatus");
const recognizeResult = document.getElementById("recognizeResult");
let selectedFiles = [];

const MAX_FILES = 4;

dropZone.addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", (e) => {
  if (e.target.files.length) addFiles(e.target.files);
});
["dragover", "dragenter"].forEach((ev) =>
  dropZone.addEventListener(ev, (e) => { e.preventDefault(); dropZone.style.borderColor = "#ff5000"; })
);
["dragleave", "drop"].forEach((ev) =>
  dropZone.addEventListener(ev, (e) => { e.preventDefault(); dropZone.style.borderColor = ""; })
);
dropZone.addEventListener("drop", (e) => {
  if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
});

function addFiles(list) {
  for (const file of list) {
    if (!file.type.startsWith("image/")) { alert("请选择图片文件"); continue; }
    if (selectedFiles.length >= MAX_FILES) { alert("最多上传 " + MAX_FILES + " 张图片"); break; }
    selectedFiles.push(file);
  }
  renderThumbs();
}

function renderThumbs() {
  previewThumbs.innerHTML = "";
  selectedFiles.forEach((file, i) => {
    const d = document.createElement("div");
    d.className = "thumb";
    const img = document.createElement("img");
    img.src = URL.createObjectURL(file);
    img.alt = "预览";
    const x = document.createElement("button");
    x.type = "button";
    x.className = "x";
    x.textContent = "×";
    x.addEventListener("click", () => { selectedFiles.splice(i, 1); renderThumbs(); });
    d.append(img, x);
    previewThumbs.appendChild(d);
  });
  preview.classList.toggle("hidden", selectedFiles.length === 0);
  recognizeBtn.disabled = selectedFiles.length === 0;
  recognizeStatus.textContent = "";
}

document.getElementById("clearBtn").addEventListener("click", () => {
  selectedFiles = [];
  fileInput.value = "";
  renderThumbs();
  recognizeResult.classList.add("hidden");
});

recognizeBtn.addEventListener("click", async () => {
  if (!selectedFiles.length) return;
  recognizeBtn.disabled = true;
  recognizeStatus.textContent = "识别中…";

  const fd = new FormData();
  selectedFiles.forEach((f) => fd.append("files", f));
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
    clearRecogCtx();
    recognizeResult.innerHTML = `
      <div class="upload-card">
        <h3 style="color:var(--red)">未能识别</h3>
        <p class="muted">原因：${data.reason || "置信度不足"}</p>
      </div>`;
    return;
  }

  const results = data.results || [];
  const card = data.card;
  const thumb = (previewThumbs.querySelector("img") || {}).src || "";
  const top1 = results[0];
  if (top1 && top1.confidence >= HIGH_CONF) {
    applyRecogContext(data, top1, thumb);   // 高置信：自动单拿 Top1
  } else {
    // 低置信：保留本次识别会话，候选待用户点选后再定为追问对象
    const t = currentThread();
    if (t) {
      if (data.context_id) t.context_id = data.context_id;
      t.entry = null;
      t.recog = null;
    }
    renderRecogCtx();
  }

  let selectedCand = 0;
  const cardCache = new Map();
  if (card && card.herb_id) cardCache.set(card.herb_id, card);

  recognizeResult.innerHTML = `
    <div class="section-head"><h2>识别结果</h2><span class="muted">耗时 ${data.latency_ms || 0} ms · 点击候选可切换知识卡片并设为追问对象</span></div>
    <div class="grid">
      ${results.map((r, i) => `
        <div class="herb-card recog-cand${i === 0 ? " selected" : ""}${r.herb_id ? "" : " no-kg"}" data-cand="${i}" tabindex="0" role="button" aria-pressed="${i === 0}">
          <div class="name">${escapeHtml(r.name)} ${i === 0 ? (data.llm_fallback ? '<span class="tag">大模型识别</span>' : '<span class="tag">Top1</span>') : ""} ${r.herb_id ? "" : '<span class="tag tag-nokg">无图谱</span>'}</div>
          <div class="latin">${escapeHtml(r.plant_id || "")}</div>
          ${r.herb_name && r.herb_name !== r.name ? `<div class="desc" style="color:#ac3c00;font-weight:600;">对应药材：${escapeHtml(r.herb_name)}${r.part ? "（" + escapeHtml(r.part) + "）" : ""} · 识别植物「${escapeHtml(r.name)}」在图谱中以药材名「${escapeHtml(r.herb_name)}」建卡，并非检索错误</div>` : ""}
          <div class="desc">${data.llm_fallback ? "由视觉大模型识别" : "置信度 " + (r.confidence * 100).toFixed(1) + "%"}</div>
        </div>
      `).join("")}
    </div>
    <div id="partsSlot"></div>
    <div class="section-head" style="margin-top:28px"><h2>知识卡片</h2><span class="muted" id="cardFor"></span></div>
    <div class="upload-card" id="cardSlot"></div>
  `;

  const slot = document.getElementById("cardSlot");
  const cardFor = document.getElementById("cardFor");
  const partsSlot = document.getElementById("partsSlot");
  let slotToken = 0;
  let currentParts = [];
  function noKgHtml(r) {
    return `
      <div style="border:1px dashed #e5b98a;background:#fdf6ee;border-radius:12px;padding:16px;">
        <div class="detail-title" style="color:#94401a;">${escapeHtml(r.name)} 未关联到知识图谱</div>
        <p class="muted" style="margin:8px 0 0;">该候选（置信度 ${(r.confidence * 100).toFixed(1)}%）暂无图谱卡片，无法展示性味归经、功效主治等结构化信息。${i0Note(r)}问答将按药名检索古籍条目；图谱类问题可能无法核实，请以古籍原文为准。</p>
      </div>`;
  }
  function i0Note(r) {
    return (results[0] && r.name === results[0].name && results[0].confidence >= HIGH_CONF)
      ? "该候选为置信度最高的识别结果，已自动进入问答上下文（问答页会显示识别图片、药名与置信度）。"
      : "点击候选即可将其设为问答追问对象；也可以在问题中直接写明药名。";
  }
  function cardHtml(c, r) {
    const plantName = (r && r.name) || c.plant || "";
    const isMapped = plantName && c.name && plantName !== c.name;
    const alias = isMapped
      ? `<div style="border:1px solid #f0c9a6;background:#fdf3e7;border-radius:10px;padding:10px 14px;margin:10px 0;font-size:13px;line-height:1.7;color:#7a3a12;">📌 <b>名实对应说明：</b>识别植物「${escapeHtml(plantName)}」在知识图谱中对应药材「${escapeHtml(c.name)}」${c.part ? "（药用部位：" + escapeHtml(c.part) + "）" : ""}${c.plant ? "，基原植物：" + escapeHtml(c.plant) : ""}。植物的学名/通用名与药材名不同是正常对应关系（例如玉兰的花蕾入药称“辛夷”），下方展示的是该药材的图谱卡片，并非检索错误。</div>`
      : (c.plant && c.name && c.plant !== c.name
        ? `<div class="detail-latin" style="color:#ac3c00;">基原植物：${escapeHtml(c.plant)} · 药材：${escapeHtml(c.name)}${c.part ? "（" + escapeHtml(c.part) + "）" : ""}</div>` : "");
    const formulas = c.related_formulas || [];
    return `
      ${c.image ? `<div class="detail-image"><img src="${escapeHtml(c.image)}" alt="${escapeHtml(c.name)}" loading="lazy"></div>` : ""}
      <div class="detail-title">${escapeHtml(c.name)}</div>
      <div class="detail-latin">${escapeHtml(c.latin_name || "")} ${c.plant ? "· 基原：" + escapeHtml(c.plant) : ""}</div>
      ${alias}
      ${toxRow(c)}
      <div class="tags">
        ${c.part ? `<span class="tag">${escapeHtml(c.part)}</span>` : ""}
        ${c.seasons && c.seasons.length ? `<span class="tag">${escapeHtml(c.seasons.join("/"))}采</span>` : ""}
      </div>
      <div class="detail-section"><h3>性味归经</h3>
        ${field("性味", c.nature)}
        ${field("归经", (c.meridian || []).join("、"))}
      </div>
      <div class="detail-section"><h3>功效</h3>${chipList(c.effects)}</div>
      <div class="detail-section"><h3>主治</h3>${chipList(c.indications)}</div>
      ${c.contraindications && c.contraindications.length ? `<div class="detail-section"><h3>禁忌</h3>${chipList(c.contraindications)}</div>` : ""}
      <div class="detail-section"><h3>加工与贮存</h3>
        ${field("炮制", c.processing)}
        ${field("贮藏", c.storage)}
        ${field("采收", c.harvest)}
      </div>
      ${c.identification ? `<div class="detail-section"><h3>鉴别 / 性状</h3><p style="font-size:13px;color:#555;line-height:1.8">${escapeHtml(c.identification)}</p></div>` : ""}
      ${formulas.length ? `<div class="detail-section"><h3>含该药的经典方剂（${formulas.length}）</h3>${formulas.slice(0,10).map(f=>`<div class="field"><span class="v"><b>${escapeHtml(f.name)}</b></span><div style="font-size:12px;color:#888">${escapeHtml(f.indications || "")}</div></div>`).join("")}</div>` : ""}
      ${c.source ? `<div class="detail-section"><h3>数据来源</h3><p style="font-size:12px;color:#999">${escapeHtml(c.source)}</p></div>` : ""}
      <button class="btn-ghost" id="openCardBtn">查看完整详情</button>
    `;
  }
  function bindOpenCard(herbId) {
    const btn = document.getElementById("openCardBtn");
    if (btn) btn.addEventListener("click", () => openHerb(herbId));
  }

  /* 部位选择栏固定在识别结果下方；点部位就地换卡，不弹新窗口 */
  function renderParts(card) {
    if (!partsSlot) return;
    const list = (card && card.plant_herbs) || [];
    if (list.length >= 2) currentParts = list;
    partsSlot.innerHTML = plantPartsBlock(card);
    bindPlantParts(partsSlot, (hid) => showHerbInSlot(hid, results[selectedCand]));
  }

  /* 目标部位取不到卡片时，用上一次的部位列表把按钮放回去，保证还能切回别的部位 */
  function restoreParts(herbId) {
    if (!partsSlot || currentParts.length < 2) return;
    const list = currentParts.map((x) => ({ ...x, current: x.herb_id === herbId }));
    partsSlot.innerHTML = plantPartsBlock({ plant_herbs: list });
    bindPlantParts(partsSlot, (hid) => showHerbInSlot(hid, results[selectedCand]));
  }

  async function showHerbInSlot(herbId, r) {
    const token = ++slotToken;
    // 同一植物的部位切换时不清空选择栏，避免闪一下
    const cached = cardCache.get(herbId);
    if (cached && Array.isArray(cached.plant_herbs)) {
      slot.innerHTML = cardHtml(cached, r);
      renderParts(cached);
      bindOpenCard(herbId);
      return;
    }
    slot.innerHTML = '<p class="muted">正在加载该药材的知识卡片…</p>';
    try {
      const full = await apiGet("/herb/" + encodeURIComponent(herbId));
      if (token !== slotToken) return;
      const payload = full.data || full;
      cardCache.set(herbId, payload);
      slot.innerHTML = cardHtml(payload, r);
      renderParts(payload);
      bindOpenCard(herbId);
    } catch (e) {
      if (token !== slotToken) return;
      slot.innerHTML = noKgHtml(r).replace(
        "暂无图谱卡片",
        "该部位在知识图谱中暂无独立卡片（" + e.message + "），可点上方其它部位切换"
      );
      restoreParts(herbId);
    }
  }

  async function selectCandidate(i) {
    const r = results[i];
    if (!r) return;
    selectedCand = i;
    recognizeResult.querySelectorAll(".recog-cand").forEach((el, j) => {
      el.classList.toggle("selected", j === i);
      el.setAttribute("aria-pressed", String(j === i));
    });
    if (cardFor) cardFor.textContent = "当前查看：" + r.name + (r.herb_name && r.herb_name !== r.name ? " → 对应药材：" + r.herb_name + (r.part ? "（" + r.part + "）" : "") : "") + " · 置信度 " + (r.confidence * 100).toFixed(1) + "%";
    if (!r.herb_id) {
      currentParts = [];
      if (partsSlot) partsSlot.innerHTML = "";
      slot.innerHTML = noKgHtml(r);
      return;
    }
    await showHerbInSlot(r.herb_id, r);
  }
  recognizeResult.querySelectorAll(".recog-cand").forEach((el) => {
    const pick = () => {
      const i = Number(el.dataset.cand);
      selectCandidate(i);
      applyRecogContext(data, results[i], thumb);   // 点选候选 = 设为追问对象
    };
    el.addEventListener("click", pick);
    el.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); }
    });
  });
  selectCandidate(0);   // 仅展示 Top1 卡片；低置信时上下文待用户点选
}

/* ---------- 问答 ---------- */
const qaHistory = document.getElementById("qaHistory");
const qaInput = document.getElementById("qaInput");
document.getElementById("qaSend").addEventListener("click", askQuestion);
qaInput.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) askQuestion(); });

const defaultHint = qaInput.placeholder;
let storageKey;
function switchHistory() {
  if (!localStorage.getItem("shennong.qa.cleared.v2")) {
    Object.keys(localStorage).filter(k => k.startsWith("shennong.qa.v1")).forEach(k => localStorage.removeItem(k));
    localStorage.setItem("shennong.qa.cleared.v2", "1");
  }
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
  if (!threads.has(key)) threads.set(key, {key, subject, turns: [], updated: 0, entry: null, context_id: null, recog: null});
  return threads.get(key);
}
let chatSeq = 0;
function createFreeThread() {
  const key = "free:" + Date.now().toString(36) + (chatSeq++);
  const t = {key, subject: null, turns: [], updated: Date.now(), entry: null, context_id: null, recog: null};
  threads.set(key, t);
  return t;
}
function selectThread(key) {
  if (!threads.has(key)) { active = "free"; getThread(null); key = "free"; }
  drafts.set(active, qaInput.value);
  active = key;
  const t = threads.get(active);
  qaInput.value = drafts.get(active) || "";
  state.selection = t.subject;
  saveThreads();
  renderConversation();
  // 识别上下文条随当前线程切换：每个窗口独立展示各自的识别上下文
  renderRecogCtx();
  document.getElementById("qaContext").hidden = !t.subject;
  const subject = t.subject;
  const formula = subject?.kind === "formula";
  document.getElementById("qaKind").textContent = formula ? "当前方剂" : "当前药材";
  document.getElementById("qaName").textContent = subject?.name || "";
  document.getElementById("qaHint").textContent = formula ? "可追问组成、主治、注意事项和出处" : "可追问别名、归经、主治、禁忌等";
  qaInput.placeholder = !subject ? defaultHint : formula ? "例如：它由哪些药材组成？" : "例如：它有哪些别名？";
}
function saveThreads() {
  try {
    const saved = [...threads.values()]
      .filter(t => t.turns.length || (t.key || threadKey(t.subject)) === active)
      .map(t => ({key: t.key, subject: t.subject, turns: t.turns, updated: t.updated, entry: t.entry}));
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
        const key = t.key || threadKey(t.subject);
        threads.set(key, {key, subject: t.subject || null, turns: t.turns, updated: t.updated || 0, entry: t.entry || null, context_id: null, recog: null});
      }
    }
    active = threads.has(data?.active) ? data.active : "free";
  } catch {
    document.getElementById("qaStorage").textContent = "无法读取浏览器历史";
  }
  selectThread(active);
}
function renderThreads() {
  const list = document.getElementById("qaThreads");
  list.replaceChildren();
  const sorted = [...threads.values()].sort((a,b) => b.updated - a.updated);
  for (const t of sorted) {
    const key = t.key || threadKey(t.subject);
    if (key !== active && !t.turns.length && !pending.has(key)) continue;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.setAttribute("aria-pressed", String(key === active));
    const label = document.createElement("strong");
    label.textContent = t.subject ? (t.subject.kind === "formula" ? "方剂 · " : "药材 · ") + t.subject.name : "自由问答";
    const preview = document.createElement("small");
    preview.textContent = pending.get(key) || t.turns.at(-1)?.q || "开始提问";
    btn.append(label, preview);
    btn.onclick = () => selectThread(key);
    list.append(btn);
  }
}
function renderConversation() {
  const t = threads.get(active);
  qaHistory.replaceChildren();
  document.getElementById("qaTitle").textContent = t.subject?.name || "自由问答";
  document.getElementById("qaErase").disabled = !t.turns.length && !pending.has(active);
  const qaNewBtn = document.getElementById("qaNew");
  if (qaNewBtn) qaNewBtn.disabled = pending.has(active);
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
  renderRecogCtx();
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
  const key = active;
  threads.delete(key);
  threads.set(key, {key, subject: t.subject, turns: [], updated: 0, entry: null, context_id: null, recog: null});
  pending.delete(key);
  drafts.delete(key);
  clearRecogCtx();
  qaInput.value = "";
  saveThreads();
  renderConversation();
};
document.getElementById("qaRecogClear")?.addEventListener("click", () => {
  clearRecogCtx();
  qaInput.focus();
});
document.getElementById("qaNew")?.addEventListener("click", () => {
  if (pending.has(active)) return;
  const t = createFreeThread();
  selectThread(t.key);
  qaInput.value = "";
  qaInput.focus();
});

/* ---------- 问答页：上传图片识别后追问（前端编排，不改后端） ---------- */
const qaImageBtn = document.getElementById("qaImageBtn");
const qaImageInput = document.getElementById("qaImageInput");
qaImageBtn?.addEventListener("click", () => {
  if (pending.has(active)) return;
  qaImageInput.value = "";
  qaImageInput.click();
});
qaImageInput?.addEventListener("change", (e) => {
  if (e.target.files.length) handleQaImage(e.target.files);
});

async function handleQaImage(files) {
  const key = active;
  const imgs = [];
  for (const f of files) {
    if (!f.type.startsWith("image/")) { alert("请选择图片文件"); return; }
    if (imgs.length >= 4) { alert("最多上传 4 张图片"); break; }
    imgs.push(f);
  }
  if (!imgs.length) return;
  const thumbs = imgs.map((f) => URL.createObjectURL(f));
  const userMsg = addQaMsg("📷 上传了 " + imgs.length + " 张图片", "user");

  const fd = new FormData();
  imgs.forEach((f) => fd.append("files", f));
  fd.append("top_k", "3");
  try {
    const res = await fetch(API + "/recognize", { method: "POST", headers: authHeaders(), body: fd });
    const json = await res.json().catch(() => ({}));
    if (!res.ok || json.code !== 0) throw new Error(json.message || json.error || "HTTP " + res.status);
    if (active === key) renderQaRecogMsg(json, thumbs);
  } catch (e) {
    if (active === key) userMsg.textContent = "图片识别失败：" + e.message;
  }
}

function renderQaRecogMsg(json, thumbs) {
  const data = json.data || json;
  const results = data.results || [];
  if (data.refused) {
    addQaMsg("未能识别：" + (data.reason || "置信度不足") + "。请换更清晰的照片或换个角度再试。", "bot");
    return;
  }
  if (!results.length) {
    addQaMsg("未识别出药材，请换一张更清晰的照片。", "bot");
    return;
  }
  const thumb = thumbs[0] || "";
  const top1 = results[0];
  const highConf = top1 && top1.confidence >= HIGH_CONF;
  if (highConf) {
    applyRecogContext(data, top1, thumb);   // 高置信：自动单拿
  } else {
    // 低置信：保留本次识别会话，候选待用户点选后再定为追问对象
    const t = currentThread();
    if (t) {
      if (data.context_id) t.context_id = data.context_id;
      t.entry = null;
      t.recog = null;
    }
    renderRecogCtx();
  }

  const div = document.createElement("div");
  div.className = "qa-msg bot qa-recog-msg";
  const cands = results.map((r, i) =>
    `<button type="button" class="qa-recog-cand${highConf && i === 0 ? " sel" : ""}" data-i="${i}">${escapeHtml(r.herb_name || r.name)} · ${data.llm_fallback ? "大模型识别" : (r.confidence * 100).toFixed(1) + "%"}</button>`
  ).join("");
  div.innerHTML = `
    <div class="recog-top">${data.llm_fallback ? "大模型识别（自动选用）：" : highConf ? "已识别（置信度高，自动选用）：" : "识别有多个候选，请点选一个作为追问对象："}</div>
    <div class="thumbs">${thumbs.map((s) => `<img src="${s}" alt="识别图片">`).join("")}</div>
    <div class="qa-recog-cands">${cands}</div>
  `;
  qaHistory.appendChild(div);
  qaHistory.scrollTop = qaHistory.scrollHeight;

  div.querySelectorAll(".qa-recog-cand").forEach((btn) => {
    btn.addEventListener("click", () => {
      const i = Number(btn.dataset.i);
      applyRecogContext(data, results[i], thumb);
      div.querySelectorAll(".qa-recog-cand").forEach((b) => b.classList.toggle("sel", b === btn));
      qaInput.placeholder = "已选「" + (results[i].herb_name || results[i].name) + "」，请输入你的问题…";
      qaInput.focus();
    });
  });
}

async function askQuestion() {
  const q = qaInput.value.trim();
  const key = active;
  if (!q || pending.has(key)) return;
  const origin = threads.get(key);
  const subject = origin.subject;
  pending.set(key, q);
  qaInput.value = "";
  renderConversation();
  let turn;
  try {
    const res = await apiPost("/qa", {
      question: q,
      context_id: origin.context_id || undefined,
      entry: origin.entry || (subject?.kind === "herb" ? subject.name : undefined),
    });
    if (threads.get(key) !== origin) return;
    const data = res.data || res;
    if (data.context_id) origin.context_id = data.context_id;
    // 提示条固定显示识别结果，不随本轮命中的药材改变；实际回答对象只更新本会话的软提示 entry
    if (data.entry) origin.entry = data.entry;
    const sources = (data.citations || []).map((c, i) =>
      typeof c === "string" ? c : "[" + (i + 1) + "] 《" + c.title + "》" + c.section + "\n" + c.snippet);
    let answer = data.answer || "（无回答）";
    if ((data.candidates || []).length) answer += "\n可能指：" + data.candidates.join("、") + "（请在问题中写明药名）";
    turn = {q, answer, cite:sources.join("\n\n")};
  } catch (e) {
    turn = {q, answer:"问答服务暂不可用：" + e.message};
  }
  if (threads.get(key) !== origin) return;
  pending.delete(key);
  origin.turns.push(turn);
  origin.updated = Date.now();
  // 不按后端解析到的药材自动切线程：实体由每轮问题决定，旧线程列表仅作历史回看。
  saveThreads();
  if (active === key) renderConversation(); else renderThreads();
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
