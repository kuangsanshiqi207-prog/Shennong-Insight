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
  bar.hidden = true;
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

function getToken() { return sessionStorage.getItem(TOKEN_KEY) || ""; }
function currentUser() {
  try { return JSON.parse(sessionStorage.getItem(USER_KEY) || "null"); }
  catch { return null; }
}
function setAuth(token, user) {
  sessionStorage.setItem(TOKEN_KEY, token);
  sessionStorage.setItem(USER_KEY, JSON.stringify(user));
  renderAuth();
  switchHistory();
}
function clearAuth() {
  sessionStorage.removeItem(TOKEN_KEY);
  sessionStorage.removeItem(USER_KEY);
  renderAuth();
  switchHistory();
}

/* 清理来源文本中的 OCR/纠错说明，例如「（OCR 文本，已按替换表纠错）」 */
function cleanSourceText(text) {
  if (text == null) return "";
  let s = String(text);
  s = s.replace(/[（(][^（）()]*(?:OCR|纠错|替换表)[^（）()]*[）)]/gi, "");
  s = s.replace(/[，,；;]\s*[^，。；;]*?(?:纠错|替换表|OCR)[^，。；;]*$/g, "");
  s = s.replace(/\s*OCR\s*文本/gi, "");
  s = s.replace(/已按(?:替换表|纠错表)(?:纠错|替换)/g, "");
  s = s.replace(/[（(]\s*[）)]/g, "");
  return s.replace(/\s{2,}/g, " ").trim();
}

function escapeHtml(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

/* ---------- 统一反馈：Toast / 状态占位 / 骨架屏 ---------- */
function showToast(message, type) {
  let host = document.getElementById("toastHost");
  if (!host) {
    host = document.createElement("div");
    host.id = "toastHost";
    host.className = "toast-host";
    host.setAttribute("aria-live", "polite");
    document.body.appendChild(host);
  }
  const el = document.createElement("div");
  el.className = "toast toast-" + (type || "info");
  el.setAttribute("role", type === "error" ? "alert" : "status");
  el.textContent = String(message == null ? "" : message);
  host.appendChild(el);
  requestAnimationFrame(function () { el.classList.add("is-show"); });
  setTimeout(function () {
    el.classList.remove("is-show");
    setTimeout(function () { el.remove(); }, 240);
  }, type === "error" ? 4200 : 2800);
}
function stateBoxHtml(kind, text, opts) {
  opts = opts || {};
  const cls = "state-box state-" + kind + (opts.compact ? " is-compact" : "") + (opts.fill ? " is-fill" : "");
  const icon = kind === "loading"
    ? '<span class="state-spinner" aria-hidden="true"></span>'
    : (opts.icon ? '<span class="state-icon" aria-hidden="true">' + escapeHtml(opts.icon) + "</span>" : "");
  return '<div class="' + cls + '">' + icon + '<span class="state-text">' + escapeHtml(text || "") + "</span>" +
    (opts.retry ? '<button type="button" class="state-retry">重试</button>' : "") + "</div>";
}
function skeletonCards(count) {
  let h = "";
  for (let i = 0; i < count; i++) {
    h += '<div class="skeleton-card" aria-hidden="true">' +
      '<span class="sk sk-title"></span><span class="sk sk-sub"></span>' +
      '<span class="sk-tags"><i class="sk sk-tag"></i><i class="sk sk-tag"></i></span>' +
      '<span class="sk sk-desc"></span></div>';
  }
  return h;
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
    if (el.dataset.tab === "admin" && !isAdminSession()) {
      const reco = document.querySelector('.tab[data-tab="recognize"]');
      if (reco) reco.click();
      return;
    }
    document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((x) => x.classList.remove("active"));
    el.classList.add("active");
    document.getElementById("tab-" + el.dataset.tab).classList.add("active");
    updateTopbarContext(el.dataset.tab);
    if (el.dataset.tab === "recognize") qaHistory.scrollTop = qaHistory.scrollHeight;
  });
});

/* 顶栏左侧：当前页印章 + 标题 + 说明（装饰性标题区） */
const TOPBAR_TITLES = {
  recognize: { seal: "识", title: "拍照识药", sub: "神农智鉴 · 中草药识别与知识科普" },
  syndrome: { seal: "证", title: "辨证寻方", sub: "由症寻方 · 症状 → 方剂 → 药材 → 古籍" },
  library: { seal: "药", title: "药材图鉴", sub: "《中国药典》2020 年版一部" },
  formula: { seal: "方", title: "经典方剂", sub: "方剂组成 · 功能主治 · 注意事项" },
  classics: { seal: "典", title: "古籍知识", sub: "本草典籍 · 中医药术语" },
  graph: { seal: "谱", title: "知识图谱", sub: "药材 · 方剂 · 症状 · 功效关系" },
  admin: { seal: "理", title: "图谱管理", sub: "三元组 / 实体 / 变更日志" },
};
function updateTopbarContext(tab) {
  const meta = TOPBAR_TITLES[tab] || TOPBAR_TITLES.recognize;
  const seal = document.getElementById("topbarSeal");
  const title = document.getElementById("topbarTitle");
  const sub = document.getElementById("topbarSub");
  if (seal) seal.textContent = meta.seal;
  if (title) title.textContent = meta.title;
  if (sub) sub.textContent = meta.sub;
}
updateTopbarContext((document.querySelector(".tab.active") || {}).dataset ? document.querySelector(".tab.active").dataset.tab : "recognize");

/* ---------- 药材库搜索 ---------- */
document.getElementById("libSearch").addEventListener("input", (e) => {
  state.herbs.q = e.target.value.trim();
  state.herbs.page = 0;
  loadHerbs();
});


/* ---------- 药材库 ---------- */
async function loadHerbs() {
  const { page, q, tox } = state.herbs;
  const params = new URLSearchParams({
    q, page: String(page), size: String(PAGE_SIZE), tox,
  });
  const grid = document.getElementById("herbGrid");
  if (grid && grid.dataset.loaded !== "1") grid.innerHTML = skeletonCards(8);
  try {
    const data = await apiGet("/herbs?" + params.toString());
    state.herbs.total = data.total;
    document.getElementById("herbCount").textContent = `共 ${data.total} 味药材`;
    renderHerbGrid(data.items);
    if (grid) grid.dataset.loaded = "1";
    const totalPages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
    document.getElementById("pageInfo").textContent = `${page + 1} / ${totalPages}`;
    document.getElementById("prevPage").disabled = page <= 0;
    document.getElementById("nextPage").disabled = page + 1 >= totalPages;
  } catch (e) {
    if (grid) {
      grid.dataset.loaded = "";
      grid.innerHTML = stateBoxHtml("error", "加载药材失败：" + e.message, { retry: true, icon: "!" });
      const retry = grid.querySelector(".state-retry");
      if (retry) retry.addEventListener("click", loadHerbs);
    } else {
      showToast("加载药材失败：" + e.message, "error");
    }
  }
}

