/* ========== 神农智鉴 · 图谱管理（三元库） ==========
   依赖 app.js 暴露的全局：API、authHeaders、escapeHtml、getToken
   后端接口：/v1/kg/*
*/
(() => {
  "use strict";

  const state = {
    page: { triples: 0, nodes: 0, log: 0 },
    size: 30,
    total: { triples: 0, nodes: 0, log: 0 },
    filters: { subject: "", predicate: "", object: "" },
    nodeFilter: { type: "", q: "" },
    schema: { node_types: [], predicates: [], editable_attrs: [] },
    editingTriple: null,
    editingNode: null,
    loaded: false,
  };

  const $ = (id) => document.getElementById(id);

  function predLabel(p) { return (state.schema.predicate_labels || {})[p] || p; }

  // 与后端 app/core/config/kg.py 的 EDITABLE_ATTRS 保持一致；
  // /kg/schema 加载失败时兜底，避免把只读字段提交上去。
  const FALLBACK_EDITABLE_ATTRS = [
    "name", "latin", "aliases", "part", "plant_latin", "toxic", "toxicity",
    "origin_plant", "nature", "meridians", "efficacy", "indications",
    "dosage", "processing", "storage", "identification", "contraindications",
    "usage", "harvest", "source", "no", "name_zh", "name_latin", "tier",
  ];
  function editableAttrs() {
    const list = (state.schema && state.schema.editable_attrs) || [];
    return new Set(list.length ? list : FALLBACK_EDITABLE_ATTRS);
  }

function canManage() {
  try {
    const u = typeof currentUser === "function" ? currentUser() : null;
    return !!(u && typeof getToken === "function" && getToken()
      && String(u.role || "").toLowerCase() === "admin");
  } catch (e) { return false; }
}

  function stateRow(cols, kind, text, retry) {
    const icon = kind === "loading"
      ? '<span class="state-spinner" aria-hidden="true"></span>'
      : '<span class="state-icon" aria-hidden="true">' + (kind === "error" ? "!" : "·") + "</span>";
    return '<tr><td colspan="' + cols + '"><div class="state-box state-' + kind + ' is-compact">' + icon +
      '<span class="state-text">' + escapeHtml(text || "") + "</span>" +
      (retry ? ' <button type="button" class="state-retry">重试</button>' : "") + "</div></td></tr>";
  }
  function bindTableRetry(tbodyId, fn) {
    const box = $(tbodyId);
    if (!box) return;
    const btn = box.querySelector(".state-retry");
    if (btn) btn.addEventListener("click", fn);
  }

  /* ---------- 请求 ---------- */
  async function api(method, path, body) {
    const opts = { method, headers: authHeaders() };
    if (body !== undefined) {
      opts.headers = authHeaders({ "Content-Type": "application/json" });
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(API + path, opts);
    const json = await res.json().catch(() => ({}));
    if (!res.ok || json.code !== 0) {
      throw new Error(json.message || json.error || ("HTTP " + res.status));
    }
    return json.data;
  }

  /* ---------- 统计 ---------- */
  async function loadStats() {
    try {
      const s = await api("GET", "/kg/stats");
      $("adminBackend").textContent = "后端：" + (s.backend || "sqlite");
      const cards = [
        { k: "实体", v: s.nodes },
        { k: "三元组", v: s.triples },
        ...(s.node_types || []).slice(0, 5).map((x) => ({ k: x.type, v: x.count })),
      ];
      $("adminStats").innerHTML = cards.map((c) => `
        <div class="stat-card">
          <div class="stat-value">${Number(c.v).toLocaleString()}</div>
          <div class="stat-label">${escapeHtml(c.k)}</div>
        </div>`).join("");
    } catch (e) {
      $("adminStats").innerHTML = stateBoxHtml("error", "统计加载失败：" + e.message, { retry: true, compact: true, icon: "!" });
      const retry = $("adminStats").querySelector(".state-retry");
      if (retry) retry.addEventListener("click", loadStats);
    }
  }

  async function loadSchema() {
    try {
      state.schema = await api("GET", "/kg/schema");
      $("tfPredicate").innerHTML = (state.schema.predicates || [])
        .map((p) => `<option value="${p}">${predLabel(p)}（${p}）</option>`).join("");
    } catch { /* 静默 */ }
  }

  /* ---------- 三元组 ---------- */
  async function loadTriples() {
    const q = new URLSearchParams({
      subject: state.filters.subject,
      predicate: state.filters.predicate,
      object: state.filters.object,
      page: String(state.page.triples),
      size: String(state.size),
    });
    $("tBody").innerHTML = stateRow(6, "loading", "正在加载三元组…");
    try {
      const d = await api("GET", "/kg/triples?" + q.toString());
      state.total.triples = d.total;
      renderTriples(d.items);
      const pages = Math.max(1, Math.ceil(d.total / state.size));
      $("tPageInfo").textContent = `第 ${state.page.triples + 1} / ${pages} 页 · 共 ${d.total}`;
      $("tPrev").disabled = state.page.triples <= 0;
      $("tNext").disabled = state.page.triples + 1 >= pages;
    } catch (e) {
      $("tBody").innerHTML = stateRow(6, "error", "加载失败：" + e.message, true);
      bindTableRetry("tBody", loadTriples);
    }
  }

  function renderTriples(items) {
    if (!items || !items.length) {
      $("tBody").innerHTML = stateRow(6, "empty", "没有匹配的三元组");
      return;
    }
    $("tBody").innerHTML = items.map((t) => `
      <tr>
        <td class="mono">${t.id}</td>
        <td><span class="node-ref" data-node="${escapeHtml(t.subject)}">${escapeHtml(t.subject_name || t.subject)}</span>
            <div class="mono sub">${escapeHtml(t.subject)}</div></td>
        <td><span class="pred">${escapeHtml(predLabel(t.predicate))}</span>${predLabel(t.predicate) === t.predicate ? "" : `<div class="mono sub">${escapeHtml(t.predicate)}</div>`}</td>
        <td><span class="node-ref" data-node="${escapeHtml(t.object)}">${escapeHtml(t.object_name || t.object)}</span>
            <div class="mono sub">${escapeHtml(t.object)}</div></td>
        <td class="muted small">${escapeHtml(cleanSourceText(t.source) || "—")}</td>
        <td class="ops">
          <button class="link-btn" data-edit="${t.id}">编辑</button>
          <button class="link-btn danger" data-del="${t.id}">删除</button>
        </td>
      </tr>`).join("");

    $("tBody").querySelectorAll("[data-edit]").forEach((b) => {
      b.addEventListener("click", () => {
        const row = items.find((x) => String(x.id) === b.dataset.edit);
        openTripleModal(row);
      });
    });
    $("tBody").querySelectorAll("[data-del]").forEach((b) => {
      b.addEventListener("click", () => removeTriple(Number(b.dataset.del)));
    });
    $("tBody").querySelectorAll("[data-node]").forEach((b) => {
      b.addEventListener("click", () => openNodeModal(b.dataset.node));
    });
  }

  function openTripleModal(row) {
    state.editingTriple = row || null;
    $("tripleTitle").textContent = row ? `编辑三元组 #${row.id}` : "新增三元组";
    $("tfSubject").value = row ? row.subject : "";
    $("tfPredicate").value = row ? row.predicate : (state.schema.predicates[0] || "TREATS");
    $("tfObject").value = row ? row.object : "";
    $("tfSource").value = row ? (row.source || "") : "";
    $("tripleError").classList.add("hidden");
    $("tripleModal").classList.remove("hidden");
  }

  async function saveTriple(ev) {
    ev.preventDefault();
    const body = {
      subject: $("tfSubject").value.trim(),
      predicate: $("tfPredicate").value,
      object: $("tfObject").value.trim(),
      source: $("tfSource").value.trim(),
    };
    const err = $("tripleError");
    err.classList.add("hidden");
    try {
      if (state.editingTriple) {
        await api("PUT", "/kg/triples/" + state.editingTriple.id, body);
      } else {
        await api("POST", "/kg/triples", body);
      }
      $("tripleModal").classList.add("hidden");
      await loadTriples();
      await loadStats();
    } catch (e) {
      err.textContent = e.message;
      err.classList.remove("hidden");
    }
  }

  async function removeTriple(id) {
    const ok = await askConfirm({
      title: "删除三元组 #" + id,
      message: "确定删除三元组 #" + id + " 吗？此操作会记入变更日志。",
      okText: "删除",
      cancelText: "取消",
    });
    if (!ok) return;
    try {
      await api("DELETE", "/kg/triples/" + id);
      showToast("已删除三元组 #" + id + "（已记入变更日志）", "success");
      await loadTriples();
      await loadStats();
    } catch (e) {
      showToast("删除失败：" + e.message, "error");
    }
  }

  /* ---------- 实体 ---------- */
  async function loadNodes() {
    const q = new URLSearchParams({
      type: state.nodeFilter.type,
      q: state.nodeFilter.q,
      page: String(state.page.nodes),
      size: String(state.size),
    });
    $("nBody").innerHTML = stateRow(5, "loading", "正在加载实体…");
    try {
      const d = await api("GET", "/kg/nodes?" + q.toString());
      state.total.nodes = d.total;
      $("nBody").innerHTML = (d.items || []).map((n) => `
        <tr>
          <td class="mono">${escapeHtml(n.id)}</td>
          <td><span class="pred">${escapeHtml(n.type)}</span></td>
          <td>${escapeHtml(n.name)}</td>
          <td class="muted small">${escapeHtml((n.updated_at || "").slice(0, 19).replace("T", " "))}</td>
          <td class="ops"><button class="link-btn" data-node="${escapeHtml(n.id)}">编辑</button></td>
        </tr>`).join("") || stateRow(5, "empty", "没有匹配的实体");
      $("nBody").querySelectorAll("[data-node]").forEach((b) => {
        b.addEventListener("click", () => openNodeModal(b.dataset.node));
      });
      const pages = Math.max(1, Math.ceil(d.total / state.size));
      $("nPageInfo").textContent = `第 ${state.page.nodes + 1} / ${pages} 页 · 共 ${d.total}`;
      $("nPrev").disabled = state.page.nodes <= 0;
      $("nNext").disabled = state.page.nodes + 1 >= pages;
    } catch (e) {
      $("nBody").innerHTML = stateRow(5, "error", "加载失败：" + e.message, true);
      bindTableRetry("nBody", loadNodes);
    }
  }

  async function openNodeModal(nodeId) {
    try {
      const d = await api("GET", "/kg/nodes/" + encodeURIComponent(nodeId));
      state.editingNode = d;
      $("nodeTitle").textContent = d.name;
      $("nodeMeta").textContent = `${d.type} · ${d.id}`;
      $("nfName").value = d.name;
      const attrs = d.attrs || {};
      const editable = editableAttrs();
      const keys = Object.keys(attrs).sort();
      $("nodeAttrs").innerHTML = keys.map((k) => {
        const v = attrs[k];
        const text = Array.isArray(v) ? v.join("、") : (v === null ? "" : String(v));
        const readonlyKey = k === "id" || !editable.has(k);
        return `<div class="attr-row${readonlyKey ? " is-readonly" : ""}">
          <label>${escapeHtml(k)}${readonlyKey ? ' <span class="attr-readonly-tag">只读</span>' : ""}</label>
          <input data-attr="${escapeHtml(k)}" value="${escapeHtml(text)}" ${readonlyKey ? 'readonly title="该字段为只读"' : ""}>
        </div>`;
      }).join("") || '<p class="muted">该实体没有可编辑属性</p>';
      $("nodeError").classList.add("hidden");
      $("nodeModal").classList.remove("hidden");
      loadNeighbors(nodeId);
    } catch (e) {
      showToast("加载实体失败：" + e.message, "error");
    }
  }

  async function loadNeighbors(nodeId) {
    const box = $("nodeNeighbors");
    box.textContent = "加载中…";
    try {
      const d = await api("GET", `/kg/nodes/${encodeURIComponent(nodeId)}/neighbors`);
      const rows = [
        ...(d.out || []).map((x) => `→ ${predLabel(x.predicate)} ${x.peer_name || x.peer}`),
        ...(d.in || []).map((x) => `← ${predLabel(x.predicate)} ${x.peer_name || x.peer}`),
      ];
      box.innerHTML = rows.length
        ? rows.slice(0, 40).map((r) => `<div>${escapeHtml(r)}</div>`).join("")
        : "无关联";
    } catch {
      box.textContent = "邻域加载失败";
    }
  }

  async function saveNode() {
    const d = state.editingNode;
    if (!d) return;
    const attrs = {};
    const editable = editableAttrs();
    $("nodeAttrs").querySelectorAll("[data-attr]").forEach((inp) => {
      const key = inp.dataset.attr;
      // 只提交可编辑字段，避免后端报“字段不可编辑：dosage”等错误
      if (!editable.has(key)) return;
      const original = d.attrs ? d.attrs[key] : undefined;
      const raw = inp.value;
      if (Array.isArray(original)) {
        attrs[key] = raw.split(/[、,，]/).map((s) => s.trim()).filter(Boolean);
      } else {
        attrs[key] = raw;
      }
    });
    const payload = { attrs };
    const nameValue = $("nfName").value.trim();
    if (nameValue) payload.name = nameValue; // 植物节点 name 为空时不要提交空名称
    const err = $("nodeError");
    err.classList.add("hidden");
    try {
      await api("PUT", "/kg/nodes/" + encodeURIComponent(d.id), payload);
      $("nodeModal").classList.add("hidden");
      showToast("实体已保存", "success");
      await loadNodes();
    } catch (e) {
      err.textContent = e.message;
      err.classList.remove("hidden");
    }
  }

  /* ---------- 变更日志 ---------- */
  async function loadLog() {
    const q = new URLSearchParams({ page: String(state.page.log), size: String(state.size) });
    $("logBody").innerHTML = stateRow(4, "loading", "正在加载变更日志…");
    try {
      const d = await api("GET", "/kg/changelog?" + q.toString());
      $("logBody").innerHTML = (d.items || []).map((x) => `
        <tr>
          <td class="muted small">${escapeHtml((x.ts || "").slice(0, 19).replace("T", " "))}</td>
          <td><span class="pred">${escapeHtml(x.action)}</span></td>
          <td class="mono">${escapeHtml(x.target)}</td>
          <td class="muted small">${escapeHtml((x.actor || "").slice(0, 12))}</td>
        </tr>`).join("") || stateRow(4, "empty", "暂无变更记录");
      const pages = Math.max(1, Math.ceil(d.total / state.size));
      $("logPageInfo").textContent = `第 ${state.page.log + 1} / ${pages} 页 · 共 ${d.total}`;
      $("logPrev").disabled = state.page.log <= 0;
      $("logNext").disabled = state.page.log + 1 >= pages;
    } catch (e) {
      $("logBody").innerHTML = stateRow(4, "error", "加载失败：" + e.message, true);
      bindTableRetry("logBody", loadLog);
    }
  }

  /* ---------- 内部页签 ---------- */
  document.querySelectorAll(".admin-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".admin-tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".admin-pane").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      const pane = "pane-" + btn.dataset.admin;
      const el = $(pane);
      if (el) el.classList.add("active");
      if (btn.dataset.admin === "nodes") loadNodes();
      if (btn.dataset.admin === "log") loadLog();
    });
  });

  /* ---------- 事件绑定 ---------- */
  $("adminRefresh").addEventListener("click", () => {
    if (!canManage()) return;
    loadStats(); loadTriples(); loadNodes(); loadLog();
  });
  $("tSearch").addEventListener("click", () => {
    state.filters.subject = $("tFilterSubject").value.trim();
    state.filters.predicate = $("tFilterPredicate").value.trim();
    state.filters.object = $("tFilterObject").value.trim();
    state.page.triples = 0;
    loadTriples();
  });
  $("tAdd").addEventListener("click", () => openTripleModal(null));
  $("tPrev").addEventListener("click", () => { if (state.page.triples > 0) { state.page.triples--; loadTriples(); } });
  $("tNext").addEventListener("click", () => { state.page.triples++; loadTriples(); });

  $("nSearch").addEventListener("click", () => {
    state.nodeFilter.type = $("nType").value;
    state.nodeFilter.q = $("nQuery").value.trim();
    state.page.nodes = 0;
    loadNodes();
  });
  $("nPrev").addEventListener("click", () => { if (state.page.nodes > 0) { state.page.nodes--; loadNodes(); } });
  $("nNext").addEventListener("click", () => { state.page.nodes++; loadNodes(); });

  $("logPrev").addEventListener("click", () => { if (state.page.log > 0) { state.page.log--; loadLog(); } });
  $("logNext").addEventListener("click", () => { state.page.log++; loadLog(); });

  $("tripleForm").addEventListener("submit", saveTriple);
  $("tripleClose").addEventListener("click", () => $("tripleModal").classList.add("hidden"));
  $("nodeClose").addEventListener("click", () => $("nodeModal").classList.add("hidden"));
  $("nodeSubmit").addEventListener("click", saveNode);
  document.querySelectorAll("#tripleModal .modal-mask, #nodeModal .modal-mask").forEach((m) => {
    m.addEventListener("click", () => {
      $("tripleModal").classList.add("hidden");
      $("nodeModal").classList.add("hidden");
    });
  });

  /* ---------- 首次进入页签时加载 ---------- */
  const adminTab = document.querySelector('.tab[data-tab="admin"]');
  if (adminTab) {
    adminTab.addEventListener("click", () => {
      if (!canManage()) return;
      if (state.loaded) return;
      state.loaded = true;
      loadSchema().then(() => {
        loadStats();
        loadTriples();
      });
      loadLog();
    });
  }
})();
