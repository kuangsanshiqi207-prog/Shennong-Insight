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
  if (t) { t.context_id = null; t.entry = null; t.recog = null; t.awaitingChoice = false; }
  renderRecogCtx();
}
function applyRecogContext(data, cand, thumb) {
  const name = (cand && (cand.herb_name || cand.name)) || "";
  const t = currentThread();
  if (!t) return;
  if (data && data.context_id) t.context_id = data.context_id;
  if (name) { t.entry = name; t.awaitingChoice = false; }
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
    if (!document.getElementById("termView").hidden) {
      const input = document.getElementById("termQuery");
      input.value = q;
      input.dispatchEvent(new Event("input"));
      return;
    }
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
    openCardPage({
      title: data.name,
      nodeId: data.herb_id || herbId,
      render: (root) => renderHerbDetail(data, root),
    });
  } catch (e) {
    alert("加载药材失败：" + e.message);
  }
}

/* ---------- 知识卡片页（左：卡片详情 / 右：3D 知识图谱） ---------- */
function openCardPage(opt) {
  const page = document.getElementById("cardPage");
  if (!page) return;
  const left = document.getElementById("cardPageLeft");
  const titleEl = document.getElementById("cardPageTitle");
  if (titleEl) titleEl.textContent = opt.title || "";
  if (left && typeof opt.render === "function") opt.render(left);
  page.classList.remove("hidden");
  document.body.style.overflow = "hidden";
  if (window.SN_KG && window.SN_KG.renderInto) {
    window.SN_KG.renderInto(document.getElementById("cardPageGraph"), opt.nodeId);
  }
}

function closeCardPage() {
  const page = document.getElementById("cardPage");
  if (page) page.classList.add("hidden");
  document.body.style.overflow = "";
  if (window.SN_KG && window.SN_KG.dispose) window.SN_KG.dispose();
}

(function bindCardPage() {
  const back = document.getElementById("cardBackBtn");
  if (back) back.addEventListener("click", closeCardPage);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      const page = document.getElementById("cardPage");
      if (page && !page.classList.contains("hidden")) closeCardPage();
    }
  });
})();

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