function renderHerbGrid(items) {
  const grid = document.getElementById("herbGrid");
  if (!items.length) {
    grid.innerHTML = stateBoxHtml("empty", "没有匹配的药材，换个关键词试试", { icon: "药" });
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
  const grid = document.getElementById("formulaGrid");
  if (grid && grid.dataset.loaded !== "1") grid.innerHTML = skeletonCards(8);
  try {
    const data = await apiGet("/formulas?" + params.toString());
    state.formulas.total = data.total;
    document.getElementById("formulaCount").textContent = `共 ${data.total} 个方剂`;
    if (!data.items.length) {
      grid.innerHTML = stateBoxHtml("empty", "没有匹配的方剂，换个关键词试试", { icon: "方" });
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
    if (grid) grid.dataset.loaded = "1";
    const totalPages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
    document.getElementById("fPageInfo").textContent = `${page + 1} / ${totalPages}`;
    document.getElementById("fPrevPage").disabled = page <= 0;
    document.getElementById("fNextPage").disabled = page + 1 >= totalPages;
  } catch (e) {
    if (grid) {
      grid.dataset.loaded = "";
      grid.innerHTML = stateBoxHtml("error", "加载方剂失败：" + e.message, { retry: true, icon: "!" });
      const retry = grid.querySelector(".state-retry");
      if (retry) retry.addEventListener("click", loadFormulas);
    } else {
      showToast("加载方剂失败：" + e.message, "error");
    }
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

function isCardPageOpen() {
  const p = document.getElementById("cardPage");
  return !!p && !p.classList.contains("hidden");
}

async function openHerb(herbId) {
  try {
    const keepGraph = isCardPageOpen();
    const data = await apiGet("/herb/" + encodeURIComponent(herbId));
    // 点卡片只看详情，并记为软提示（问题未明写药名时才生效），不再切线程/定死药材。
    const t = currentThread();
    if (t && data.name) t.entry = data.name;
    openCardPage({
      title: data.name,
      nodeId: data.herb_id || herbId,
      keepGraph,
      render: (root) => renderHerbDetail(data, root),
    });
  } catch (e) {
    showToast("加载药材失败：" + e.message, "error");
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
    window.SN_KG.renderInto(document.getElementById("cardPageGraph"), opt.nodeId, { keep: !!opt.keepGraph });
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
      <p style="font-size:12px;color:#999">${escapeHtml(cleanSourceText(h.source))}</p>
    </div>
  `;
  bindPlantParts(el);
  loadConfusableSection(h, el);
}

/* ---------- 易混药材辨药对照（来自图谱 CONFUSABLE_WITH 关系） ---------- */
function herbFieldRows(h) {
  return [
    ["性味", h.nature || "—"],
    ["归经", (h.meridian || []).join("、") || "—"],
    ["毒性", h.toxicity || (h.toxic ? "有毒" : "无毒")],
    ["功效", (h.effects || []).join("、") || "—"],
    ["主治", (h.indications || []).join("、") || "—"],
    ["基原", h.plant || "—"],
    ["禁忌", (h.contraindications || []).join("；") || "—"],
  ];
}
async function openCompare(idA, idB) {
  const modalEl = document.getElementById("compareModal");
  if (!modalEl) return;
  const content = document.getElementById("compareContent");
  document.getElementById("compareTitle").textContent = "辨药对照";
  content.innerHTML = '<p class="muted">正在对照…</p>';
  modalEl.classList.remove("hidden");
  try {
    const [a, b] = await Promise.all([
      apiGet("/herb/" + encodeURIComponent(idA)),
      apiGet("/herb/" + encodeURIComponent(idB)),
    ]);
    const rowsA = herbFieldRows(a), rowsB = herbFieldRows(b);
    const rows = rowsA.map((r, i) => "<tr><th>" + escapeHtml(r[0]) + "</th><td>" + escapeHtml(r[1]) + "</td><td>" + escapeHtml(rowsB[i][1]) + "</td></tr>").join("");
    content.innerHTML =
      '<div class="compare-head"><div><b>' + escapeHtml(a.name) + '</b><small>' + escapeHtml(a.latin_name || "") + '</small></div>' +
      '<span class="compare-vs">对照</span>' +
      '<div><b>' + escapeHtml(b.name) + '</b><small>' + escapeHtml(b.latin_name || "") + '</small></div></div>' +
      '<table class="compare-table"><thead><tr><th>项目</th><th>' + escapeHtml(a.name) + '</th><th>' + escapeHtml(b.name) + '</th></tr></thead><tbody>' + rows + '</tbody></table>' +
      '<p class="confusable-hint">以上字段均来自药典卡片数据，仅供学习参考，不能替代性状鉴别与医嘱。</p>';
    document.getElementById("compareTitle").textContent = a.name + " · " + b.name + " 辨药对照";
  } catch (e) {
    content.innerHTML = '<p class="muted">加载失败：' + escapeHtml(e.message) + '</p>';
  }
}
(function bindCompareModal() {
  const m = document.getElementById("compareModal");
  if (!m) return;
  const close = () => m.classList.add("hidden");
  document.getElementById("compareClose").addEventListener("click", close);
  m.querySelector(".modal-mask").addEventListener("click", close);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
})();

function loadConfusableSection(h, root) {
  const id = h.herb_id;
  if (!id) return;
  Promise.all([
    envelopeGet("/kg/triples?subject=" + encodeURIComponent(id) + "&predicate=CONFUSABLE_WITH&size=20"),
    envelopeGet("/kg/triples?object=" + encodeURIComponent(id) + "&predicate=CONFUSABLE_WITH&size=20"),
  ]).then(([a, b]) => {
    const peers = [];
    (a.items || []).forEach((t) => { if (t.object && t.object !== id) peers.push({ id: t.object, name: t.object_name || t.object }); });
    (b.items || []).forEach((t) => { if (t.subject && t.subject !== id) peers.push({ id: t.subject, name: t.subject_name || t.subject }); });
    const uniq = [...new Map(peers.map((p) => [p.id, p])).values()];
    if (!uniq.length) return;
    const sec = document.createElement("div");
    sec.className = "detail-section confusable-section";
    sec.innerHTML =
      "<h3>易混药材（" + uniq.length + "）</h3>" +
      '<div class="confusable-list">' +
      uniq.map((p) => '<button type="button" class="confusable-item" data-herb="' + escapeHtml(p.id) + '"><b>' + escapeHtml(p.name) + '</b><span>辨药对照 →</span></button>').join("") +
      "</div>" +
      '<p class="confusable-hint">来自知识图谱「易混」关系；对照性味归经、毒性、功效与性状鉴别，避免混用。</p>';
    sec.querySelectorAll("[data-herb]").forEach((btn) =>
      btn.addEventListener("click", () => openCompare(id, btn.dataset.herb)));
    root.appendChild(sec);
  }).catch(() => {});
}

function formulaDetailHtml(f) {
  return `
      <div class="detail-title">${escapeHtml(f.name)}</div>
      <div class="detail-latin">出处：${escapeHtml(cleanSourceText(f.source) || "—")}</div>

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
        <p style="font-size:12px;color:#999">${escapeHtml(cleanSourceText(f.source))}</p>
      </div>
    `;
}

async function openFormula(formulaId) {
  try {
    const keepGraph = isCardPageOpen();
    const f = await apiGet("/formula/" + encodeURIComponent(formulaId));
    const t = currentThread();
    if (t && f.name) t.entry = f.name;
    openCardPage({
      title: f.name,
      nodeId: f.formula_id || formulaId,
      keepGraph,
      render: (root) => { root.innerHTML = formulaDetailHtml(f); },
    });
  } catch (e) {
    showToast("加载方剂失败：" + e.message, "error");
  }
}

/* 卡片页图谱「返回上一级」：把左侧知识卡片换回上一个节点（图谱由 kg_graph 负责重绘） */
window.snCardRenderLeft = async function (nodeId) {
  const left = document.getElementById("cardPageLeft");
  const titleEl = document.getElementById("cardPageTitle");
  if (!left) return;
  try {
    const node = await envelopeGet("/kg/nodes/" + encodeURIComponent(nodeId));
    if (node.type === "formula") {
      const f = await apiGet("/formula/" + encodeURIComponent(nodeId));
      if (titleEl) titleEl.textContent = f.name;
      left.innerHTML = formulaDetailHtml(f);
    } else {
      const h = await apiGet("/herb/" + encodeURIComponent(nodeId));
      if (titleEl) titleEl.textContent = h.name;
      renderHerbDetail(h, left);
    }
  } catch (e) {
    /* 保持当前卡片 */
  }
};

/* ---------- 问答 ---------- */
const qaHistory = document.getElementById("qaHistory");
const qaInput = document.getElementById("qaInput");
document.getElementById("qaSend").addEventListener("click", askQuestion);
qaInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.isComposing && !e.shiftKey) { e.preventDefault(); askQuestion(); }
});
qaInput.addEventListener("input", () => {
  qaInput.style.height = "auto";
  qaInput.style.height = Math.min(qaInput.scrollHeight, 160) + "px";
});

/* 历史会话栏折叠 */
(function bindQaSideToggle() {
  const layout = document.querySelector("#tab-recognize .qa-layout");
  const toggle = document.getElementById("qaSideToggle");
  if (!layout || !toggle) return;
  const KEY = "sn_qa_side_collapsed";
  const apply = (collapsed) => {
    layout.classList.toggle("side-collapsed", collapsed);
    toggle.textContent = collapsed ? "»" : "«";
    toggle.title = collapsed ? "展开历史会话" : "收起历史会话";
    toggle.setAttribute("aria-expanded", String(!collapsed));
  };
  let collapsed = false;
  try { collapsed = localStorage.getItem(KEY) === "1"; } catch (e) { /* ignore */ }
  apply(collapsed);
  toggle.addEventListener("click", () => {
    collapsed = !collapsed;
    apply(collapsed);
    try { localStorage.setItem(KEY, collapsed ? "1" : "0"); } catch (e) { /* ignore */ }
  });
})();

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
  /* 每次进入主页都新开一段对话：保证空态（搜索框 + 今日一药）可见；
     历史会话仍保留在左侧列表，不会丢失。 */
  const fresh = createFreeThread();
  selectThread(fresh.key);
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
const pendingThumbs = new Map();
// Files belong to a draft, never to the serialized conversation.
const photoDrafts = new WeakMap();
const photoPicker = document.getElementById("qaPhotos");
const attach = document.getElementById("qaAttach");
const previews = document.getElementById("qaPreviews");
const photoHint = document.getElementById("qaPhotoHint");
attach.onclick = () => photoPicker.click();

function addPhotoFiles(fileList) {
  const t = threads.get(active);
  if (!t || pending.has(active)) return;
  const files = [...(photoDrafts.get(t) || []), ...fileList];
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
}

photoPicker.onchange = () => {
  const picked = [...photoPicker.files];
  photoPicker.value = "";
  addPhotoFiles(picked);
};

/* 摄像头拍照：桌面端用 getUserMedia 唤醒摄像头，拍完自动加入待识别图片 */
const cameraBtn = document.getElementById("qaCamera");
const cameraModal = document.getElementById("cameraModal");
const cameraVideo = document.getElementById("cameraVideo");
const cameraCanvas = document.getElementById("cameraCanvas");
const cameraError = document.getElementById("cameraError");
const cameraShoot = document.getElementById("cameraShoot");
const cameraClose = document.getElementById("cameraClose");
const cameraCancel = document.getElementById("cameraCancel");
const cameraMask = cameraModal.querySelector(".modal-mask");
let cameraStream = null;

function showCameraError(msg) {
  cameraError.textContent = msg;
  cameraError.classList.remove("hidden");
}

function stopCameraStream() {
  if (cameraStream) {
    cameraStream.getTracks().forEach(t => t.stop());
    cameraStream = null;
  }
  cameraVideo.srcObject = null;
}

function closeCamera() {
  stopCameraStream();
  cameraModal.classList.add("hidden");
}

async function openCamera() {
  cameraModal.classList.remove("hidden");
  cameraError.classList.add("hidden");
  cameraError.textContent = "";
  cameraShoot.disabled = true;
  try {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error("当前浏览器不支持摄像头");
    }
    cameraStream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 960 } },
      audio: false,
    });
    cameraVideo.srcObject = cameraStream;
    await cameraVideo.play().catch(() => {});
    cameraShoot.disabled = false;
  } catch (err) {
    stopCameraStream();
    showCameraError(
      err && err.name === "NotAllowedError"
        ? "未获得摄像头权限，请在浏览器地址栏允许访问摄像头后重试。"
        : "无法打开摄像头：" + (err.message || err.name)
    );
  }
}

cameraBtn.onclick = openCamera;

cameraShoot.onclick = () => {
  if (!cameraStream || !cameraVideo.videoWidth) return;
  const w = cameraVideo.videoWidth;
  const h = cameraVideo.videoHeight;
  cameraCanvas.width = w;
  cameraCanvas.height = h;
  cameraCanvas.getContext("2d").drawImage(cameraVideo, 0, 0, w, h);
  cameraCanvas.toBlob(blob => {
    if (!blob) { showCameraError("拍照失败，请重试。"); return; }
    addPhotoFiles([new File([blob], "camera-" + Date.now() + ".jpg", { type: "image/jpeg" })]);
    closeCamera();
  }, "image/jpeg", 0.92);
};

cameraClose.onclick = closeCamera;
cameraCancel.onclick = closeCamera;
cameraMask.onclick = closeCamera;

/* 拖拽图片到输入框即可上传（与文件上传共用同一套校验） */
const qaComposer = document.getElementById("qaComposer");
if (qaComposer) {
  ["dragover", "dragenter"].forEach(ev =>
    qaComposer.addEventListener(ev, e => { e.preventDefault(); qaComposer.classList.add("drag-over"); }));
  ["dragleave", "drop"].forEach(ev =>
    qaComposer.addEventListener(ev, e => { e.preventDefault(); qaComposer.classList.remove("drag-over"); }));
  qaComposer.addEventListener("drop", e => {
    const dropped = e.dataTransfer && e.dataTransfer.files;
    if (dropped && dropped.length) addPhotoFiles([...dropped]);
  });
}

function renderPhotos(warning = "") {
  const t = threads.get(active);
  const files = photoDrafts.get(t) || [];
  const busy = pending.has(active);
  attach.disabled = busy || files.length >= 4;
  cameraBtn.disabled = busy || files.length >= 4;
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
  photoHint.textContent = warning || (busy ? "正在辨药，请稍候…" :
    "同一株植物 · " + files.length + "/4 张 · 可直接发送识别，也可输入问题");
}

async function identifyPhotos(files, contextId) {
  const body = new FormData();
  files.forEach(file => body.append("files", file));
  body.append("top_k", "3");
  if (contextId) body.append("context_id", contextId);
  const res = await fetch(API + "/recognize", {method: "POST", headers: authHeaders(), body});
  const packet = await res.json();
  if (!res.ok || packet.code !== 0) throw new Error(packet.message || "图片上传失败");
  const data = packet.data;
  const best = data?.results?.[0];
  const name = best?.herb_name || data?.card?.name || best?.name;
  if (data?.refused || !name) {
    const reasonText = {
      LOW_CONFIDENCE: "置信度不足，无法可靠判断药材种类，请重新拍摄清晰照片或补充叶、茎、花、果等部位",
      NOT_IN_VOCAB: "识别出的植物不在已收录的药典药材范围内，无法给出确定结论",
      NOT_A_HERB: "图中可能不是药材，无法识别",
    }[data?.reason] || "无法可靠识别，请换一张清晰的药材照片或直接输入药名";
    throw new Error(reasonText);
  }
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
      .map(t => ({
        key: t.key, subject: t.subject, turns: t.turns, updated: t.updated,
        entry: t.entry, context_id: t.context_id,
        recog: t.recog ? {name: t.recog.name, confidence: t.recog.confidence, llm: t.recog.llm, hasKg: t.recog.hasKg} : null,
      }));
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
        const recog = t.recog && t.recog.name
          ? {name: t.recog.name, confidence: t.recog.confidence, llm: t.recog.llm, hasKg: t.recog.hasKg, thumb: null}
          : null;
        threads.set(key, {key, subject: t.subject || null, turns: t.turns, updated: t.updated || 0, entry: t.entry || null, context_id: t.context_id || null, recog});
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
  const qaLayoutEl = qaHistory.closest(".qa-layout");
  if (qaLayoutEl) qaLayoutEl.classList.toggle("chat-empty", !t.turns.length && !pending.has(active));
  document.getElementById("qaTitle").textContent = t.subject?.name || "自由问答";
  document.getElementById("qaErase").disabled = !t.turns.length && !pending.has(active);
  const qaNewBtn = document.getElementById("qaNew");
  if (qaNewBtn) qaNewBtn.disabled = pending.has(active);
  if (!t.turns.length && !pending.has(active)) addQaMsg(t.subject ? "已选择" + t.subject.name + "，可以直接追问。" : welcome, "bot");
  for (const turn of t.turns) {
    addQaMsg(turn.q, "user", undefined, [], [], undefined, turn.photos || (photoResults.get(turn) || {}).thumbs);
    addQaMsg(turn.answer, "bot", turn.cite, turn.sourceTypes, turn.sourceLinks, turn.evidence);
    if (photoResults.has(turn)) renderQaRecogMsg(turn, t);
  }
  if (pending.has(active)) addQaMsg(pending.get(active), "user", undefined, [], [], undefined, pendingThumbs.get(active));
  const send = document.getElementById("qaSend");
  send.disabled = pending.has(active);
  send.textContent = send.disabled ? (photoDrafts.get(t)?.length ? "辨药中…" : "研药中…") : "发送";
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

function evidenceTypeLabel(t) {
  return {VECTOR:"古籍原文", WEB:"联网资料", TERM:"术语库", KG:"图谱关系", PLANT:"植物形态", PHARMACOPOEIA:"药典条目"}[t] || "知识图谱";
}
// The thread's active herb can change after every answer. Only use turn-local data.
function evidenceCards(evidence, entry, subject) {
  const herbs = new Map();
  const formulas = new Map();
  for (const ref of evidence.refs || []) {
    if (ref.source_type !== "KG" || !ref.doc_id) continue;
    const parts = (ref.section || "").split("·");
    const field = parts.pop();
    if (field === "方剂条目" || field === "方剂组成") {
      if (ref.title) formulas.set(ref.doc_id, {kind: "formula", id: ref.doc_id, name: ref.title});
    } else if (parts.length >= 2 && ref.title === "中国药典" && field !== "配伍禁忌") {
      const name = parts.pop();
      if (name) herbs.set(name, {kind: "herb", id: ref.doc_id, name});
    }
  }
  // KG herb references carry the canonical medicinal material name; use it
  // instead of a colloquial query alias such as 枸杞 -> 枸杞子.
  const names = evidence.comparison?.length ? evidence.comparison.slice() : entry ? [entry] : [];
  if (names.length) {
    return names.map(name => {
      if (subject?.name === name && subject.id) return {kind: subject.kind, id: subject.id, name};
      const canonical = herbs.get(name);
      if (canonical) return canonical;
      const formula = [...formulas.values()].find(card => card.name === name);
      return formula || {kind: "herb", name};
    });
  }
  return [...herbs.values(), ...formulas.values()];
}

function resolveEntityCard(subject, name) {
  if (!name) return;
  if (subject && subject.kind === "formula" && subject.id) { openFormula(subject.id); return; }
  if (subject && subject.kind === "herb" && subject.id) { openHerb(subject.id); return; }
  apiGet("/herbs?q=" + encodeURIComponent(name) + "&size=5").then((d) => {
    const hit = (d.items || []).find((x) => x.name === name);
    if (hit) openHerb(hit.herb_id); else showToast("未找到药材：" + name, "error");
  }).catch((e) => showToast("加载失败：" + e.message, "error"));
}
function renderEvidenceAnswer(div, text, evidence) {
  const {refs, count, fallback} = evidence;
  let evBody = null;
  let evToggle = null;
  const setChainOpen = (open) => {
    if (!evBody || !evToggle) return;
    evBody.hidden = !open;
    evToggle.setAttribute("aria-expanded", String(open));
    evToggle.textContent = open ? "收起 ▴" : "展开 ▾";
    const chainEl = evToggle.closest(".ev-chain");
    if (chainEl) chainEl.classList.toggle("is-open", open);
  };
  const groups = new Map();
  const cards = refs.map((ref, i) => {
    const type = ref.source_type || "KG";
    const item = document.createElement("div");
    item.className = "ev-card ev-" + String(type).toLowerCase();
    item.tabIndex = -1;
    const title = document.createElement("strong");
    const name = ref.source_type === "WEB" || String(ref.title || "").startsWith("《") ? ref.title : "《" + ref.title + "》";
    title.textContent = "[" + (i + 1) + "] " + name + " " + (ref.section || "");
    const snip = document.createElement("div");
    snip.className = "ev-snippet";
    snip.textContent = ref.snippet || "";
    item.append(title, snip);
    if (ref.url && ref.url.startsWith("https://")) {
      const link = document.createElement("a");
      link.href = ref.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = "查看原网页 ↗";
      item.append(link);
    }
    if (!groups.has(type)) groups.set(type, []);
    groups.get(type).push(item);
    return item;
  });
  const paragraphs = text.trim().split(/\n\n+/);
  const comparison = evidence.comparison;
  if (comparison) {
    const title = document.createElement("h4");
    title.textContent = comparison.join("与") + "的对比";
    div.append(title);
  }
  const grouped = comparison || paragraphs.some(line => /^[^\n｜]{1,20}｜/.test(line));
  let previous = "";
  for (let line of paragraphs) {
    const group = /^([^\n｜]{1,20})｜/.exec(line);
    if (group) line = line.slice(group[0].length);
    const ids = [...line.matchAll(/\[(\d+)\]/g)].map(m => Number(m[1]) - 1);
    const used = ids.map(i => refs[i]).filter(Boolean);
    const fields = used.map(r => r.section.split("·").pop());
    const heading = group ? group[1] : grouped ? "" :
      used.length && used.every(r => r.source_type === "VECTOR") ? (/别名|又称|又名|释名/.test(line) ? "古籍别名" : "古籍记载") :
      used.length && used.every(r => r.source_type === "WEB") ? (/性状|外观/.test(line) ? "药材性状" : "联网补充") :
      fields.includes("方剂条目") ? "相关方剂" :
      fields.some(f => ["禁忌", "配伍禁忌", "毒性"].includes(f)) ? "使用注意" :
      fields.some(f => ["功效", "主治"].includes(f)) ? "功效与主治" :
      fields.some(f => ["性味", "归经"].includes(f)) ? "性味与归经" : "";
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
      const target = id && cards[Number(id[1]) - 1];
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
      button.setAttribute("aria-label", "查看来源 " + id[1] + " " + refs[Number(id[1]) - 1].title);
      button.onclick = () => {
        setChainOpen(true);
        target.focus({preventScroll: true});
        qaHistory.scrollTop += target.getBoundingClientRect().top - qaHistory.getBoundingClientRect().top - 18;
      };
      p.append(button);
    }
    div.append(p);
  }
  const note = document.createElement("small");
  note.className = "qa-source-hint";
  note.textContent = refs.some(r => r.source_type === "WEB") ? "联网内容由 AI 整理，可点击编号核对网页。" :
    fallback ? "以上为知识库摘录，可点击编号查看对应证据摘录。" : "";
  if (note.textContent) div.append(note);

  /* 证据链：可折叠；按来源分栏（古籍原文 / 图谱关系 / 术语 / 药典 / 联网…） */
  const chain = document.createElement("div");
  chain.className = "ev-chain";
  const head = document.createElement("div");
  head.className = "ev-head";
  const seal = document.createElement("span");
  seal.className = "seal";
  seal.textContent = "证据链";
  const tip = document.createElement("span");
  tip.className = "ev-tip";
  tip.textContent = fallback ? "以下为知识库摘录，供参考" : "以下为本次回答引用的证据摘录";
  const chipBox = document.createElement("span");
  chipBox.className = "ev-chips";
  for (const [type, list] of groups) {
    const chip = document.createElement("span");
    chip.className = "ev-chip";
    chip.textContent = evidenceTypeLabel(type) + " " + list.length;
    chipBox.append(chip);
  }
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "ev-toggle";
  toggle.setAttribute("aria-expanded", "false");
  toggle.title = "展开 / 收起证据链";
  toggle.textContent = "展开 ▾";
  head.append(seal, tip, chipBox, toggle);

  const body = document.createElement("div");
  body.className = "ev-body";
  body.hidden = true;
  const grid = document.createElement("div");
  grid.className = "ev-grid";
  for (const [type, list] of groups) {
    const col = document.createElement("section");
    col.className = "ev-col";
    const h = document.createElement("h5");
    h.textContent = evidenceTypeLabel(type) + "（" + list.length + "）";
    col.append(h);
    list.forEach((c) => col.append(c));
    grid.append(col);
  }
  body.append(grid);
  const linkedCards = evidence.cards ?? evidenceCards(evidence);
  if (linkedCards.length) {
    const actions = document.createElement("div");
    actions.className = "ev-actions";
    for (const card of linkedCards) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn-ghost ev-card-btn";
      btn.textContent = (card.kind === "formula" ? "方剂" : "药典") + "卡片 · 查看「" + card.name + "」";
      btn.addEventListener("click", () => resolveEntityCard(card, card.name));
      actions.append(btn);
    }
    body.append(actions);
  }
  chain.append(head, body);
  evBody = body;
  evToggle = toggle;
  toggle.addEventListener("click", () => setChainOpen(evBody.hidden));
  div.append(chain);
}
function addQaMsg(text, who, cite, sourceTypes = [], sourceLinks = [], evidence, photos) {
  const div = document.createElement("div");
  div.className = "qa-msg " + who;
  let display = text;
  let strip = null;
  if (Array.isArray(photos) && photos.length) {
    strip = document.createElement("div");
    strip.className = "qa-user-thumbs";
    photos.forEach((src) => {
      const img = document.createElement("img");
      img.src = src;
      img.alt = "上传图片";
      strip.append(img);
    });
    display = String(text == null ? "" : text).replace(/^\uD83D\uDCF7 \d+ \u5F20\u56FE\u7247\s*/, "");
  }
  if (evidence?.refs?.length && who === "bot") {
    div.classList.add("qa-grounded");
    renderEvidenceAnswer(div, text, evidence);
    qaHistory.append(div);
    qaHistory.scrollTop += div.getBoundingClientRect().top - qaHistory.getBoundingClientRect().top;
    return;
  }
  div.textContent = display;
  if (strip) div.prepend(strip);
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

/* ---------- 自定义确认弹层（替代浏览器 confirm，用于“清空本对话”） ---------- */
const confirmUi = document.getElementById("confirmModal");
let confirmResolve = null;
function askConfirm(options) {
  options = options || {};
  return new Promise((resolve) => {
    if (!confirmUi) { resolve(window.confirm(options.message || "")); return; }
    const titleEl = document.getElementById("confirmTitle");
    const msgEl = document.getElementById("confirmMessage");
    const okEl = document.getElementById("confirmOk");
    const cancelEl = document.getElementById("confirmCancel");
    titleEl.textContent = options.title || "请确认";
    msgEl.textContent = options.message || "";
    okEl.textContent = options.okText || "确定";
    cancelEl.textContent = options.cancelText || "取消";
    confirmResolve = resolve;
    confirmUi.classList.remove("hidden");
    if (cancelEl) cancelEl.focus();
  });
}
function closeConfirm(result) {
  if (!confirmUi || confirmUi.classList.contains("hidden")) return;
  confirmUi.classList.add("hidden");
  const fn = confirmResolve;
  confirmResolve = null;
  if (fn) fn(!!result);
}
(function bindConfirmModal() {
  if (!confirmUi) return;
  document.getElementById("confirmCancel").addEventListener("click", () => closeConfirm(false));
  document.getElementById("confirmOk").addEventListener("click", () => closeConfirm(true));
  confirmUi.querySelector(".modal-mask").addEventListener("click", () => closeConfirm(false));
  document.addEventListener("keydown", (e) => {
    if (confirmUi.classList.contains("hidden")) return;
    if (e.key === "Escape") { e.preventDefault(); closeConfirm(false); }
    else if (e.key === "Enter") { e.preventDefault(); closeConfirm(true); }
  });
})();

document.getElementById("qaErase").onclick = async () => {
  const t = threads.get(active);
  const ok = await askConfirm({
    title: "清空本对话",
    message: "清空「" + (t.subject?.name || "自由问答") + "」的全部记录？其他会话不受影响。",
    okText: "确定清空",
    cancelText: "取消",
  });
  if (!ok) return;
  if (threads.get(active) !== t) return;
  const key = active;
  threads.delete(key);
  threads.set(key, {key, subject: t.subject, turns: [], updated: 0, entry: null, context_id: null, recog: null});
  pending.delete(key);
  pendingThumbs.delete(key);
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

function recogConfusableIds(herbId) {
  return Promise.all([
    envelopeGet("/kg/triples?subject=" + encodeURIComponent(herbId) + "&predicate=CONFUSABLE_WITH&size=10"),
    envelopeGet("/kg/triples?object=" + encodeURIComponent(herbId) + "&predicate=CONFUSABLE_WITH&size=10"),
  ]).then(([a, b]) => {
    const out = [];
    (a.items || []).forEach((t) => { if (t.object && t.object !== herbId) out.push({ id: t.object, name: t.object_name || t.object }); });
    (b.items || []).forEach((t) => { if (t.subject && t.subject !== herbId) out.push({ id: t.subject, name: t.subject_name || t.subject }); });
    return [...new Map(out.map((p) => [p.id, p])).values()];
  }).catch(() => []);
}

function renderQaRecogMsg(turn, thread) {
  const info = photoResults.get(turn) || {};
  const results = info.results || [];
  const thumbs = info.thumbs || [];
  const contextId = info.contextId;
  const llm = !!info.llm;
  const box = document.createElement("div");
  box.className = "qa-msg bot qa-recog-msg";
  const strip = document.createElement("div");
  strip.className = "thumbs";
  box.append(strip);
  const top = results[0];
  if (top && (llm || top.confidence < HIGH_CONF)) {
    const warn = document.createElement("div");
    warn.className = "recog-warn";
    warn.textContent = "识别不够确定：请点选更相符的候选，或补充叶形、茎、花色、气味等特征再问。";
    box.append(warn);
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
  box.append(choices);
  const sel = results.find((r) => r.name === thread.recog?.name) || top;
  if (sel) {
    /* 回答里的图片改用数据库药材图（/herb 的 image），不再重复展示用户上传的照片 */
    if (sel.herb_id) {
      const showDbImage = (url) => {
        if (!url || !box.isConnected) return;
        strip.innerHTML = "";
        const img = document.createElement("img");
        img.src = url;
        img.alt = (sel.name || "") + " · 药典药材图";
        strip.append(img);
      };
      if (info.card && info.card.herb_id === sel.herb_id && info.card.image) showDbImage(info.card.image);
      else apiGet("/herb/" + encodeURIComponent(sel.herb_id)).then((h) => { if (h && h.image) showDbImage(h.image); }).catch(() => {});
    }
    const basis = document.createElement("div");
    basis.className = "recog-basis";
    const bits = [];
    bits.push("图像识别" + (llm ? "（大模型兜底）" : "模型") +
      (sel.confidence != null && !llm ? "给出 Top1 置信度 " + (sel.confidence * 100).toFixed(1) + "%" : "给出候选"));
    bits.push(sel.herb_id ? ("图谱核对：已关联药典卡片" + (sel.part ? "（" + sel.part + "）" : "")) : "图谱核对：未关联到药典卡片");
    basis.innerHTML = '<strong>依何辨之</strong><span>' + bits.map(escapeHtml).join("；") + "</span>";
    const confBox = document.createElement("div");
    confBox.className = "recog-confusable";
    basis.appendChild(confBox);
    if (sel.herb_id) {
      recogConfusableIds(sel.herb_id).then((peers) => {
        if (!peers.length || !box.isConnected) return;
        confBox.innerHTML = "<small>图谱「易混」核对：" + peers.map((p) => escapeHtml(p.name)).join("、") + "</small>" +
          peers.map((p) => '<button type="button" class="recog-compare" data-herb="' + escapeHtml(p.id) + '">与' + escapeHtml(p.name) + '对照 →</button>').join("");
        confBox.querySelectorAll(".recog-compare").forEach((btn) =>
          btn.addEventListener("click", () => openCompare(sel.herb_id, btn.dataset.herb)));
      });
    }
    box.append(basis);
    /* 按药名查看知识卡片：已关联药典卡片直接打开；未关联则按药名查询 */
    const cardActions = document.createElement("div");
    cardActions.className = "recog-card-actions";
    const openCardBtn = document.createElement("button");
    openCardBtn.type = "button";
    openCardBtn.className = "recog-open-card";
    openCardBtn.textContent = "查看「" + (sel.name || "药材") + "」知识卡片 →";
    openCardBtn.title = sel.herb_id ? "打开该药材的知识卡片" : "按药名查询并打开知识卡片";
    openCardBtn.addEventListener("click", () => {
      if (sel.herb_id) openHerb(sel.herb_id);
      else resolveEntityCard(null, sel.name);
    });
    cardActions.append(openCardBtn);
    box.append(cardActions);
    /* 接着问只在“当前最后一条且没有新提问在途”时显示：用户继续对话后旧识别结果的接着问不再显示 */
    const isLastTurn = thread.turns[thread.turns.length - 1] === turn;
    if (isLastTurn && !pending.has(active)) {
      const asks = document.createElement("div");
      asks.className = "recog-followups";
      const label = document.createElement("span");
      label.textContent = "接着问：";
      asks.append(label);
      ["有哪些含它的经典方剂？", "古籍怎么记载它？", "它有什么禁忌？"].forEach((q) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "recog-followup";
      chip.textContent = q;
      chip.addEventListener("click", () => {
        if (thread !== currentThread() || pending.has(active)) return;
        qaInput.value = q;
        qaInput.dispatchEvent(new Event("input"));
        askQuestion();
      });
      asks.append(chip);
      });
      box.append(asks);
    }
  }
  qaHistory.appendChild(box);
  qaHistory.scrollTop = qaHistory.scrollHeight;
}
async function askQuestion() {
  const q = qaInput.value.trim();
  const key = active;
  const origin = threads.get(key);
  const files = photoDrafts.get(origin) || [];
  if ((!q && !files.length) || pending.has(key)) return;
  let thumbs = [];
  if (files.length) thumbs = (await Promise.all(files.map(makeThumb))).filter(Boolean);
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
  pendingThumbs.set(key, thumbs);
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
      const photo = await identifyPhotos(files, origin.context_id);
      if (threads.get(key) !== origin) return;
      identifying = false;
      photoDrafts.delete(origin);
      photoResult = {llm: !!photo.llm_fallback, results: photo.results, contextId: photo.context_id || null, thumbs, card: photo.card || null, engine: photo.engine || ""};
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
        web_mode: files.length ? "off" : "auto",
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
      if (data.candidates?.length && !data.candidates.every(name => answer.includes(name))) answer += "\n可能指：" + data.candidates.join("、") + "（请回复药名或序号确认）";
      turn = {q: label, answer, sourceTypes: data.source_types || [],
              sourceLinks: (data.citations || []).map(c => c.url), cite: sources.join("\n\n")};
      if (["KG","VECTOR","HYBRID","WEB"].includes(data.route) && data.citations?.length && !data.refused) {
        turn.evidence = {
          comparison: data.is_comparison ? data.matches : null,
          refs: data.citations, count: data.evidence_count ?? data.citations.length,
          fallback: (data.degraded_reasons || []).some(r => r.includes("local_excerpts")),
        };
        turn.evidence.cards = evidenceCards(turn.evidence, data.entry, origin.subject);
        delete turn.cite;
        delete turn.sourceLinks;
      }
    }
  } catch (e) {
    if (identifying) {
      photoDrafts.delete(origin);
      origin.awaitingChoice = false;
      // 识别失败不引入实体、后端也未动 context：保留 context_id，别切断之前识别的历史。
      origin.entry = origin.recog = null;
      if (active === key) renderRecogCtx();
    }
    turn = {q: label, answer: identification + (identifying ? "识别失败：" : "问答服务暂不可用：") + e.message};
  }
  if (threads.get(key) !== origin) return;
  pending.delete(key);
  pendingThumbs.delete(key);
  if (thumbs.length && !turn.photos) turn.photos = thumbs;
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

/* 用户身份显示：vip / 普通用户 / 管理员（后端 user.role：user / admin / vip） */
function identityKey(role) {
  const r = String(role || "").trim().toLowerCase();
  if (r === "admin" || r === "administrator" || r === "管理员") return "admin";
  if (r === "vip" || r === "会员") return "vip";
  return "user";
}
function identityLabel(role) {
  const k = identityKey(role);
  return k === "admin" ? "管理员" : k === "vip" ? "VIP" : "普通用户";
}
function isAdminSession() {
  const u = currentUser();
  return !!(u && getToken() && identityKey(u.role) === "admin");
}
function syncAdminTab() {
  const tab = document.querySelector('.tab[data-tab="admin"]');
  const allowed = isAdminSession();
  if (tab) tab.hidden = !allowed;
  if (allowed) return;
  const panel = document.getElementById("tab-admin");
  if (panel && panel.classList.contains("active")) {
    const reco = document.querySelector('.tab[data-tab="recognize"]');
    if (reco) reco.click();
  }
}
function closeUserMenu() {
  const panel = document.getElementById("userMenuPanel");
  const btn = document.getElementById("userMenuBtn");
  if (panel) panel.classList.add("hidden");
  if (btn) btn.setAttribute("aria-expanded", "false");
}
async function switchAccount() {
  try { await envelopePost("/auth/logout", {}); } catch (e) { /* token 已失效也照常清本地 */ }
  clearAuth();
  openAuth("login");
}
document.addEventListener("click", (e) => {
  const panel = document.getElementById("userMenuPanel");
  if (!panel || panel.classList.contains("hidden")) return;
  if (e.target.closest && e.target.closest("#userMenu")) return;
  closeUserMenu();
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const panel = document.getElementById("userMenuPanel");
  if (!panel || panel.classList.contains("hidden")) return;
  closeUserMenu();
  const btn = document.getElementById("userMenuBtn");
  if (btn) btn.focus();
});
function renderAuth() {
  const area = document.getElementById("authArea");
  const user = currentUser();
  const logged = !!(user && getToken());
  if (logged) {
    const roleKey = identityKey(user.role);
    const roleText = identityLabel(user.role);
    area.innerHTML = `
      <div class="user-menu" id="userMenu">
        <button type="button" class="user-chip role-${roleKey}" id="userMenuBtn" aria-haspopup="true" aria-expanded="false" aria-controls="userMenuPanel" title="账号：${escapeHtml(user.account || "")} · 角色：${escapeHtml(user.role || "user")}">
          <span class="user-avatar">${escapeHtml((user.nickname || user.account || "?").charAt(0).toUpperCase())}</span>
          <span class="user-meta">
            <span class="user-name">${escapeHtml(user.nickname || user.account)}</span>
            <span class="user-identity role-${roleKey}">${escapeHtml(roleText)}</span>
          </span>
          <span class="user-caret" aria-hidden="true">▾</span>
        </button>
        <div class="user-menu-panel hidden" id="userMenuPanel" role="menu" aria-label="用户菜单">
          <div class="user-menu-head">
            <div class="user-menu-nick">${escapeHtml(user.nickname || user.account || "")}</div>
            <div class="user-menu-acct">账号：${escapeHtml(user.account || "—")}</div>
            <div class="user-menu-role"><span class="user-identity role-${roleKey}">${escapeHtml(roleText)}</span></div>
          </div>
          <div class="user-menu-sep"></div>
          <button type="button" class="user-menu-item" id="userMenuSwitch" role="menuitem">切换账号</button>
          <button type="button" class="user-menu-item is-danger" id="userMenuLogout" role="menuitem">退出登录</button>
        </div>
      </div>
    `;
    const menuBtn = document.getElementById("userMenuBtn");
    const menuPanel = document.getElementById("userMenuPanel");
    menuBtn.addEventListener("click", () => {
      const open = menuPanel.classList.contains("hidden");
      menuPanel.classList.toggle("hidden", !open);
      menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
    });
    document.getElementById("userMenuLogout").addEventListener("click", () => { closeUserMenu(); doLogout(); });
    document.getElementById("userMenuSwitch").addEventListener("click", () => { closeUserMenu(); switchAccount(); });
  } else {
    area.innerHTML = `
      <button type="button" class="auth-btn" id="loginBtn">登录</button>
      <button type="button" class="auth-btn ghost" id="registerBtn">注册</button>
    `;
    document.getElementById("loginBtn").addEventListener("click", () => openAuth("login"));
    document.getElementById("registerBtn").addEventListener("click", () => openAuth("register"));
  }
  renderWelcome(logged, user);
  syncAdminTab();
}

/* 欢迎页（进入正式功能前的入口） */
function prefersReducedMotion() {
  return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
}

/* 进入主界面时：内容与左侧“古文”从书页里浮出 */
function playAppEnter() {
  const shell = document.querySelector(".app-shell");
  if (!shell || prefersReducedMotion()) return;
  shell.classList.remove("app-enter");
  void shell.offsetWidth;
  shell.classList.add("app-enter");
  setTimeout(() => shell.classList.remove("app-enter"), 2200);
}

/* 书籍片头：先看到合上的线装书 → 翻开 → 书页内容浮现 */
(function bindBookIntro() {
  const page = document.getElementById("welcomePage");
  const cover = document.getElementById("bookClosed");
  const skip = document.getElementById("bookSkip");
  if (!page || !cover) return;
  let opened = false;
  let seen = false;
  try { seen = sessionStorage.getItem("sn_book_intro") === "1"; } catch (e) { /* 忽略 */ }
  const finish = () => {
    page.classList.remove("is-closed", "is-opening", "leaving");
    page.classList.add("is-open");
  };
  const open = () => {
    if (opened) return;
    opened = true;
    try { sessionStorage.setItem("sn_book_intro", "1"); } catch (e) { /* 忽略 */ }
    if (prefersReducedMotion()) { finish(); return; }
    page.classList.remove("is-closed");
    page.classList.add("is-opening");
    setTimeout(finish, 900);
  };
  if (seen || prefersReducedMotion()) { finish(); return; }
  cover.addEventListener("click", open);
  cover.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); }
  });
  if (skip) skip.addEventListener("click", open);
  cover.addEventListener("mouseenter", open);   // 鼠标移到书本上才开始翻开（不再自动翻开）
})();

function showWelcome() {
  const w = document.getElementById("welcomePage");
  if (!w) return;
  w.classList.remove("hidden", "leaving", "is-closed", "is-opening");
  w.classList.add("is-open");
}

function hideWelcome() {
  const w = document.getElementById("welcomePage");
  if (!w || w.classList.contains("hidden")) return;
  playAppEnter();
  if (prefersReducedMotion()) { w.classList.add("hidden"); return; }
  w.classList.add("leaving");
  setTimeout(() => { w.classList.add("hidden"); w.classList.remove("leaving"); }, 380);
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

/* ---------- 今日一药（空态卡片；内容全部来自现有接口） ---------- */
function dateHash(str) {
  let h = 0;
  for (let i = 0; i < str.length; i++) h = (h * 31 + str.charCodeAt(i)) >>> 0;
  return h;
}
async function renderDailyHerb() {
  const box = document.getElementById("dailyHerb");
  if (!box) return;
  try {
    const list = await apiGet("/herbs?page=0&size=1");
    const total = list.total || 0;
    if (!total) { box.hidden = true; return; }
    const day = new Date().toISOString().slice(0, 10);
    const idx = dateHash(day) % total;
    const one = await apiGet("/herbs?page=" + idx + "&size=1");
    const item = (one.items || [])[0];
    if (!item) { box.hidden = true; return; }
    const h = await apiGet("/herb/" + encodeURIComponent(item.herb_id));
    const effects = (h.effects || []).slice(0, 4);
    box.hidden = false;
    box.innerHTML =
      '<div class="daily-herb-head">' +
        '<span class="seal daily-herb-seal">今日一药</span>' +
        '<span class="daily-herb-date">' + escapeHtml(day) + '</span>' +
        '</div>' +
      '<div class="daily-herb-body">' +
        '<div class="daily-herb-name">' + escapeHtml(h.name) + '</div>' +
        '<div class="daily-herb-latin">' + escapeHtml(h.latin_name || "") + '</div>' +
        '<div class="daily-herb-tags">' +
          (h.nature ? '<span class="tag">' + escapeHtml(h.nature) + '</span>' : "") +
          ((h.meridian || []).length ? '<span class="tag">归经：' + escapeHtml(h.meridian.join("、")) + '</span>' : "") +
          (h.toxicity ? '<span class="tag">' + escapeHtml(h.toxicity) + '</span>' : "") +
        '</div>' +
        (effects.length ? '<div class="daily-herb-effects">功效：' + escapeHtml(effects.join("、")) + '</div>' : "") +
        '<div class="daily-herb-actions">' +
          '<button type="button" class="btn-ghost daily-herb-open">查看药典卡片</button>' +
          '<button type="button" class="btn-ghost daily-herb-ask">问它：有哪些功效与禁忌？</button>' +
        '</div>' +
      '</div>';
    box.querySelector(".daily-herb-open").addEventListener("click", () => openHerb(h.herb_id || item.herb_id));
    box.querySelector(".daily-herb-ask").addEventListener("click", () => {
      qaInput.value = "请介绍「" + h.name + "」的功效与禁忌。";
      qaInput.dispatchEvent(new Event("input"));
      qaInput.focus();
    });
  } catch (e) {
    box.hidden = true;
  }
}

/* ---------- 侧栏：今日一药 + 知识图谱规模 ---------- */
async function renderSidebarToday() {
  const box = document.getElementById("sidebarToday");
  const body = document.getElementById("sidebarTodayBody");
  if (!box || !body) return;
  try {
    const list = await apiGet("/herbs?page=0&size=1");
    const total = list.total || 0;
    if (!total) { box.hidden = true; return; }
    const day = new Date().toISOString().slice(0, 10);
    const idx = dateHash(day) % total;
    const one = await apiGet("/herbs?page=" + idx + "&size=1");
    const item = (one.items || [])[0];
    if (!item) { box.hidden = true; return; }
    const h = await apiGet("/herb/" + encodeURIComponent(item.herb_id));
    const dateEl = document.getElementById("sidebarTodayDate");
    if (dateEl) dateEl.textContent = day.slice(5);
    const bits = [];
    if (h.nature) bits.push(h.nature);
    if ((h.meridian || []).length) bits.push("归经 " + h.meridian.join("、"));
    const effects = (h.effects || []).slice(0, 2);
    if (effects.length) bits.push(effects.join("、"));
    body.innerHTML =
      '<span class="sidebar-today-name">' + escapeHtml(h.name) + '</span>' +
      '<span class="sidebar-today-meta">' + escapeHtml(bits.join(" · ")) + '</span>';
    body.disabled = false;
    body.onclick = function () { openHerb(h.herb_id || item.herb_id); };
  } catch (e) {
    const meta = body.querySelector(".sidebar-today-meta");
    if (meta) meta.textContent = "暂不可用";
    body.disabled = true;
  }
}
/* 侧栏本草箴言（静态古籍摘句，可点击换一句） */
const SIDEBAR_QUOTES = [
  { text: "药有酸咸甘苦辛五味，又有寒热温凉四气。", src: "《神农本草经·序录》" },
  { text: "神农尝百草，一日而遇七十毒。", src: "《淮南子·修务训》" },
  { text: "上药一百二十种为君，主养命以应天。", src: "《神农本草经·序录》" },
];
function initSidebarQuote() {
  const textEl = document.getElementById("sidebarQuoteText");
  const srcEl = document.getElementById("sidebarQuoteSrc");
  const swap = document.getElementById("sidebarQuoteSwap");
  if (!textEl || !srcEl) return;
  let qidx = 0;
  const show = function (i) {
    const q = SIDEBAR_QUOTES[i % SIDEBAR_QUOTES.length];
    textEl.textContent = q.text;
    srcEl.textContent = "——" + q.src;
  };
  show(0);
  if (swap) swap.addEventListener("click", function () {
    qidx = (qidx + 1) % SIDEBAR_QUOTES.length;
    show(qidx);
  });
}

/* ---------- 背景音乐（原创国风配乐，可开关并记住偏好） ---------- */
const BGM_KEY = "sn_bgm_on";
let bgmAudio = null;
let bgmPending = false;
let bgmUnlockBound = false;
let bgmErrorNotified = false;

function bgmPlaying() {
  return !!bgmAudio && !bgmAudio.paused && !bgmAudio.ended;
}
function syncBgmUi() {
  const on = bgmPlaying();
  document.querySelectorAll(".music-toggle").forEach(function (btn) {
    btn.classList.toggle("is-playing", on);
    btn.classList.toggle("is-pending", bgmPending && !on);
    btn.setAttribute("aria-checked", String(on));
    btn.setAttribute("title", on ? "关闭背景音乐" : (bgmPending ? "点击任意处继续播放背景音乐" : "开启背景音乐"));
    const st = btn.querySelector(".music-state");
    if (st) st.textContent = on ? "开" : (bgmPending ? "待播" : "关");
  });
}
function detachBgmUnlock() {
  if (!bgmUnlockBound) return;
  document.removeEventListener("pointerdown", bgmUnlock, true);
  document.removeEventListener("keydown", bgmUnlock, true);
  bgmUnlockBound = false;
}
async function bgmPlay(report) {
  if (!bgmAudio) return false;
  bgmAudio.volume = 0.42;
  try {
    await bgmAudio.play();
    bgmPending = false;
    syncBgmUi();
    return true;
  } catch (e) {
    syncBgmUi();
    if (report && !bgmErrorNotified) {
      bgmErrorNotified = true;
      showToast("背景音乐无法播放，请检查音频文件或浏览器声音设置", "error");
    }
    return false;
  }
}
function bgmPause() {
  bgmPending = false;
  detachBgmUnlock();
  if (bgmAudio) bgmAudio.pause();
  syncBgmUi();
}
function toggleBgm() {
  if (!bgmAudio) return;
  if (bgmPlaying()) {
    localStorage.setItem(BGM_KEY, "0");
    bgmPause();
    return;
  }
  localStorage.setItem(BGM_KEY, "1");
  bgmPending = false;
  bgmPlay(true);
}
function bgmUnlock(ev) {
  // 点击音乐按钮时交给按钮自己的 click 处理，避免先自动播放又立刻被关掉
  if (ev && ev.target && ev.target.closest && ev.target.closest(".music-toggle")) {
    detachBgmUnlock();
    return;
  }
  if (bgmPlaying()) { detachBgmUnlock(); return; }
  bgmPlay(false).then(function (ok) { if (ok) detachBgmUnlock(); });
}
function initBgm() {
  bgmAudio = document.getElementById("bgmAudio");
  if (!bgmAudio) return;
  bgmAudio.volume = 0.42;
  document.querySelectorAll(".music-toggle").forEach(function (btn) {
    btn.addEventListener("click", toggleBgm);
  });
  bgmAudio.addEventListener("play", syncBgmUi);
  bgmAudio.addEventListener("pause", syncBgmUi);
  bgmAudio.addEventListener("ended", syncBgmUi);
  bgmAudio.addEventListener("error", function () {
    bgmPending = false;
    detachBgmUnlock();
    syncBgmUi();
    if (!bgmErrorNotified) {
      bgmErrorNotified = true;
      showToast("背景音乐加载失败，请刷新页面后重试", "error");
    }
  });
  syncBgmUi();
  if (localStorage.getItem(BGM_KEY) !== "1") return;
  // 浏览器通常限制无交互自动播放：先尝试一次，被拦截后等首次点击/按键恢复
  bgmPending = true;
  syncBgmUi();
  bgmPlay(false).then(function (ok) {
    if (ok) return;
    if (localStorage.getItem(BGM_KEY) !== "1") return;
    bgmPending = true;
    syncBgmUi();
    bgmUnlockBound = true;
    document.addEventListener("pointerdown", bgmUnlock, true);
    document.addEventListener("keydown", bgmUnlock, true);
  });
}

/* ---------- 启动 ---------- */
renderAuth();
restoreSession().finally(switchHistory);
loadHerbs();
loadFormulas();
renderDailyHerb();
renderSidebarToday();
initSidebarQuote();
initBgm();