function renderHerbDetail(h, root) {
  const el = root || modalContent;
  const formulas = h.related_formulas || [];
  el.innerHTML = `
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
  bindPlantParts(el);
}

async function openFormula(formulaId) {
  try {
    const f = await apiGet("/formula/" + encodeURIComponent(formulaId));
    const t = currentThread();
    if (t && f.name) t.entry = f.name;
    openCardPage({
      title: f.name,
      nodeId: f.formula_id || formulaId,
      render: (root) => {
        root.innerHTML = `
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
      },
    });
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
    <div class="recog-qa-cta">
      <button type="button" class="btn-primary" id="recogToQaBtn">去智能问答继续追问 →</button>
    </div>
  `;

  const btnToQa = document.getElementById("recogToQaBtn");
  if (btnToQa) btnToQa.addEventListener("click", () => {
    const qaTab = document.querySelector('.tab[data-tab="qa"]');
    if (qaTab) qaTab.click();
  });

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
const qaWebMode = document.getElementById("qaWebMode");
qaWebMode.onchange = () => {
  document.getElementById("qaWebHint").textContent = {
    off: "不使用网页搜索，仍可调用大模型",
    auto: "仅支持部分公开科普主题，联网消耗模型额度",
    on: "仅对支持的科普主题请求联网，按 Token 计费",
  }[qaWebMode.value];
};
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
// Files belong to a draft, never to the serialized conversation.
const photoDrafts = new WeakMap();
const photoPicker = document.getElementById("qaPhotos");
const attach = document.getElementById("qaAttach");
const previews = document.getElementById("qaPreviews");
const photoHint = document.getElementById("qaPhotoHint");
attach.onclick = () => photoPicker.click();
photoPicker.onchange = () => {
  const t = threads.get(active);
  const files = [...(photoDrafts.get(t) || []), ...photoPicker.files];
  photoPicker.value = "";
  if (!t || pending.has(active)) return;
  let warning = "";
  if (files.length > 4) warning = "同一株植物最多选 4 张图片。";
  else if (files.some(f => !["image/jpeg", "image/png", "image/webp"].includes(f.type)))
    warning = "请选择 JPG、PNG 或 WebP 图片。";
  else if (files.some(f => f.size > 10 * 1024 ** 2) ||
           files.reduce((sum, f) => sum + f.size, 0) > 30 * 1024 ** 2)
    warning = "每张图片最多 10 MB，合计最多 30 MB。";
  else photoDrafts.set(t, files);
  renderPhotos(warning);
  qaInput.focus();
};

function renderPhotos(warning = "") {
  const t = threads.get(active);
  const files = photoDrafts.get(t) || [];
  const busy = pending.has(active);
  attach.disabled = busy || files.length >= 4;
  document.getElementById("qaRecogClear").disabled = busy;
  document.getElementById("qaAttachments").hidden = !files.length && !warning;
  previews.querySelectorAll("img").forEach(img => URL.revokeObjectURL(img.src));
  previews.replaceChildren();
  files.forEach((file, i) => {
    const button = document.createElement("button");
    button.type = "button";
    button.disabled = busy;
    button.setAttribute("aria-label", "移除图片 " + (i + 1));
    const img = document.createElement("img");
    img.src = URL.createObjectURL(file);
    img.alt = file.name;
    button.append(img);
    button.onclick = () => {
      files.splice(i, 1);
      renderPhotos();
    };
    previews.append(button);
  });
  photoHint.textContent = warning || (busy ? "正在识别药材，请稍候…" :
    "同一株植物 · " + files.length + "/4 张 · 可直接发送识别，也可输入问题");
}

async function identifyPhotos(files) {
  const body = new FormData();
  files.forEach(file => body.append("files", file));
  body.append("top_k", "3");
  const res = await fetch(API + "/recognize", {method: "POST", headers: authHeaders(), body});
  const packet = await res.json();
  if (!res.ok || packet.code !== 0) throw new Error(packet.message || "图片上传失败");
  const data = packet.data;
  const best = data?.results?.[0];
  const name = best?.herb_name || data?.card?.name || best?.name;
  if (data?.refused || !name) throw new Error("未能可靠识别，请换一张清晰的药材照片或直接输入药名。");
  return {...data, results: data.results.slice(0, 3).map((item, index) => ({
    ...item, name: item.herb_name || (index === 0 && data.card?.name) || item.name,
  })).filter(item => item.name)};
}

// Only retain small previews and candidate controls in memory for this page.
const photoResults = new WeakMap();
async function makeThumb(file) {
  try {
    const image = await createImageBitmap(file, {resizeWidth: 96, resizeHeight: 96});
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 96;
    canvas.getContext("2d").drawImage(image, 0, 0);
    image.close();
    return canvas.toDataURL("image/jpeg", 0.75);
  } catch { return ""; }
}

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
  renderPhotos();
  qaHistory.replaceChildren();
  document.getElementById("qaTitle").textContent = t.subject?.name || "自由问答";
  document.getElementById("qaErase").disabled = !t.turns.length && !pending.has(active);
  const qaNewBtn = document.getElementById("qaNew");
  if (qaNewBtn) qaNewBtn.disabled = pending.has(active);
  if (!t.turns.length && !pending.has(active)) addQaMsg(t.subject ? "已选择" + t.subject.name + "，可以直接追问。" : welcome, "bot");
  for (const turn of t.turns) {
    addQaMsg(turn.q, "user");
    addQaMsg(turn.answer, "bot", turn.cite, turn.sourceTypes, turn.sourceLinks, turn.evidence);
    if (photoResults.has(turn)) renderQaRecogMsg(turn, t);
  }
  if (pending.has(active)) addQaMsg(pending.get(active), "user");
  const send = document.getElementById("qaSend");
  send.disabled = pending.has(active);
  send.textContent = send.disabled ? (photoDrafts.get(t)?.length ? "识别中…" : "检索中…") : "发送";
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

function renderEvidenceAnswer(div, text, evidence) {
  const {refs, count, fallback} = evidence;
  const details = document.createElement("details");
  details.className = "qa-evidence";
  const summary = document.createElement("summary");
  summary.textContent = count > refs.length ? "检索到 " + count + " 条资料 · 引用 " + refs.length + " 处" :
    "参考来源 · " + refs.length + " 条";
  const chips = new Map();
  const cards = refs.map((ref, i) => {
    const label = {VECTOR:"古籍文献", WEB:"联网资料", TERM:"术语库"}[ref.source_type] || "知识图谱";
    chips.set(label, (chips.get(label) || 0) + 1);
    const item = document.createElement("div");
    item.tabIndex = -1;
    const title = document.createElement("strong");
    const name = ref.source_type === "WEB" || ref.title.startsWith("《") ? ref.title : "《" + ref.title + "》";
    title.textContent = "[" + (i+1) + "] " + name + " " + ref.section;
    item.append(title, document.createElement("br"), ref.snippet);
    if (ref.url?.startsWith("https://")) {
      const link = document.createElement("a");
      link.href = ref.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = "查看原网页 ↗";
      item.append(document.createElement("br"), link);
    }
    return item;
  });
  for (const [label, n] of chips) {
    const chip = document.createElement("span");
    chip.textContent = label + " " + n;
    summary.append(chip);
  }
  details.append(summary, ...cards);
  div.append(details);
  const note = document.createElement("small");
  note.className = "qa-source-hint";
  note.textContent = refs.some(r => r.source_type === "WEB") ? "联网内容由 AI 整理，可点击编号核对网页。" :
    fallback ? "以上为知识库摘录，可点击编号核对原文。" : "";
  const paragraphs = text.trim().split(/\n\n+/);
  const grouped = paragraphs.some(line => /^[^\n｜]{1,20}｜/.test(line));
  let previous = "";
  for (let line of paragraphs) {
    const group = /^([^\n｜]{1,20})｜/.exec(line);
    if (group) line = line.slice(group[0].length);
    const ids = [...line.matchAll(/\[(\d+)\]/g)].map(m => Number(m[1])-1);
    const used = ids.map(i => refs[i]).filter(Boolean);
    const fields = used.map(r => r.section.split("·").pop());
    const heading = group ? group[1] : grouped ? "" :
      used.length && used.every(r => r.source_type === "VECTOR") ? (/别名|又称|又名|释名/.test(line) ? "古籍别名" : "古籍记载") :
      used.length && used.every(r => r.source_type === "WEB") ? (/性状|外观/.test(line) ? "药材性状" : "联网补充") :
      fields.includes("方剂条目") ? "相关方剂" :
      fields.some(f => ["禁忌","配伍禁忌","毒性"].includes(f)) ? "使用注意" :
      fields.some(f => ["功效","主治"].includes(f)) ? "功效与主治" :
      fields.some(f => ["性味","归经"].includes(f)) ? "性味与归经" : "";
    if ((paragraphs.length > 1 || group) && heading && heading !== previous) {
      const h = document.createElement("h4");
      h.textContent = heading;
      div.append(h);
    }
    previous = heading;
    const p = document.createElement("p");
    if (!used.length && /缺少可核对|^注：|未使用联网|资料不足/.test(line)) p.className = "qa-answer-note";
    for (const part of line.split(/(\[\d+\])/g)) {
      const id = /^\[(\d+)\]$/.exec(part);
      const target = id && cards[Number(id[1])-1];
      if (!target) {
        const label = /^(功效|主治|性味|归经|禁忌|毒性|药用部位|别名|性状|基原|鉴别|贮藏|炮制|采收)：/.exec(part);
        if (label) {
          const strong = document.createElement("strong");
          strong.textContent = label[0];
          p.append(strong, part.slice(label[0].length));
        } else p.append(part);
        continue;
      }
      const button = document.createElement("button");
      button.type = "button";
      button.className = "qa-ref";
      button.textContent = part;
      button.title = "查看来源 " + part;
      button.setAttribute("aria-label", "查看来源 " + id[1] + " " + refs[Number(id[1])-1].title);
      button.onclick = () => {
        details.open = true;
        target.focus({preventScroll:true});
        qaHistory.scrollTop += target.getBoundingClientRect().top - qaHistory.getBoundingClientRect().top - 18;
      };
      p.append(button);
    }
    div.append(p);
  }
  if (note.textContent) div.append(note);
}

function addQaMsg(text, who, cite, sourceTypes = [], sourceLinks = [], evidence) {
  const div = document.createElement("div");
  div.className = "qa-msg " + who;
  if (evidence?.refs?.length && who === "bot") {
    div.classList.add("qa-grounded");
    renderEvidenceAnswer(div, text, evidence);
    qaHistory.append(div);
    qaHistory.scrollTop += div.getBoundingClientRect().top - qaHistory.getBoundingClientRect().top;
    return;
  }
  div.textContent = text;
  const labels = {PLANT: "植物形态资料", TERM: "中医药术语", AI: "AI 生成", PHARMACOPOEIA: "中国药典", KG: "知识图谱", VECTOR: "古籍文献"};
  const badges = sourceTypes.map(type => labels[type]).filter(Boolean);
  if (badges.length) {
    const meta = document.createElement("small");
    meta.className = "cite";
    meta.textContent = badges.join(" · ");
    div.appendChild(meta);
  }
  if (cite) {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "查看参考来源";
    const source = document.createElement("div");
    source.textContent = cite;
    details.className = "cite";
    details.append(summary, source);
    sourceLinks.forEach((url, i) => {
      if (typeof url !== "string" || !url.startsWith("https://")) return;
      const link = document.createElement("a");
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = "[" + (i + 1) + "] 查看原文";
      details.append(link, " ");
    });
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
  saveThreads();
  qaInput.focus();
});
document.getElementById("qaNew")?.addEventListener("click", () => {
  if (pending.has(active)) return;
  const t = createFreeThread();
  selectThread(t.key);
  qaInput.value = "";
  qaInput.focus();
});

function renderQaRecogMsg(turn, thread) {
  const {results, thumbs, contextId, llm} = photoResults.get(turn);
  const box = document.createElement("div");
  box.className = "qa-msg bot qa-recog-msg";
  const strip = document.createElement("div");
  strip.className = "thumbs";
  for (const url of thumbs) {
    const img = document.createElement("img");
    img.src = url;
    img.alt = "识别图片";
    strip.append(img);
  }
  const choices = document.createElement("div");
  choices.className = "qa-recog-cands";
  results.forEach((item, i) => {
    const button = document.createElement("button");
    button.type = "button";
    const selected = thread.recog?.name === item.name;
    button.className = "qa-recog-cand" + (selected ? " sel" : "");
    button.setAttribute("aria-pressed", String(selected));
    button.disabled = pending.has(active);
    button.textContent = item.name + (llm ? " · 大模型识别" : item.confidence == null ? "" : " · " + (item.confidence * 100).toFixed(1) + "%");
    button.onclick = () => {
      if (thread !== currentThread() || pending.has(active)) return;
      // The server-issued recognition context is tied to Top1 only.
      thread.context_id = i === 0 ? contextId : null;
      applyRecogContext({llm_fallback: llm}, item, thumbs[0]);
      saveThreads();
      renderConversation();
      qaInput.focus();
    };
    choices.append(button);
  });
  box.append(strip, choices);
  qaHistory.appendChild(box);
  qaHistory.scrollTop = qaHistory.scrollHeight;
}

async function askQuestion() {
  const q = qaInput.value.trim();
  const webMode = qaWebMode.value;
  const key = active;
  const origin = threads.get(key);
  const files = photoDrafts.get(origin) || [];
  if ((!q && !files.length) || pending.has(key)) return;
  if (!files.length && origin.awaitingChoice && !origin.entry) {
    renderPhotos("请先点选候选药材，或点击按钮跳过识别。");
    const skip = document.createElement("button");
    skip.type = "button";
    skip.textContent = "跳过识别";
    skip.onclick = () => { origin.awaitingChoice = false; renderPhotos(); qaInput.focus(); };
    photoHint.append(" ", skip);
    return;
  }
  let context = origin.context_id;
  let entry = origin.entry || origin.subject?.name;
  const label = files.length ? "📷 " + files.length + " 张图片" + (q ? "\n" + q : "") : q;
  pending.set(key, label);
  qaInput.value = "";
  drafts.delete(key);
  renderConversation();
  let turn;
  let identification = "";
  let photoResult;
  let identifying = files.length > 0;
  try {
    if (identifying) {
      const photo = await identifyPhotos(files);
      const thumbs = (await Promise.all(files.map(makeThumb))).filter(Boolean);
      if (threads.get(key) !== origin) return;
      identifying = false;
      photoDrafts.delete(origin);
      photoResult = {llm: !!photo.llm_fallback, results: photo.results, contextId: photo.context_id || null, thumbs};
      const best = photo.results[0];
      origin.awaitingChoice = !(best.confidence >= HIGH_CONF);
      if (origin.awaitingChoice) {
        origin.entry = origin.recog = origin.context_id = null;
        turn = {q: label, answer: "识别结果不够确定，请先点选候选药材。" +
          (q ? "确认后再发送问题。" : "")};
        if (q && !(active === key ? qaInput.value : drafts.get(key))) {
          drafts.set(key, q);
          if (active === key) qaInput.value = q;
        }
      } else {
        entry = origin.entry = best.name;
        context = origin.context_id = photoResult.contextId;
        origin.recog = {name: entry, llm: photoResult.llm, confidence: best.confidence, thumb: thumbs[0],
                        hasKg: !!(best.herb_id || photo.card)};
        identification = "图片识别结果可能是" + entry +
          (photoResult.llm ? "（大模型识别）。" : "（置信度 " + (best.confidence * 100).toFixed(1) + "%）。");
        if (!q || /^(?:请问)?这(?:个|种|张图里)?是(?:什么|啥)(?:药材|中药|植物|药)?[？?。]*$/.test(q)) {
          turn = {q: label, answer: identification + "仅供参考，不能据此用药。你可以继续问它的别名或古籍记载。"};
        }
      }
      if (active === key) {
        renderRecogCtx();
        renderConversation();
      }
    }
    if (!turn) {
      const res = await apiPost("/qa", {
        question: q, context_id: context || undefined, entry: entry || undefined,
        web_mode: files.length ? "off" : webMode,
      });
      if (threads.get(key) !== origin) return;
      const data = res.data || res;
      if (data.route === "TEXT_ID") {
        origin.entry = origin.recog = null;
        origin.context_id = data.context_id || null;
        if (active === key) renderRecogCtx();
      }
      if (data.context_id) origin.context_id = data.context_id;
      if (data.entry) origin.entry = data.entry;
      const sources = (data.citations || []).map((c, i) =>
        typeof c === "string" ? c : "[" + (i + 1) + "] 《" + c.title + "》" + c.section + "\n" + c.snippet);
      let answer = (identification ? identification + "\n" : "") + (data.answer || "（无回答）");
      if (webMode === "on" && !data.source_types?.includes("WEB") && !data.degraded_reasons?.some(r => r.startsWith("web_"))) {
        answer += files.length ? "\n\n图片问答不使用网页搜索。" : "\n\n本轮未使用联网资料。";
      }
      if ((data.candidates || []).length) answer += "\n可能指：" + data.candidates.join("、") + "（请在问题中写明药名）";
      turn = {q: label, answer, sourceTypes: data.source_types || [],
              sourceLinks: (data.citations || []).map(c => c.url), cite: sources.join("\n\n")};
      if (["KG","VECTOR","HYBRID","WEB"].includes(data.route) && data.citations?.length && !data.refused) {
        turn.evidence = {
          refs: data.citations, count: data.evidence_count ?? data.citations.length,
          fallback: (data.degraded_reasons || []).some(r => r.includes("local_excerpts")),
        };
        delete turn.cite;
        delete turn.sourceLinks;
      }
    }
  } catch (e) {
    if (identifying) {
      photoDrafts.delete(origin);
      origin.awaitingChoice = false;
      origin.context_id = origin.entry = origin.recog = null;
      if (active === key) renderRecogCtx();
    }
    turn = {q: label, answer: identification + (identifying ? "识别失败：" : "问答服务暂不可用：") + e.message};
  }
  if (threads.get(key) !== origin) return;
  pending.delete(key);
  if (photoResult) photoResults.set(turn, photoResult);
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
  const logged = !!(user && getToken());
  if (logged) {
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
  renderWelcome(logged, user);
}

/* 欢迎页（进入正式功能前的入口） */
function showWelcome() {
  const w = document.getElementById("welcomePage");
  if (w) w.classList.remove("hidden");
}

function hideWelcome() {
  const w = document.getElementById("welcomePage");
  if (w) w.classList.add("hidden");
}

function renderWelcome(logged, user) {
  const title = document.getElementById("welcomeTitle");
  if (title) {
    title.textContent = logged
      ? "欢迎回来，" + (user.nickname || user.account)
      : "欢迎使用神农智鉴";
  }
  const actions = document.getElementById("welcomeActions");
  if (!actions) return;
  if (logged) {
    actions.innerHTML = '<button type="button" class="btn-primary" id="welcomeEnterBtn">进入系统</button>';
    document.getElementById("welcomeEnterBtn").addEventListener("click", hideWelcome);
  } else {
    actions.innerHTML =
      '<button type="button" class="btn-primary" id="welcomeLoginBtn">登录</button>' +
      '<button type="button" class="btn-ghost" id="welcomeRegisterBtn">注册</button>' +
      '<button type="button" class="welcome-guest" id="welcomeGuestBtn">暂不登录，先逛逛 →</button>';
    document.getElementById("welcomeLoginBtn").addEventListener("click", () => openAuth("login"));
    document.getElementById("welcomeRegisterBtn").addEventListener("click", () => openAuth("register"));
    document.getElementById("welcomeGuestBtn").addEventListener("click", hideWelcome);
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
    hideWelcome();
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
  showWelcome();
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
