/* 知识图谱可视化（纯前端，无第三方库）
 *
 * 数据来源（dev_server 已把 /api/kg/* 转发到 FastAPI 的 /v1/kg/*）：
 *   GET /api/kg/stats                  节点/关系总数、各类型分布
 *   GET /api/kg/nodes?q=&size=         节点搜索
 *   GET /api/kg/nodes/{id}             单个节点（补类型）
 *   GET /api/kg/nodes/{id}/neighbors   一阶邻域（出边 + 入边）
 *
 * 交互：
 *   - 搜索节点 → 以该节点为中心展示关系图
 *   - 邻居太少时自动再多展开一层（最多 3 层，节点上限 80）
 *   - 点击图中任意节点 = 以它为中心重新展开
 *   - 滚轮缩放、拖拽平移
 *   - 不同节点类型用不同颜色
 */
(function () {
  "use strict";

  const API = window.__API_BASE__ || "/api";

  /* 展开策略：邻居数不足 SMALL 就继续往外展开，最多 MAX_DEPTH 层 */
  const SMALL = 8;
  const MAX_DEPTH = 3;
  const MAX_NODES = 80;

  const TYPE_META = {
    herb: { label: "药材", color: "#5b7d63" },
    formula: { label: "方剂", color: "#b3764a" },
    symptom: { label: "症状", color: "#a9524a" },
    efficacy: { label: "功效", color: "#8377a3" },
    plant: { label: "植物", color: "#4b7f7d" },
    part: { label: "部位", color: "#9a8358" },
    season: { label: "季节", color: "#8a9099" },
    agg: { label: "聚合", color: "#b0a794" },
  };

  const PRED_LABEL = {
    TREATS: "治疗",
    HAS_EFFICACY: "功效",
    CONTAINS: "含有",
    FROM_PLANT: "基原",
    HAS_PART: "部位",
    HARVEST_SEASON: "采收季",
    INCOMPATIBLE_WITH: "配伍禁忌",
    SAME_ORIGIN: "同源",
    CONFUSABLE_WITH: "易混",
  };

  /* 谓词 → 边颜色（柔和色，避免抢过节点） */
  const PRED_COLOR = {
    TREATS: "#b06a62",
    HAS_EFFICACY: "#9b8fba",
    CONTAINS: "#8ba6bd",
    FROM_PLANT: "#6aa3a2",
    HAS_PART: "#a99570",
    HARVEST_SEASON: "#9aa6b2",
    INCOMPATIBLE_WITH: "#c9864a",
    SAME_ORIGIN: "#7f9c86",
    CONFUSABLE_WITH: "#c08a5a",
  };

  const LAYOUT_KEY = "sn_kg_full_layout_v1";

  /** id -> {type, name} */
  const nodeMeta = new Map();

  let inited = false;
  let seq = 0;
  let view = { k: 1, x: 0, y: 0 };
  let vbSize = { w: 1200, h: 940 };
  let mode2d = true;          // 默认浅色 2D 关系图
  let ego2d = null;           // ECharts 实例
  let full2d = null;          // ECharts 全库图实例
  let card2d = null;          // 知识卡片页（右）ECharts 实例
  let currentFocusId = null;
  let graphShown = false;  // 画布上是否已展示图谱（空态时隐藏“返回上一级”）  // 当前聚焦节点（切模式时重绘用）
  let focusHistory = [];      // 图谱跳转历史：当前中心节点之前的节点（返回上一级用）

  function $(id) { return document.getElementById(id); }

  function esc(s) {
    return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  /* 同名节点消歧：同一视图里重名的节点显示成「名称（类型）」，避免被误认成自环/重复
     （例如药材「人参」与其基原植物「人参」之间有一条 FROM_PLANT 边） */
  function disambiguateNames(list) {
    const count = Object.create(null);
    list.forEach(function (n) {
      const k = n.dispName || n.name;
      count[k] = (count[k] || 0) + 1;
    });
    list.forEach(function (n) {
      const k = n.dispName || n.name;
      if ((count[k] || 0) > 1) {
        const m = TYPE_META[n.type] || {};
        n.dispName = k + "（" + (m.label || n.type || "节点") + "）";
      }
    });
  }

  function headers() {
    const t = sessionStorage.getItem("sn_token") || "";
    return t ? { Authorization: "Bearer " + t } : {};
  }

  function kgGetRaw(path) {
    return fetch(API + path, { headers: headers() }).then(function (res) {
      if (!res.ok) throw new Error("HTTP " + res.status);
      return res.json();
    });
  }

  /* 缩略图缓存：药材 id → 图片地址（植物复用其任一药材的图片） */
  const thumbCache = new Map();
  const thumbPending = new Map();

  /* 把缩略图裁成圆形（canvas 裁剪 → dataURL），避免方形图片突兀 */
  const circleCache = new Map();

  function toCircleImg(url) {
    if (!url) return Promise.resolve("");
    if (circleCache.has(url)) return Promise.resolve(circleCache.get(url));
    return new Promise(function (resolve) {
      const img = new Image();
      img.crossOrigin = "anonymous";
      img.onload = function () {
        try {
          const size = 96;
          const cv = document.createElement("canvas");
          cv.width = size;
          cv.height = size;
          const ctx = cv.getContext("2d");
          const w = img.naturalWidth || img.width || size;
          const h = img.naturalHeight || img.height || size;
          const s = Math.min(w, h);
          const sx = (w - s) / 2;
          const sy = (h - s) / 2;
          ctx.save();
          ctx.beginPath();
          ctx.arc(size / 2, size / 2, size / 2, 0, Math.PI * 2);
          ctx.closePath();
          ctx.clip();
          ctx.drawImage(img, sx, sy, s, s, 0, 0, size, size);
          ctx.restore();
          const out = cv.toDataURL("image/png");
          circleCache.set(url, out);
          resolve(out);
        } catch (e) { resolve(""); }
      };
      img.onerror = function () { resolve(""); };
      img.src = url;
    });
  }

  function herbThumb(herbId) {
    if (!herbId) return Promise.resolve("");
    if (thumbCache.has(herbId)) return Promise.resolve(thumbCache.get(herbId));
    if (thumbPending.has(herbId)) return thumbPending.get(herbId);
    const p = kgGetRaw("/herb/" + encodeURIComponent(herbId))
      .then(function (d) { return (d && d.image) ? d.image : ""; })
      .catch(function () { return ""; })
      .then(function (url) {
        if (!url) return "";
        return toCircleImg(url).then(function (dataUrl) { return dataUrl || url; });
      })
      .then(function (out) {
        thumbCache.set(herbId, out);
        thumbPending.delete(herbId);
        return out;
      });
    thumbPending.set(herbId, p);
    return p;
  }

  function kgGet(path) {
    return fetch(API + path, { headers: headers() }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (json) {
        if (!res.ok || json.code !== 0) {
          throw new Error(json.message || json.error || "HTTP " + res.status);
        }
        return json.data;
      });
    });
  }

  /* 植物节点的 name 为空，真实名称在 attrs.name_zh / name_latin */
  function metaOf(n) {
    const a = n.attrs || {};
    return {
      type: n.type || "",
      name: n.name || a.name_zh || a.name_latin || n.id || "",
    };
  }

  /* ---------- 初始化 ---------- */
  function init() {
    if (inited) return;
    inited = true;

    const input = $("graphSearchInput");
    const btn = $("graphSearchBtn");
    if (btn) btn.addEventListener("click", doSearch);
    const fullBtn = $("graphFullBtn");
    if (fullBtn) {
      fullBtn.addEventListener("click", function () {
        if (fullMode) exitFull(); else enterFull();
      });
    }
    const backBtn = $("graphBackBtn");
    if (backBtn) backBtn.addEventListener("click", goBack);
    const cardBack = $("cardGraphBackBtn");
    if (cardBack) cardBack.addEventListener("click", cardGoBack);
    updateBackUI();

    const m2d = $("graphMode2d");
    const m3d = $("graphMode3d");
    if (m2d) m2d.addEventListener("click", function () { setMode(true); });
    if (m3d) m3d.addEventListener("click", function () { setMode(false); });
    window.addEventListener("resize", function () {
      try { if (ego2d && !ego2d.isDisposed()) ego2d.resize(); } catch (e) { /* ignore */ }
    });
    if (input) {
      input.addEventListener("keydown", function (e) {
        if (e.key === "Enter") { e.preventDefault(); doSearch(); }
      });
    }

    /* 示例词条只填入搜索框，不自动跳转；按回车或点「搜索」再检索 */
    document.querySelectorAll(".kg-example").forEach(function (el) {
      el.addEventListener("click", function () {
        const box = $("graphSearchInput");
        if (!box) return;
        box.value = (el.textContent || "").trim();
        box.focus();
        /* 只把光标放到末尾，不选中文本（避免蓝色选中高亮） */
        try { box.setSelectionRange(box.value.length, box.value.length); } catch (e) { /* ignore */ }
      });
    });

    const results = $("graphResults");
    if (results) {
      results.addEventListener("click", function (e) {
        const hit = e.target.closest(".kg-hit");
        if (hit) focusNode(hit.dataset.id);
      });
    }

    const canvas = $("graphCanvas");
    if (canvas) {
      canvas.addEventListener("click", function (e) {
        if (dragMoved) return;              // 拖拽平移时不触发跳转
        const g = e.target.closest(".kg-node");
        if (g) focusNode(g.dataset.id);
      });
      canvas.addEventListener("wheel", onWheel, { passive: false });
    }
    window.addEventListener("mousemove", onDragMove);
    window.addEventListener("mouseup", onDragEnd);

    bindCardGraphTools();
    bindExploreTools();
    loadStats();
  }

  /* ---------- 统计与图例 ---------- */
  function loadStats() {
    const box = $("graphStats");
    kgGet("/kg/stats").then(function (st) {
      if (box) box.textContent = "节点 " + st.nodes + " · 关系 " + st.triples;
      renderLegend(st.node_types || []);
    }).catch(function (e) {
      if (box) box.textContent = "图谱统计加载失败：" + e.message;
    });
  }

  function renderLegend(list) {
    const box = $("graphLegend");
    if (!box) return;
    box.innerHTML = list.map(function (x) {
      const m = TYPE_META[x.type] || { label: x.type, color: "#999" };
      return '<span class="kg-legend-item">' +
        '<i style="background:' + m.color + '"></i>' +
        esc(m.label) + '<em>' + x.count + '</em></span>';
    }).join("");
  }

  /* 知识卡片页图谱图例：按当前图中实际出现的节点类型统计 */
  function renderCardLegend(nodesMap) {
    const box = $("cardPageGraphLegend");
    if (!box) return;
    const counts = {};
    (nodesMap ? Array.from(nodesMap.keys()) : []).forEach(function (id) {
      const t = (nodeMeta.get(id) || {}).type;
      if (t) counts[t] = (counts[t] || 0) + 1;
    });
    const order = ["herb", "formula", "symptom", "efficacy", "plant", "part", "season"];
    const list = order.filter(function (t) { return counts[t]; }).map(function (t) { return { type: t, count: counts[t] }; });
    box.innerHTML = list.map(function (x) {
      const m = TYPE_META[x.type] || { label: x.type, color: "#999" };
      const off = cardTypeHidden.has(x.type);
      return '<button type="button" class="kg-legend-item' + (off ? " is-off" : "") + '" data-legend-type="' + esc(x.type) +
        '" aria-pressed="' + (off ? "false" : "true") + '" title="点击显示 / 隐藏该类型"><i style="background:' + m.color + '"></i>' +
        esc(m.label) + "<em>" + x.count + "</em></button>";
    }).join("");
    box.hidden = !list.length;
    box.querySelectorAll("[data-legend-type]").forEach(function (b) {
      b.addEventListener("click", function () { toggleCardType(b.dataset.legendType); });
    });
  }

  /* ---------- 搜索 ---------- */
  function doSearch() {
    const input = $("graphSearchInput");
    const box = $("graphResults");
    if (!input || !box) return;
    const q = (input.value || "").trim();
    if (!q) { box.innerHTML = ""; return; }
    box.innerHTML = '<span class="muted">搜索中…</span>';
    kgGet("/kg/nodes?q=" + encodeURIComponent(q) + "&size=20").then(function (d) {
      const items = d.items || [];
      if (!items.length) {
        box.innerHTML = '<span class="muted">未找到匹配节点</span>';
        return;
      }
      items.forEach(function (x) { nodeMeta.set(x.id, metaOf(x)); });
      const unnamed = items.filter(function (x) { return !x.name; });
      return Promise.all(unnamed.map(function (x) {
        return kgGet("/kg/nodes/" + encodeURIComponent(x.id)).then(function (n) {
          nodeMeta.set(x.id, metaOf(n));
        }).catch(function () {});
      })).then(function () {
        box.innerHTML =
          '<span class="muted">共 ' + (d.total || 0) + ' 条，点击跳转：</span>' +
          items.map(function (x) {
            const meta = nodeMeta.get(x.id) || { name: x.name || x.id, type: x.type };
            const m = TYPE_META[meta.type] || { label: meta.type, color: "#999" };
            return '<button type="button" class="kg-hit" data-id="' + esc(x.id) + '">' +
              esc(meta.name || x.id) + '<em style="color:' + m.color + '">' +
              esc(m.label) + '</em></button>';
          }).join("");
      });
    }).catch(function (e) {
      box.innerHTML = '<span class="muted">搜索失败：' + esc(e.message) + '</span>';
    });
  }

  /* ---------- 节点元信息补全（类型 / 名称） ---------- */
  function ensureMeta(ids, fallbackNames) {
    const miss = [];
    ids.forEach(function (id) { if (!nodeMeta.has(id)) miss.push(id); });
    const chunks = [];
    for (let i = 0; i < miss.length; i += 8) chunks.push(miss.slice(i, i + 8));
    return chunks.reduce(function (p, chunk) {
      return p.then(function () {
        return Promise.all(chunk.map(function (id) {
          return kgGet("/kg/nodes/" + encodeURIComponent(id)).then(function (n) {
            nodeMeta.set(id, metaOf(n));
          }).catch(function () {
            const nm = fallbackNames && fallbackNames.get(id);
            if (!nodeMeta.has(id)) nodeMeta.set(id, { type: "", name: nm || id });
          });
        }));
      });
    }, Promise.resolve());
  }

  /* ---------- 收集邻域（自适应层数） ---------- */
  function addEdges(nb, baseId, depth, nodes, edgeMap) {
    (nb.out || []).forEach(function (e) {
      if (!nodes.has(e.peer)) nodes.set(e.peer, depth);
      edgeMap.set(baseId + "|" + e.predicate + "|" + e.peer,
        { from: baseId, to: e.peer, predicate: e.predicate });
    });
    (nb.in || []).forEach(function (e) {
      if (!nodes.has(e.peer)) nodes.set(e.peer, depth);
      edgeMap.set(e.peer + "|" + e.predicate + "|" + baseId,
        { from: e.peer, to: baseId, predicate: e.predicate });
    });
  }

  /* 收集某节点邻域（自适应展开），返回 {center, nodes, edges} */
  function collectEgo(id, alive) {
    return kgGet("/kg/nodes/" + encodeURIComponent(id) + "/neighbors").then(function (nb) {
      if (alive && !alive()) return null;
      const center = nb.node || { id: id };
      if (center.id) nodeMeta.set(id, metaOf(center));

      const nodes = new Map([[id, 0]]);
      const edgeMap = new Map();
      const names = new Map();
      names.set(id, nodeMeta.get(id) ? nodeMeta.get(id).name : id);
      (nb.out || []).concat(nb.in || []).forEach(function (e) {
        if (!names.has(e.peer)) names.set(e.peer, e.peer_name || e.peer);
      });
      addEdges(nb, id, 1, nodes, edgeMap);

      /* 邻居太少 → 继续往外展开，最多 MAX_DEPTH 层，节点不超过 MAX_NODES */
      let frontier = Array.from(nodes.keys()).filter(function (k) { return k !== id; });
      let depth = 2;
      const expandable = function () {
        return nodes.size < SMALL && nodes.size < MAX_NODES && depth <= MAX_DEPTH
          && frontier.length > 0;
      };
      const step = function () {
        if ((alive && !alive()) || !expandable()) return Promise.resolve();
        const next = [];
        const runOne = function (i) {
          if (i >= frontier.length) return Promise.resolve();
          if (nodes.size >= MAX_NODES) return Promise.resolve();
          const pid = frontier[i];
          return kgGet("/kg/nodes/" + encodeURIComponent(pid) + "/neighbors")
            .then(function (nb2) {
              if (alive && !alive()) return null;
              const newOnes = [];
              (nb2.out || []).concat(nb2.in || []).forEach(function (e) {
                if (!nodes.has(e.peer)) newOnes.push(e.peer);
                if (!names.has(e.peer)) names.set(e.peer, e.peer_name || e.peer);
              });
              addEdges(nb2, pid, depth, nodes, edgeMap);
              newOnes.forEach(function (x) { next.push(x); });
            })
            .catch(function () {})
            .then(function () { return runOne(i + 1); });
        };
        return runOne(0).then(function () {
          frontier = next;
          depth += 1;
          return step();
        });
      };

      return step().then(function () {
        if (alive && !alive()) return null;
        const ids = Array.from(nodes.keys());
        return ensureMeta(ids, names).then(function () {
          if (alive && !alive()) return null;
          return { center: center, nodes: nodes, edges: Array.from(edgeMap.values()) };
        });
      });
    });
  }

  function focusNode(id, fromBack) {
    const my = ++seq;
    const slot = $("graphCanvas");
    const detail = $("graphDetail");
    if (!slot) return;
    if (!fromBack && currentFocusId && currentFocusId !== id) {
      focusHistory.push(currentFocusId);
      if (focusHistory.length > 50) focusHistory.shift();
    }
    currentFocusId = id;
    updateBackUI();
    if (fullMode) exitFull();
    stopEgoGraph();
    stopEgo2d();
    slot.innerHTML = stateBoxHtml("loading", "正在加载节点…", { fill: true });
    const alive = function () { return my === seq; };
    collectEgo(id, alive).then(function (res) {
      if (!res || !alive()) return;
      graphShown = true;
      updateBackUI();
      if (mode2d && window.echarts) {
        drawEgo2D(res.center, res.nodes, res.edges, slot, detail);
      } else if (typeof window.ForceGraph3D === "function") {
        drawEgo3D(res.center, res.nodes, res.edges, slot, detail);
      } else {
        draw(res.center, res.nodes, res.edges);
      }
    }).catch(function (e) {
      if (!alive() || !slot) return;
      slot.innerHTML = stateBoxHtml("error", "加载失败：" + e.message, { fill: true, retry: true, icon: "!" });
      const retry = slot.querySelector(".state-retry");
      if (retry) retry.addEventListener("click", function () { focusNode(id); });
    });
  }

  /* 返回上一个以它为中心的节点（图谱跳转历史） */
  function goBack() {
    if (!focusHistory.length) return;
    const prev = focusHistory.pop();
    focusNode(prev, true);
  }

  function updateBackUI() {
    const b = $("graphBackBtn");
    if (!b) return;
    const n = focusHistory.length;
    b.disabled = n === 0;
    b.textContent = n ? "← 返回上一级（" + n + "）" : "← 返回上一级";
    b.style.display = (fullMode || !graphShown) ? "none" : "";
  }

  /* 2D / 3D 模式切换 */
  function setMode(m) {
    if (mode2d === m) return;
    mode2d = m;
    const b2 = $("graphMode2d");
    const b3 = $("graphMode3d");
    if (b2) b2.classList.toggle("active", m);
    if (b3) b3.classList.toggle("active", !m);
    if (fullMode) exitFull();
    if (currentFocusId) focusNode(currentFocusId);
  }

  function stopEgo2d() {
    if (ego2d) {
      try { ego2d.dispose(); } catch (e) { /* ignore */ }
      ego2d = null;
    }
  }

  /* ---------- 布局：径向初始化 + 力导向松弛 ---------- */
  function layout(nodes, edges) {
    const W = 1800;
    const H = 1300;
    const cx = W / 2;
    const cy = H / 2 - 10;
    const pos = new Map();

    const byDepth = new Map();
    nodes.forEach(function (d, nid) {
      if (d === 0) { pos.set(nid, { x: cx, y: cy }); return; }
      if (!byDepth.has(d)) byDepth.set(d, []);
      byDepth.get(d).push(nid);
    });

    const depths = Array.from(byDepth.keys()).sort(function (a, b) { return a - b; });
    const maxDepth = depths.length ? depths[depths.length - 1] : 1;
    const span = (430 - 140) / Math.max(1, maxDepth);

    depths.forEach(function (d) {
      const ids = byDepth.get(d);
      const bMin = 140 + span * (d - 1);
      ids.forEach(function (nid, i) {
        const angle = (i / Math.max(1, ids.length)) * Math.PI * 2 - Math.PI / 2 + d * 0.4;
        const radius = bMin + (i % 2) * 36;
        pos.set(nid, {
          x: cx + radius * Math.cos(angle),
          y: cy + radius * Math.sin(angle),
        });
      });
    });

    /* 力导向：节点互斥 + 边拉近 + 向心，让分布更自然 */
    const ids = Array.from(nodes.keys());
    const n = ids.length;
    if (n > 1) {
      const P = ids.map(function (id) { return pos.get(id); });
      const ideal = Math.max(190, Math.sqrt((W * H) / n) * 0.62);

      for (let iter = 0; iter < 300; iter++) {
        const cool = 0.6 * (1 - iter / 300) + 0.04;

        for (let i = 0; i < n; i++) {
          for (let j = i + 1; j < n; j++) {
            let dx = P[i].x - P[j].x;
            let dy = P[i].y - P[j].y;
            const dist = Math.hypot(dx, dy) || 0.01;
            const minDist = 150;
            if (dist < minDist) {
              dx /= dist;
              dy /= dist;
              const f = (minDist - dist) * 0.5 * cool;
              P[i].x += dx * f;
              P[i].y += dy * f;
              P[j].x -= dx * f;
              P[j].y -= dy * f;
            }
          }
        }

        edges.forEach(function (e) {
          const a = pos.get(e.from);
          const b = pos.get(e.to);
          if (!a || !b) return;
          let dx = b.x - a.x;
          let dy = b.y - a.y;
          const dist = Math.hypot(dx, dy) || 0.01;
          dx /= dist;
          dy /= dist;
          const f = (dist - ideal) * 0.06 * cool;
          a.x += dx * f;
          a.y += dy * f;
          b.x -= dx * f;
          b.y -= dy * f;
        });

        P.forEach(function (p) {
          p.x += (cx - p.x) * 0.002;
          p.y += (cy - p.y) * 0.002;
          p.x = Math.max(90, Math.min(W - 90, p.x));
          p.y = Math.max(90, Math.min(H - 90, p.y));
        });
      }
    }
    return { W: W, H: H, pos: pos };
  }

  /* ---------- 3D 节点名称标签（Canvas 叠加层） ---------- */
  function attachNodeLabels(Graph, box, nodesOrFn, opts) {
    opts = opts || {};
    const cv = document.createElement("canvas");
    cv.className = "kg-label-canvas";
    box.appendChild(cv);
    const ctx = cv.getContext("2d");
    let lw = 0, lh = 0, alive = true;

    Graph.__stopLabels = function () { alive = false; };

    function frame() {
      if (!alive) return;
      if (!box.isConnected) { alive = false; return; }
      const dpr = window.devicePixelRatio || 1;
      const w = box.clientWidth || 0;
      const h = box.clientHeight || 0;
      if (w && h) {
        if (w !== lw || h !== lh) {
          lw = w; lh = h;
          cv.width = Math.round(w * dpr);
          cv.height = Math.round(h * dpr);
          cv.style.width = w + "px";
          cv.style.height = h + "px";
        }
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, w, h);

        const camera = Graph.camera && Graph.camera();
        const m = camera && camera.matrixWorldInverse && camera.matrixWorldInverse.elements;
        const p = camera && camera.projectionMatrix && camera.projectionMatrix.elements;
        if (m && p) {
          const fov = (camera.fov || 75) * Math.PI / 180;
          const fit = (h / 2) / Math.tan(fov / 2);
          const nodes = (typeof nodesOrFn === "function") ? nodesOrFn() : nodesOrFn;
          const items = [];
          for (let i = 0; i < nodes.length; i++) {
            const n = nodes[i];
            if (n.x === undefined) continue;
            const x = n.x, y = n.y, z = n.z;
            const cx = m[0] * x + m[4] * y + m[8] * z + m[12];
            const cy = m[1] * x + m[5] * y + m[9] * z + m[13];
            const cz = m[2] * x + m[6] * y + m[10] * z + m[14];
            const pw = p[3] * cx + p[7] * cy + p[11] * cz + p[15];
            if (pw <= 0.001) continue;
            const px = p[0] * cx + p[4] * cy + p[8] * cz + p[12];
            const py = p[1] * cx + p[5] * cy + p[9] * cz + p[13];
            const sx = (px / pw * 0.5 + 0.5) * w;
            const sy = (-py / pw * 0.5 + 0.5) * h;
            if (sx < -80 || sy < -40 || sx > w + 80 || sy > h + 40) continue;
            const sr = (n.r || 4) * fit / pw;
            items.push({ n: n, sx: sx, sy: sy, d: pw, sr: sr });
          }
          if (typeof opts.lod === "function") {
            for (let i = items.length - 1; i >= 0; i--) {
              if (!opts.lod(items[i].n, items[i].sr, items[i])) items.splice(i, 1);
            }
          }
          if (typeof opts.priority === "function") {
            items.sort(function (a, b) { return opts.priority(b.n, b) - opts.priority(a.n, a); });
          } else {
            items.sort(function (a, b) {
              return ((a.n.depth || 0) - (b.n.depth || 0)) * 1e6 + (a.d - b.d);
            });
          }

          ctx.textBaseline = "middle";
          ctx.lineWidth = 3;
          ctx.strokeStyle = "rgba(4, 14, 26, 0.9)";
          ctx.fillStyle = "#dcebf8";

          const cell = 88;
          const used = new Set();
          let drawn = 0;

          const maxLabels = opts.maxLabels || 420;
          for (let i = 0; i < items.length && drawn < maxLabels; i++) {
            const it = items[i];
            ctx.font = (it.n.depth === 0
              ? "700 12px system-ui, 'Microsoft YaHei', PingFang SC, sans-serif"
              : "600 10px system-ui, 'Microsoft YaHei', PingFang SC, sans-serif");
            const raw = it.n.dispName || it.n.name || it.n.id || "";
            const txt = raw.length > 12 ? raw.slice(0, 11) + "…" : raw;
            if (!txt) continue;
            const tw = ctx.measureText(txt).width;
            /* 依次尝试 右 / 左 / 上 / 下 四个位置，避开已画标签 */
            const cands = [
              { x: it.sx + it.sr + 6, y: it.sy - 8 },
              { x: it.sx - it.sr - 6 - tw, y: it.sy - 8 },
              { x: it.sx - tw / 2, y: it.sy - it.sr - 16 },
              { x: it.sx - tw / 2, y: it.sy + it.sr + 6 },
            ];
            let placed = false;
            const avoidSpheres = nodes.length <= 300;
            for (let ci = 0; ci < cands.length && !placed; ci++) {
              const x0 = cands[ci].x;
              const y0 = cands[ci].y;
              const c0 = Math.floor(x0 / cell);
              const c1 = Math.floor((x0 + tw) / cell);
              const r0 = Math.floor(y0 / cell);
              const r1 = Math.floor((y0 + 16) / cell);
              let clash = false;
              for (let a = c0; a <= c1 && !clash; a++) {
                for (let b = r0; b <= r1; b++) {
                  if (used.has(a + ":" + b)) { clash = true; break; }
                }
              }
              if (!clash && avoidSpheres) {
                for (let k = 0; k < items.length; k++) {
                  const s = items[k];
                  if (x0 < s.sx + s.sr && x0 + tw > s.sx - s.sr &&
                      y0 < s.sy + s.sr && y0 + 16 > s.sy - s.sr) {
                    clash = true;
                    break;
                  }
                }
              }
              if (clash) continue;
              for (let a = c0; a <= c1; a++) {
                for (let b = r0; b <= r1; b++) used.add(a + ":" + b);
              }
              const ty = y0 + 8;
              ctx.strokeText(txt, x0, ty);
              ctx.fillText(txt, x0, ty);
              placed = true;
              drawn += 1;
            }
          }
        }
      }
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  /* 力导向同步收敛后立刻固化为静态布局（layout:'none' + 固定 x/y）：
     这样生成后任何时刻悬停/重绘都不会再触发重新布局，画面不会跳 */
  function freezeLayout2D(chart, option) {
    try {
      if (!chart || chart.isDisposed() || !option) return;
      const data = chart.getModel().getSeriesByIndex(0).getData();
      const n = data.count();
      const items = option.series[0].data;
      for (let i = 0; i < n && i < items.length; i++) {
        const lay = data.getItemLayout(i);
        const el = data.getItemGraphicEl(i);
        let x, y;
        if (lay && lay.length >= 2 && isFinite(lay[0]) && isFinite(lay[1])) {
          x = lay[0]; y = lay[1];
        } else if (el && el.x !== undefined) {
          x = el.x; y = el.y;
        }
        if (x !== undefined && items[i]) { items[i].x = x; items[i].y = y; }
      }
      option.series[0].layout = "none";
      chart.setOption({ series: option.series });
    } catch (e) { /* ignore */ }
  }

  /* 2D 悬停：只有节点触发；悬停时高亮邻域 + 只在相邻边上显示谓词，边本身不响应 */
  /* 悬停自然语言：用邻接节点与谓词生成一句话（不添加任何数据） */
  function describeHoverNodes(nodes, links, id) {
    const node = nodes.find(function (n) { return n.id === id; });
    if (!node) return "";
    const typeLabel = (TYPE_META[node._type] || {}).label || "节点";
    const byRel = {};
    for (let i = 0; i < links.length; i++) {
      const l = links[i];
      let other = null;
      if (l.source === id) other = l.target;
      else if (l.target === id) other = l.source;
      if (other === null) continue;
      const on = nodes.find(function (n) { return n.id === other; });
      if (!on) continue;
      const rel = PRED_LABEL[l.predicate] || l.predicate;
      if (!byRel[rel]) byRel[rel] = [];
      if (byRel[rel].indexOf(on) < 0) byRel[rel].push(on);
    }
    const parts = [];
    Object.keys(byRel).forEach(function (rel) {
      parts.push(rel + "：" + byRel[rel].slice(0, 3).map(function (n) { return n.dispName || n.name; }).join("、"));
    });
    return "「" + (node.dispName || node.name) + "」（" + typeLabel + "）" + (parts.length ? " · " + parts.join(" · ") : " · 暂无关联");
  }

  function attachHover2D(chart, getOption, box, detailEl) {
    let hoverId = null;
    let wheelAt = 0;
    let clearTimer = null;

    if (box) {
      box.addEventListener("wheel", function () { wheelAt = Date.now(); }, { passive: true });
    }

    const apply = function (id) {
      const option = getOption();
      if (!option || !option.series || !option.series[0]) return;
      const s = option.series[0];
      const nodes = s.data || [];
      const links = s.links || [];
      hoverId = id;
      if (detailEl) {
        if (id) {
          if (!detailEl.__kgBase) detailEl.__kgBase = detailEl.textContent;
          const sentence = describeHoverNodes(nodes, links, id);
          if (sentence) detailEl.textContent = sentence;
        } else if (detailEl.__kgBase) {
          detailEl.textContent = detailEl.__kgBase;
          detailEl.__kgBase = "";
        }
      }

      let lit = null;
      if (id) {
        lit = Object.create(null);
        lit[id] = 1;
        for (let i = 0; i < links.length; i++) {
          const l = links[i];
          if (l.source === id) lit[l.target] = 1;
          else if (l.target === id) lit[l.source] = 1;
        }
      }

      for (let i = 0; i < nodes.length; i++) {
        const n = nodes[i];
        if (!n.itemStyle) n.itemStyle = {};
        if (!n.label) n.label = {};
        if (n.__baseOp === undefined) {
          n.__baseOp = (n.itemStyle.opacity === undefined ? 1 : n.itemStyle.opacity);
        }
        if (n.__baseLabelColor === undefined) n.__baseLabelColor = n.label.color || "#3a3a3a";
        if (!id) {
          n.itemStyle.opacity = n.__baseOp;
          n.label.color = n.__baseLabelColor;
        } else if (lit[n.id]) {
          n.itemStyle.opacity = 1;
          n.label.color = "#1a1a1a";
        } else {
          n.itemStyle.opacity = 0.28;
          n.label.color = "rgba(60,60,60,0.28)";
        }
      }

      for (let i = 0; i < links.length; i++) {
        const l = links[i];
        if (!l.lineStyle) l.lineStyle = {};
        if (!l.__baseLine) {
          l.__baseLine = {
            opacity: (l.lineStyle.opacity === undefined ? 0.4 : l.lineStyle.opacity),
            width: (l.lineStyle.width === undefined ? 1 : l.lineStyle.width),
            color: l.lineStyle.color,
          };
        }
        const adj = id && (l.source === id || l.target === id);
        if (!id) {
          l.lineStyle.opacity = l.__baseLine.opacity;
          l.lineStyle.width = l.__baseLine.width;
          l.lineStyle.color = l.__baseLine.color;
          l.label = { show: false };
        } else if (adj) {
          l.lineStyle.opacity = 0.95;
          l.lineStyle.width = Math.max(1.5, l.__baseLine.width) + 0.6;
          l.lineStyle.color = l.predColor || l.__baseLine.color || "#9db7d3";
          l.label = { show: false };
        } else {
          l.lineStyle.opacity = 0.05;
          l.lineStyle.width = l.__baseLine.width;
          l.lineStyle.color = l.__baseLine.color;
          l.label = { show: false };
        }
      }

      chart.setOption({ series: [{ data: nodes, links: links }] });
    };

    chart.on("mouseover", function (p) {
      if (!p || p.dataType !== "node") return;
      if (Date.now() - wheelAt < 280) return;       // 滚轮缩放中不触发高亮
      if (clearTimer) { clearTimeout(clearTimer); clearTimer = null; }
      if (p.data && p.data.id !== undefined) apply(p.data.id);
    });
    chart.on("mouseout", function (p) {
      if (!p || p.dataType !== "node") return;
      if (clearTimer) clearTimeout(clearTimer);
      clearTimer = setTimeout(function () { clearTimer = null; apply(null); }, 60);
    });
    chart.on("globalout", function () {
      if (clearTimer) { clearTimeout(clearTimer); clearTimer = null; }
      if (hoverId !== null) apply(null);
    });

    /* 选项重建（筛选改变）后，清空悬停状态 */
    return function resetHover() {
      hoverId = null;
      if (detailEl && detailEl.__kgBase) { detailEl.textContent = detailEl.__kgBase; detailEl.__kgBase = ""; }
    };
  }

  /* ---------- 2D 浅色关系图（ECharts，默认） ---------- */
  function drawEgo2D(center, nodes, edges, targetSlot, targetDetail, key, opts) {
    const slot = targetSlot || $("graphCanvas");
    if (!slot) return;
    if (key === "card") {
      stopCardGraph();          // 卡片页内用独立实例，不影响知识图谱 tab 的 ego2d
    } else {
      stopEgoGraph();
      stopEgo2d();
    }

    const cid = center.id;
    const list = [];
    const labelOf = opts && opts.labelOf;
    nodes.forEach(function (depth, nid) {
      const meta = nodeMeta.get(nid) || { type: "", name: nid };
      list.push({ id: nid, name: (labelOf && labelOf.get(nid)) || meta.name || nid, type: meta.type || "", depth: depth });
    });
    disambiguateNames(list);

    /* 药材取实拍图；植物用其药材的图；其余用色块（与图例同色） */
    const imgMap = new Map();
    const typeOf = new Map(list.map(function (n) { return [n.id, n.type]; }));
    const herbOfPlant = function (pid) {
      for (let i = 0; i < edges.length; i++) {
        const e = edges[i];
        if (e.predicate !== "FROM_PLANT") continue;
        const other = e.from === pid ? e.to : (e.to === pid ? e.from : null);
        if (other && typeOf.get(other) === "herb") return other;
      }
      return "";
    };
    const waits = [];
    list.forEach(function (n) {
      let hid = "";
      if (n.type === "herb") hid = n.id;
      else if (n.type === "plant") hid = herbOfPlant(n.id);
      if (!hid) return;
      waits.push(herbThumb(hid).then(function (url) {
        if (url) imgMap.set(n.id, url);
      }));
    });

    Promise.all(waits).then(render);

    function render() {
      if (!window.echarts) return;
      slot.innerHTML = "";
      const box = document.createElement("div");
      box.className = "kg-2d";
      slot.appendChild(box);
      const chart = window.echarts.init(box, null, { renderer: "canvas" });
      if (key === "card") card2d = chart; else ego2d = chart;

      const cats = ["herb", "formula", "symptom", "efficacy", "plant", "part", "season", "agg"];
      const data = list.map(function (n) {
        const color = FULL_COLOR[n.type] || "#8fa3b8";
        const img = imgMap.get(n.id);
        const base = n.depth === 0 ? 34 : (n.depth === 1 ? 22 : 14);
        const item = {
          id: n.id,
          name: n.dispName || n.name,
          symbol: img ? ("image://" + img) : "circle",
          symbolSize: img ? base + 8 : (n.depth === 0 ? 26 : (n.depth === 1 ? 18 : 13)),
          itemStyle: img ? { borderColor: "#fff", borderWidth: 2 } : {
            color: color, borderColor: "#fff", borderWidth: 2,
            shadowBlur: 6, shadowColor: "rgba(0,0,0,0.15)",
          },
          label: {
            show: true, position: "bottom",
            fontSize: n.depth === 0 ? 12 : 10,
            fontWeight: n.depth === 0 ? "bold" : "normal",
            color: "#3a3a3a",
            width: n.depth === 0 ? 150 : ((opts && opts.hubInfo && opts.hubInfo.has(n.id)) ? 150 : 92),
            overflow: "truncate",
            ellipsis: "…",
          },
          emphasis: {
            itemStyle: { borderColor: color, borderWidth: 3 },
            label: { show: true, fontWeight: "bold", color: "#1a1a1a" },
          },
          category: cats.indexOf(n.type),
          _type: n.type,
        };
        const hub = opts && opts.hubInfo ? opts.hubInfo.get(n.id) : null;
        const agg = opts && opts.aggInfo ? opts.aggInfo.get(n.id) : null;
        if (hub) {
          item._hub = 1;
          item._tip = "共 " + hub.count + " 项关联 · 点击查看完整列表";
        }
        if (agg) {
          item._agg = 1;
          item._tip = "已聚合 · 点击查看完整列表";
        }
        return item;
      });

      /* 中心节点放在原点，其余按深度分层环形排布（对称），保证中心节点视觉上在画布正中 */
      (function () {
        const layers = {};
        list.forEach(function (n, i) {
          if (n.depth > 0) {
            if (!layers[n.depth]) layers[n.depth] = [];
            layers[n.depth].push(i);
          }
        });
        const keys = Object.keys(layers).sort(function (a, b) { return a - b; });
        const maxR = Math.max(120, Math.min(box.clientWidth || 800, box.clientHeight || 600) * 0.36);
        keys.forEach(function (k, ki) {
          const idxs = layers[k];
          const r = keys.length ? maxR * (ki + 1) / keys.length : maxR;
          idxs.forEach(function (idx, j) {
            const ang = (Math.PI * 2 * j) / idxs.length - Math.PI / 2;
            data[idx].x = Math.cos(ang) * r;
            data[idx].y = Math.sin(ang) * r;
          });
        });
        if (data[0]) { data[0].x = 0; data[0].y = 0; }
      })();

      const links = edges.map(function (e) {
        return {
          source: e.from,
          target: e.to,
          value: PRED_LABEL[e.predicate] || e.predicate,
          predColor: PRED_COLOR[e.predicate] || "#9db7d3",
        };
      });
      const showEdgeLabel = links.length <= 40;

      const option = {
        backgroundColor: "#f2f5f2",
        tooltip: {
          confine: true,
          backgroundColor: "rgba(255,255,255,0.96)",
          borderColor: "#e2d8cc",
          textStyle: { color: "#444", fontSize: 13 },
          formatter: function (p) {
            if (p.dataType === "node") {
              if (p.data._tip) return "<b>" + esc(p.data.name) + "</b><br>" + esc(p.data._tip);
              const m = TYPE_META[p.data._type] || { label: p.data._type };
              return "<b>" + esc(p.data.name) + "</b> · " + esc(m.label);
            }
            if (p.dataType === "edge") return esc(p.data.value || "");
            return "";
          },
        },
        series: [{
          type: "graph",
          layout: "none",
          roam: true,
          draggable: true,
          categories: cats.map(function (t) { return { name: (TYPE_META[t] || { label: t }).label }; }),
          data: data,
          links: links,
          zoom: 1.15,
          force: { repulsion: 420, edgeLength: [110, 180], gravity: 0.05, layoutAnimation: false },
          lineStyle: { color: "#9db7d3", width: 1.2, curveness: 0.14, opacity: 0.8 },
          emphasis: { focus: "none", scale: false },
          labelLayout: { hideOverlap: true },
          edgeSymbol: ["none", "arrow"],
          edgeSymbolSize: [4, 7],
          edgeLabel: { show: false },
        }],
      };
      chart.setOption(option);
      freezeLayout2D(chart, option);
      attachHover2D(chart, function () { return option; }, box, key === "card" ? null : $("graphDetail"));

      chart.on("click", function (p) {
        if (p.dataType !== "node") return;
        if (key === "card" && opts && typeof opts.onNodeClick === "function" && opts.onNodeClick(p.data)) return;
        showFloatCard(p.data.id, p.data.name, p.data._type, slot, key);
      });
      chart.on("dblclick", function (p) {
        if (p.dataType !== "node") return;
        if (key === "card") return;
        focusNode(p.data.id);
      });

      const detail = (targetDetail === undefined) ? $("graphDetail") : targetDetail;
      if (detail) {
        const meta = nodeMeta.get(cid) || {};
        const m = TYPE_META[meta.type] || { label: "节点" };
        detail.textContent = "当前节点：" + (meta.name || cid) + "（" + m.label + "）· 共 " +
          nodes.size + " 个节点 / " + edges.length +
          " 条关系 · 点击节点查看详情 · 双击以它为中心 · 滚轮缩放 · 拖拽平移";
      }
    }
  }

  /* 2D 图：点击节点弹出浮动信息卡 */
  function showFloatCard(id, name, type, slot, ctx) {
    if (!slot) return;
    const old = slot.querySelector(".kg-float-card");
    if (old) old.remove();

    const card = document.createElement("div");
    card.className = "kg-float-card";
    const label = (TYPE_META[type] || {}).label || type || "节点";
    card.innerHTML =
      '<button type="button" class="kg-float-close" title="关闭">×</button>' +
      '<div class="kg-float-body">' +
      '<div class="kg-float-head"><span class="kg-float-name">' + esc(name) + "</span>" +
      '<span class="kg-float-type">' + esc(label) + "</span></div>" +
      '<div class="kg-float-sub">加载中…</div></div>';
    slot.appendChild(card);

    /* 「图谱跳转」：任何类型的节点都可以以它为中心重新出图 */
    const jump = document.createElement("button");
    jump.type = "button";
    jump.className = "kg-float-more kg-float-jump";
    jump.dataset.open = "jump";
    jump.textContent = "图谱跳转 · 以它为中心";
    card.appendChild(jump);

    const body = card.querySelector(".kg-float-body");
    const row = function (k, v) {
      return '<div class="kg-float-row"><b>' + esc(k) + "</b><span>" + esc(v) + "</span></div>";
    };

    card.addEventListener("click", function (ev) {
      if (!ev.target.closest) return;
      if (ev.target.closest(".kg-float-close")) { card.remove(); return; }
      const more = ev.target.closest(".kg-float-more");
      if (!more) return;
      const kind = more.dataset.open;
      card.remove();
      if (kind === "jump") {
        if (ctx === "card") {
          if (cardCurrentId && cardCurrentId !== id) {
            cardHistory.push({ center: cardCurrentId, card: cardNodeId });
            if (cardHistory.length > 50) cardHistory.shift();
          }
          renderCardGraph(slot, id);
        } else focusNode(id);
        return;
      }
      if (kind === "herb" && typeof window.openHerb === "function") window.openHerb(id);
      else if (kind === "formula" && typeof window.openFormula === "function") window.openFormula(id);
    });

    if (type === "herb") {
      kgGetRaw("/herb/" + encodeURIComponent(id)).then(function (d) {
        const rows = [];
        if (d.nature) rows.push(row("性味", d.nature));
        if (d.meridian && d.meridian.length) rows.push(row("归经", d.meridian.join("、")));
        if (d.effects && d.effects.length) rows.push(row("功效", d.effects.slice(0, 6).join("、")));
        if (d.indications && d.indications.length) rows.push(row("主治", d.indications.slice(0, 6).join("、")));
        body.innerHTML =
          (d.image ? '<div class="kg-float-pic"><img src="' + esc(d.image) + '" alt=""></div>' : "") +
          '<div class="kg-float-head"><span class="kg-float-name">' + esc(d.name) + "</span>" +
          '<span class="kg-float-type">' + esc(label) + "</span></div>" +
          '<div class="kg-float-sub">' + esc(d.latin_name || "") +
          (d.plant ? " · 基原：" + esc(d.plant) : "") + "</div>" +
          '<div class="kg-float-rows">' + rows.join("") + "</div>" +
          '<button type="button" class="kg-float-more" data-open="herb">查看完整知识卡片</button>';
      }).catch(function () { /* 保留占位 */ });
    } else if (type === "formula") {
      kgGetRaw("/formula/" + encodeURIComponent(id)).then(function (f) {
        const comp = (f.herb_list || []).map(function (x) { return x.name; }).join("、");
        const rows = [];
        if (comp) rows.push(row("组成", comp));
        if (f.indications) rows.push(row("主治", f.indications));
        body.innerHTML =
          '<div class="kg-float-head"><span class="kg-float-name">' + esc(f.name) + "</span>" +
          '<span class="kg-float-type">' + esc(label) + "</span></div>" +
          '<div class="kg-float-sub">' + esc(cleanSourceText(f.source || "")) + "</div>" +
          '<div class="kg-float-rows">' + rows.join("") + "</div>" +
          '<button type="button" class="kg-float-more" data-open="formula">查看完整知识卡片</button>';
      }).catch(function () { /* 保留占位 */ });
    } else {
      const sub = body.querySelector(".kg-float-sub");
      if (sub) sub.textContent = "该类型节点暂无卡片详情";
    }
  }

  /* ---------- 3D 节点详情图（与全景图同款渲染） ---------- */
  function drawEgo3D(center, nodes, edges, targetSlot, targetDetail, key) {
    const slot = targetSlot || $("graphCanvas");
    if (!slot) return;
    if (key === "card") stopCardGraph(); else stopEgoGraph();

    const cid = center.id;

    const gNodes = [];
    nodes.forEach(function (depth, nid) {
      const meta = nodeMeta.get(nid) || { type: "", name: nid };
      const val = depth === 0 ? 5 : (depth === 1 ? 3 : 1.8);
      gNodes.push({
        id: nid,
        name: meta.name || nid,
        type: meta.type || "",
        depth: depth,
        val: val,
        r: Math.cbrt(val) * 4,
      });
    });
    disambiguateNames(gNodes);

    const links = edges.map(function (e) {
      return { source: e.from, target: e.to, predicate: e.predicate };
    });

    const idOf = function (v) {
      return (v && v.id !== undefined) ? v.id : v;
    };
    const deepOf = function (l) {
      return (nodes.get(idOf(l.source)) > 1) || (nodes.get(idOf(l.target)) > 1);
    };

    slot.innerHTML = "";
    const box = document.createElement("div");
    box.className = "kg-3d";
    slot.appendChild(box);

    const Graph = window.ForceGraph3D()(box);
    Graph
      .backgroundColor("#07131f")
      .width(box.clientWidth || 1100)
      .height(box.clientHeight || 620)
      .graphData({ nodes: gNodes, links: links })
      .nodeId("id")
      .nodeLabel(function (n) {
        const m = TYPE_META[n.type] || { label: n.type || "节点" };
        return "<b>" + esc(n.dispName || n.name) + "</b> · " + esc(m.label);
      })
      .nodeVal(function (n) {
        return n.val;
      })
      .nodeColor(function (n) {
        return FULL_COLOR[n.type] || "#8fa3b8";
      })
      .nodeOpacity(0.95)
      .nodeResolution(14)
      .linkColor(function (l) {
        return deepOf(l) ? "rgba(150,190,230,0.22)" : "rgba(120,170,220,0.42)";
      })
      .linkOpacity(0.5)
      .linkWidth(function (l) { return deepOf(l) ? 0.3 : 0.7; })
      .d3VelocityDecay(0.35)
      .warmupTicks(10)
      .cooldownTicks(120)
      .onNodeClick(function (n) {
        /* 与 2D 一致：单击节点弹出悬浮卡，可选「图谱跳转」或「查看完整知识卡片」 */
        showFloatCard(n.id, n.name, n.type, slot, key);
      })
      .onEngineStop(function () { fitEgoCamera(); });

    const fitEgoCamera = function () {
      try {
        let sx = 0, sy = 0, sz = 0, cnt = 0;
        gNodes.forEach(function (n) {
          if (n.x !== undefined) { sx += n.x; sy += n.y; sz += n.z; cnt += 1; }
        });
        if (!cnt) return;
        const cx = sx / cnt, cy = sy / cnt, cz = sz / cnt;
        let rs = 0;
        gNodes.forEach(function (n) {
          if (n.x !== undefined) rs += Math.hypot(n.x - cx, n.y - cy, n.z - cz);
        });
        const r = rs / cnt;
        Graph.cameraPosition(
          { x: cx, y: cy, z: cz + Math.max(150, r * 2.4) },
          { x: cx, y: cy, z: cz },
          0
        );
      } catch (e) { /* ignore */ }
    };
    setTimeout(fitEgoCamera, 1500);

    try {
      Graph.d3Force("charge").strength(-110);
      Graph.d3Force("link").distance(30);
    } catch (e) { /* ignore */ }

    if (key === "card") cardGraph = Graph;
    else egoGraph = Graph;
    attachNodeLabels(Graph, box, gNodes);

    const detail = (targetDetail === undefined) ? $("graphDetail") : targetDetail;
    if (detail) {
      const meta = nodeMeta.get(cid) || {};
      const m = TYPE_META[meta.type] || { label: "节点" };
      detail.textContent = "当前节点：" + (meta.name || cid) + "（" + m.label + "）· 共 " +
        nodes.size + " 个节点 / " + edges.length +
        " 条关系 · 点击节点可跳转 · 左键拖动旋转 · 滚轮缩放 · 可拖动节点";
    }
  }

  /* ---------- 绘制 ---------- */
  function radiusOf(depth) {
    return [28, 22, 18, 15][Math.min(depth, 3)];
  }

  function draw(center, nodes, edges) {
    const slot = $("graphCanvas");
    if (!slot) return;

    const cid = center.id;
    const lay = layout(nodes, edges);
    const pos = lay.pos;
    const round = function (v) { return Math.round(v * 10) / 10; };

    /* 自动缩放：按节点实际包围盒取 viewBox，小图也铺满画布 */
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    pos.forEach(function (p) {
      if (p.x < minX) minX = p.x;
      if (p.x > maxX) maxX = p.x;
      if (p.y < minY) minY = p.y;
      if (p.y > maxY) maxY = p.y;
    });
    const pad = 120;
    const boxCx = (minX + maxX) / 2;
    const boxCy = (minY + maxY) / 2;
    const vbW = Math.max(maxX - minX + pad * 2, 760);
    const vbH = Math.max(maxY - minY + pad * 2, 560);
    const vbX = boxCx - vbW / 2;
    const vbY = boxCy - vbH / 2;
    vbSize = { x: vbX, y: vbY, w: vbW, h: vbH };

    view = { k: 1, x: 0, y: 0 };

    const parts = [];
    parts.push('<svg class="kg-svg" viewBox="' + round(vbX) + ' ' + round(vbY) + ' ' +
      round(vbW) + ' ' + round(vbH) + '" preserveAspectRatio="xMidYMid meet">');
    parts.push('<defs>' +
      '<marker id="kgArrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" ' +
      'markerHeight="7" orient="auto-start-reverse">' +
      '<path d="M 0 0 L 10 5 L 0 10 z" fill="#93c0a0"/></marker>' +
      '<marker id="kgArrowDeep" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" ' +
      'markerHeight="6" orient="auto-start-reverse">' +
      '<path d="M 0 0 L 10 5 L 0 10 z" fill="#d6e6da"/></marker>' +
      '</defs>');
    parts.push('<g id="kgView">');

    const showEdgeLabel = edges.length <= 50;
    edges.forEach(function (e) {
      const a = pos.get(e.from);
      const b = pos.get(e.to);
      if (!a || !b) return;
      const dFrom = nodes.get(e.from);
      const dTo = nodes.get(e.to);
      const deep = (dFrom > 1) || (dTo > 1);

      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const len = Math.hypot(dx, dy) || 1;
      const ra = radiusOf(dFrom) + 2;
      const rb = radiusOf(dTo) + 3;
      const ax = a.x + dx / len * ra;
      const ay = a.y + dy / len * ra;
      const bx = b.x - dx / len * rb;
      const by = b.y - dy / len * rb;

      /* 弧线：控制点沿垂直方向偏移 */
      const bend = Math.min(38, len * 0.16);
      const qx = (a.x + b.x) / 2 - dy / len * bend;
      const qy = (a.y + b.y) / 2 + dx / len * bend;

      parts.push('<path class="kg-edge' + (deep ? " deep" : "") + '" d="M ' +
        round(ax) + ' ' + round(ay) + ' Q ' + round(qx) + ' ' + round(qy) +
        ' ' + round(bx) + ' ' + round(by) + '" fill="none" marker-end="url(#' +
        (deep ? "kgArrowDeep" : "kgArrow") + ')"/>');

      if (showEdgeLabel) {
        const lx = 0.25 * ax + 0.5 * qx + 0.25 * bx;
        const ly = 0.25 * ay + 0.5 * qy + 0.25 * by;
        let ang = Math.atan2(by - ay, bx - ax) * 180 / Math.PI;
        if (ang > 90 || ang < -90) ang += 180;
        parts.push('<text class="kg-edge-label' + (deep ? " deep" : "") +
          '" transform="rotate(' + round(ang) + ' ' + round(lx) + ' ' + round(ly) +
          ')" x="' + round(lx) + '" y="' + round(ly - 5) + '">' +
          esc(PRED_LABEL[e.predicate] || e.predicate) + '</text>');
      }
    });

    const ids = Array.from(nodes.keys()).sort(function (a, b) {
      const da = nodes.get(a), db = nodes.get(b);
      if (da !== db) return db - da;          // 深层先画
      return String(a).localeCompare(String(b));
    });

    ids.forEach(function (nid) {
      const p = pos.get(nid);
      if (!p) return;
      const d = nodes.get(nid);
      const meta = nodeMeta.get(nid) || { type: "", name: nid };
      const m = TYPE_META[meta.type] || { label: meta.type || "未知", color: "#999" };
      const name = meta.name || nid;
      const short = name.length > 10 ? name.slice(0, 9) + "…" : name;
      const r = radiusOf(d);
      const onRight = p.x > boxCx + 30;
      const tx = onRight ? p.x - r - 8 : p.x + r + 8;
      const anchor = onRight ? "end" : "start";
      parts.push(
        '<g class="kg-node d' + d + (nid === cid ? " center" : "") +
        '" data-id="' + esc(nid) + '">' +
        '<circle cx="' + round(p.x) + '" cy="' + round(p.y) + '" r="' + r +
        '" fill="' + m.color + '"/>' +
        '<text class="kg-node-label" style="text-anchor:' + anchor + '" x="' +
        round(tx) + '" y="' + round(p.y + 6) + '">' + esc(short) + '</text>' +
        '<title>' + esc(name) + " · " + esc(m.label) + '</title>' +
        '</g>'
      );
    });

    parts.push("</g></svg>");
    slot.innerHTML = parts.join("");

    const detail = $("graphDetail");
    if (detail) {
      const meta = nodeMeta.get(cid) || {};
      const m = TYPE_META[meta.type] || { label: "节点" };
      detail.textContent = "当前节点：" + (meta.name || cid) + "（" + m.label +
        "）· 共 " + nodes.size + " 个节点 / " + edges.length +
        " 条关系 · 点击节点可跳转 · 滚轮缩放 · 拖拽平移";
    }
  }

  /* ---------- 缩放 / 平移 ---------- */
  let drag = null;
  let dragMoved = false;

  function applyView() {
    const g = document.getElementById("kgView");
    if (g) {
      g.setAttribute("transform",
        "translate(" + view.x + "," + view.y + ") scale(" + view.k + ")");
    }
  }

  function onWheel(e) {
    const svg = e.currentTarget.querySelector(".kg-svg");
    if (!svg) return;
    e.preventDefault();
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return;
    const mx = vbSize.x + (e.clientX - rect.left) / rect.width * vbSize.w;
    const my = vbSize.y + (e.clientY - rect.top) / rect.height * vbSize.h;
    const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
    const k2 = Math.min(4, Math.max(0.5, view.k * factor));
    view.x = mx - (mx - view.x) * (k2 / view.k);
    view.y = my - (my - view.y) * (k2 / view.k);
    view.k = k2;
    applyView();
  }

  function onDragMove(e) {
    if (!drag) return;
    const dx = e.clientX - drag.sx;
    const dy = e.clientY - drag.sy;
    if (!drag.moved && Math.abs(dx) < 4 && Math.abs(dy) < 4) return;
    drag.moved = true;
    dragMoved = true;
    const svg = document.querySelector("#graphCanvas .kg-svg");
    if (!svg) return;
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return;
    const sx = vbSize.w / rect.width;
    const sy = vbSize.h / rect.height;
    view.x = drag.x + dx * sx;
    view.y = drag.y + dy * sy;
    applyView();
  }

  function onDragEnd() {
    if (drag && drag.moved) {
      setTimeout(function () { dragMoved = false; }, 0);
    }
    drag = null;
  }

  function beginDrag(e) {
    if (fullMode) return;
    if (e.button !== 0) return;
    drag = { sx: e.clientX, sy: e.clientY, x: view.x, y: view.y, moved: false };
    dragMoved = false;
  }

  document.addEventListener("mousedown", function (e) {
    if (e.target.closest && e.target.closest("#graphCanvas")) beginDrag(e);
  }, true);

  /* ---------- 全库图：深色 Canvas 网络视图 ---------- */
  const FULL_COLOR = {
    herb: "#7f9c86",
    formula: "#c08a5a",
    symptom: "#b7655c",
    efficacy: "#9b8fba",
    plant: "#6aa3a2",
    part: "#a99570",
    season: "#9aa6b2",
    agg: "#b0a794",
  };

  let fullMode = false;
  let full = null;
  let egoGraph = null;
  let cardGraph = null;
  let cardSeq = 0;
  let cardHistory = [];
  let cardCurrentId = null;
let cardNodeId = null;     // 当前左侧知识卡片对应节点（图谱跳转时中心可能不同）
  let cardMode = "lite";        // 卡片页图谱：lite 精简（默认）/ full 完整
  let cardHubCache = new Map(); // 属性枢纽（季节/部位/植物）→ 全部关联缓存
  let cardView = null;          // 当前卡片图谱完整视图（供图例筛选 / 重置重绘）
  let cardTypeHidden = new Set(); // 图例中已隐藏的节点类型

  function stopEgoGraph() {
    if (egoGraph) {
      try { egoGraph.pauseAnimation(); } catch (e) { /* ignore */ }
      if (egoGraph.__stopLabels) { try { egoGraph.__stopLabels(); } catch (e) { /* ignore */ } }
      egoGraph = null;
    }
  }

  function stopCardGraph() {
    if (cardGraph) {
      try { cardGraph.pauseAnimation(); } catch (e) { /* ignore */ }
      if (cardGraph.__stopLabels) { try { cardGraph.__stopLabels(); } catch (e) { /* ignore */ } }
      cardGraph = null;
    }
    if (card2d) {
      try { card2d.dispose(); } catch (e) { /* ignore */ }
      card2d = null;
    }
  }

  /* 知识卡片页图谱：返回上一级（与知识图谱 tab 的返回逻辑一致） */
  function updateCardBackUI() {
    const b = $("cardGraphBackBtn");
    if (!b) return;
    const n = cardHistory.length;
    b.disabled = n === 0;
    b.textContent = n ? "← 返回上一级（" + n + "）" : "← 返回上一级";
  }
  function openCardGraph(el, nodeId) {
    cardHistory = [];
    cardNodeId = nodeId;
    cardMode = "lite";
    cardTypeHidden.clear();
    renderCardGraph(el, nodeId);
  }
  /* 卡片页内导航（点「查看完整知识卡片」等）：沿用历史，记录上一次的图谱中心与知识卡片 */
  function navigateCardGraph(el, nodeId) {
    if (cardNodeId && cardNodeId !== nodeId) {
      cardHistory.push({ center: cardCurrentId, card: cardNodeId });
      if (cardHistory.length > 50) cardHistory.shift();
    }
    cardNodeId = nodeId;
    renderCardGraph(el, nodeId);
  }
  function cardGoBack() {
    if (!cardHistory.length) return;
    const prev = cardHistory.pop();
    updateCardBackUI();
    if (!prev || prev.center === undefined) return;
    if (prev.card && prev.card !== cardNodeId) {
      cardNodeId = prev.card;
      if (typeof window.snCardRenderLeft === "function") window.snCardRenderLeft(prev.card);
    }
    renderCardGraph($("cardPageGraph"), prev.center);
  }

  /* ---------- 卡片页图谱：精简/完整模式、属性枢纽聚合、完整列表弹层 ---------- */
  const CARD_ATTR_TYPES = { season: 1, part: 1, plant: 1 };
  const CARD_TYPE_UNITS = { herb: "味药材", formula: "首方剂", symptom: "个症状", efficacy: "种功效", plant: "种植物", part: "个部位", season: "个季节" };
  const CARD_LITE_LIMITS = {
    herb: { herb: 6, formula: 8, symptom: 8, efficacy: 8, plant: 2, part: 3, season: 2, "": 4 },
    formula: { herb: 10, symptom: 8, efficacy: 6, formula: 6, plant: 2, part: 2, season: 2, "": 4 },
  };

  function inferPeerType(pred, isOut, baseType) {
    switch (pred) {
      case "CONTAINS": return isOut ? "herb" : "formula";
      case "TREATS": return isOut ? "symptom" : (baseType === "symptom" ? "" : "symptom");
      case "HAS_EFFICACY": return isOut ? "efficacy" : (baseType === "efficacy" ? "" : "efficacy");
      case "FROM_PLANT": return isOut ? "plant" : "herb";
      case "HAS_PART": return isOut ? "part" : "herb";
      case "HARVEST_SEASON": return isOut ? "season" : "herb";
      case "INCOMPATIBLE_WITH":
      case "SAME_ORIGIN":
      case "CONFUSABLE_WITH": return "herb";
      default: return "";
    }
  }

  function itemsFromNeighbors(nb, opts) {
    opts = opts || {};
    const baseType = opts.baseType || "";
    const seen = new Set();
    if (opts.exclude) seen.add(opts.exclude);
    const items = [];
    const add = function (e, isOut) {
      if (!e || !e.peer || seen.has(e.peer)) return;
      seen.add(e.peer);
      let type = inferPeerType(e.predicate, isOut, baseType);
      const meta = nodeMeta.get(e.peer);
      if (!type && meta && meta.type) type = meta.type;
      items.push({
        id: e.peer,
        name: (meta && meta.name) || e.peer_name || e.peer,
        type: type || "",
        predicate: e.predicate,
        dir: isOut ? "out" : "in",
      });
    };
    (nb.out || []).forEach(function (e) { add(e, true); });
    (nb.in || []).forEach(function (e) { add(e, false); });
    return items;
  }

  function ensureItemMeta(items, alive) {
    const need = [];
    items.forEach(function (x) {
      const m = nodeMeta.get(x.id);
      const hasName = x.name && x.name !== x.id;
      const metaNamed = m && m.type && m.name && m.name !== x.id;
      if ((!x.type && !m) || (!hasName && !metaNamed)) need.push(x.id);
    });
    const unknown = need.filter(function (id, i, arr) { return arr.indexOf(id) === i; });
    return ensureMeta(unknown, null).then(function () {
      if (alive && !alive()) return;
      items.forEach(function (it) {
        const m = nodeMeta.get(it.id);
        if (m) {
          if (!m.type && it.type) m.type = it.type;
          if ((!m.name || m.name === it.id) && it.name && it.name !== it.id) m.name = it.name;
        } else if (it.type) {
          nodeMeta.set(it.id, { type: it.type, name: it.name || it.id });
        }
        const mm = nodeMeta.get(it.id);
        if (!it.type && mm && mm.type) it.type = mm.type;
        if (mm && mm.name && (!it.name || it.name === it.id)) it.name = mm.name;
      });
    });
  }

  /* 枢纽（季节/部位/植物）全部关联：每个枢纽只请求一次并缓存 */
  function getCardHub(id, type) {
    if (cardHubCache.has(id)) return Promise.resolve(cardHubCache.get(id));
    return kgGet("/kg/nodes/" + encodeURIComponent(id) + "/neighbors").then(function (nb) {
      if (nb.node) nodeMeta.set(id, metaOf(nb.node));
      const baseType = (nodeMeta.get(id) || {}).type || type || "";
      const items = itemsFromNeighbors(nb, { baseType: baseType });
      return ensureItemMeta(items, null).then(function () {
        const allHerb = items.length > 0 && items.every(function (x) { return x.type === "herb"; });
        const hub = { items: items, count: items.length, unit: allHerb ? " 味" : " 项" };
        cardHubCache.set(id, hub);
        return hub;
      });
    }).catch(function () { return null; });
  }

  /* 精简模式：只取中心的一阶邻居（不做二/三阶扩展），属性枢纽保留为聚合节点 */
  function collectCardLite(centerId, alive) {
    return kgGet("/kg/nodes/" + encodeURIComponent(centerId) + "/neighbors").then(function (nb) {
      if (alive && !alive()) return null;
      const center = nb.node || { id: centerId };
      if (center.id) nodeMeta.set(centerId, metaOf(center));
      const centerType = (nodeMeta.get(centerId) || {}).type || "";
      const items = itemsFromNeighbors(nb, { exclude: centerId, baseType: centerType });
      return ensureItemMeta(items, alive).then(function () {
        if (alive && !alive()) return null;
        return { center: center, centerType: centerType, items: items };
      });
    });
  }

  function buildCardLiteView(raw) {
    const centerId = raw.center.id;
    const centerType = raw.centerType;
    const limits = CARD_LITE_LIMITS[centerType] || CARD_LITE_LIMITS.herb;
    const nodes = new Map([[centerId, 0]]);
    const edges = [];
    const attrs = [];
    const groups = new Map();
    raw.items.forEach(function (it) {
      if (CARD_ATTR_TYPES[it.type]) attrs.push(it);
      else {
        const k = it.type || "";
        if (!groups.has(k)) groups.set(k, []);
        groups.get(k).push(it);
      }
    });
    const labelOf = new Map();
    const hubInfo = new Map();
    const aggInfo = new Map();
    const addEdge = function (it, overrideId) {
      const other = overrideId || it.id;
      const from = it.dir === "out" ? centerId : other;
      const to = it.dir === "out" ? other : centerId;
      edges.push({ from: from, to: to, predicate: it.predicate });
    };
    groups.forEach(function (arr, type) {
      const cap = limits[type] != null ? limits[type] : 4;
      arr.slice(0, cap).forEach(function (it) { nodes.set(it.id, 1); addEdge(it); });
      const hidden = arr.slice(cap);
      if (!hidden.length) return;
      const aggId = "__agg__:" + (type || "other");
      const label = "另有 " + hidden.length + " " + (CARD_TYPE_UNITS[type] || "个关联");
      nodeMeta.set(aggId, { type: "agg", name: label });
      nodes.set(aggId, 1);
      aggInfo.set(aggId, { hidden: hidden, label: label });
      addEdge(hidden[0], aggId);
    });
    const waits = attrs.map(function (it) {
      return getCardHub(it.id, it.type).then(function (hub) {
        if (!hub) return;
        hubInfo.set(it.id, { count: hub.count, unit: hub.unit });
        const nm = (nodeMeta.get(it.id) || {}).name || it.name;
        const typeLabel = (TYPE_META[it.type] || {}).label || "";
        labelOf.set(it.id, nm + (typeLabel ? "（" + typeLabel + "）" : "") + " · " + hub.count + hub.unit);
      });
    });
    return Promise.all(waits).then(function () {
      attrs.forEach(function (it) { nodes.set(it.id, 1); addEdge(it); });
      let best = "";
      hubInfo.forEach(function (v, k) {
        if (!best || v.count > hubInfo.get(best).count) best = k;
      });
      let aggTotal = 0;
      aggInfo.forEach(function (v) { aggTotal += v.hidden.length; });
      const noteParts = [];
      if (best) {
        const nm = (nodeMeta.get(best) || {}).name || best;
        noteParts.push("已折叠 " + hubInfo.get(best).count + " 条「" + nm + "」关联");
      }
      if (aggTotal) noteParts.push("另有 " + aggTotal + " 条已聚合");
      const note = noteParts.length ? noteParts.join(" · ") + "，点击节点查看全部" : "精简模式：仅显示直接关联";
      return { center: raw.center, nodes: nodes, edges: edges, hubInfo: hubInfo, aggInfo: aggInfo, labelOf: labelOf, note: note };
    });
  }

  /* 列表弹层：枢纽 / 聚合节点的完整关联（搜索 + 分页） */
  const kgListState = { items: [], page: 0, size: 20, q: "", title: "", emptyText: "暂无关联" };
  function renderKgList() {
    const q = String(kgListState.q || "").trim().toLowerCase();
    const filtered = kgListState.items.filter(function (it) {
      if (!q) return true;
      const label = ((TYPE_META[it.type] || {}).label || it.type || "").toLowerCase();
      return String(it.name || "").toLowerCase().indexOf(q) >= 0 || label.indexOf(q) >= 0;
    });
    const pages = Math.max(1, Math.ceil(filtered.length / kgListState.size));
    if (kgListState.page >= pages) kgListState.page = pages - 1;
    if (kgListState.page < 0) kgListState.page = 0;
    const rows = $("kgListRows");
    if (rows) {
      const part = filtered.slice(kgListState.page * kgListState.size, (kgListState.page + 1) * kgListState.size);
      rows.innerHTML = part.map(function (it) {
        const m = TYPE_META[it.type] || { label: it.type || "节点", color: "#999" };
        const pred = PRED_LABEL[it.predicate] || it.predicate || "";
        return '<button type="button" class="kg-list-row" data-kg-node="' + esc(it.id) + '">' +
          '<span class="kg-list-dot" style="background:' + m.color + '"></span>' +
          '<span class="kg-list-name">' + esc(it.name || it.id) + '</span>' +
          (pred ? '<span class="kg-list-pred">' + esc(pred) + '</span>' : "") +
          '<span class="kg-list-type">' + esc(m.label) + '</span>' +
          "</button>";
      }).join("") || (typeof stateBoxHtml === "function"
        ? stateBoxHtml("empty", kgListState.emptyText, { compact: true })
        : '<p class="muted">' + esc(kgListState.emptyText) + "</p>");
      rows.querySelectorAll("[data-kg-node]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          const id = btn.dataset.kgNode;
          closeKgList();
          jumpCardCenter(id);
        });
      });
    }
    const countEl = $("kgListCount");
    if (countEl) countEl.textContent = "共 " + filtered.length + " 条";
    const pageEl = $("kgListPage");
    if (pageEl) pageEl.textContent = "第 " + (kgListState.page + 1) + " / " + pages + " 页";
    const prev = $("kgListPrev"), next = $("kgListNext");
    if (prev) prev.disabled = kgListState.page <= 0;
    if (next) next.disabled = kgListState.page + 1 >= pages;
  }
  function openKgList(opts) {
    const modal = $("kgListNodeModal");
    if (!modal) return;
    opts = opts || {};
    kgListState.items = (opts.items || []).slice();
    kgListState.page = 0;
    kgListState.q = "";
    kgListState.title = opts.title || "关联列表";
    kgListState.emptyText = opts.emptyText || "暂无关联";
    const title = $("kgListTitle"); if (title) title.textContent = kgListState.title;
    const search = $("kgListSearch"); if (search) search.value = "";
    renderKgList();
    modal.classList.remove("hidden");
  }
  function closeKgList() {
    const modal = $("kgListNodeModal");
    if (modal) modal.classList.add("hidden");
  }
  function openCardHubDialog(hubId) {
    const cached = cardHubCache.get(hubId);
    const name = (nodeMeta.get(hubId) || {}).name || hubId;
    if (cached) { openKgList({ title: "「" + name + "」全部关联", items: cached.items }); return; }
    const type = (nodeMeta.get(hubId) || {}).type || "";
    getCardHub(hubId, type).then(function (hub) {
      if (!hub) { openKgList({ title: "「" + name + "」全部关联", items: [], emptyText: "加载失败" }); return; }
      openKgList({ title: "「" + name + "」全部关联", items: hub.items });
    });
  }
  function jumpCardCenter(id) {
    const slot = $("cardPageGraph");
    if (!slot) return;
    if (cardCurrentId && cardCurrentId !== id) {
      cardHistory.push({ center: cardCurrentId, card: cardNodeId });
      if (cardHistory.length > 50) cardHistory.shift();
    }
    renderCardGraph(slot, id);
  }
  function updateCardGraphBar(mode, note) {
    const hint = $("cardGraphHint");
    if (hint) { hint.textContent = note || ""; hint.title = note || ""; }
    document.querySelectorAll(".card-graph-mode").forEach(function (b) {
      const on = b.dataset.cardGraphMode === mode;
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }
  function bindCardGraphTools() {
    document.querySelectorAll(".card-graph-mode").forEach(function (b) {
      b.addEventListener("click", function () {
        const m = b.dataset.cardGraphMode || "lite";
        if (m === cardMode) return;
        cardMode = m;
        if (cardCurrentId) renderCardGraph($("cardPageGraph"), cardCurrentId);
      });
    });
    const resetBtn = $("cardGraphReset");
    if (resetBtn) resetBtn.addEventListener("click", function () {
      cardTypeHidden.clear();
      if (cardView) redrawCardView();
      else if (cardCurrentId) renderCardGraph($("cardPageGraph"), cardCurrentId);
    });
    const fullBtn = $("cardGraphFull");
    if (fullBtn) {
      const host = document.querySelector(".card-page-right");
      fullBtn.addEventListener("click", function () {
        if (document.fullscreenElement) {
          if (document.exitFullscreen) document.exitFullscreen().catch(function () {});
          return;
        }
        if (host && host.requestFullscreen) {
          host.requestFullscreen().catch(function () { showToast("当前环境无法进入全屏", "error"); });
        } else {
          showToast("当前浏览器不支持全屏", "error");
        }
      });
      document.addEventListener("fullscreenchange", function () {
        const on = !!document.fullscreenElement;
        fullBtn.textContent = on ? "⛶ 退出" : "⛶ 全屏";
        fullBtn.setAttribute("aria-pressed", on ? "true" : "false");
        setTimeout(function () {
          if (card2d && typeof card2d.resize === "function" && !card2d.isDisposed()) card2d.resize();
        }, 80);
      });
    }
    const modal = $("kgListNodeModal");
    if (!modal) return;
    const closeBtn = $("kgListClose");
    if (closeBtn) closeBtn.addEventListener("click", closeKgList);
    const mask = modal.querySelector(".modal-mask");
    if (mask) mask.addEventListener("click", closeKgList);
    const search = $("kgListSearch");
    if (search) search.addEventListener("input", function () {
      kgListState.q = search.value;
      kgListState.page = 0;
      renderKgList();
    });
    const prev = $("kgListPrev");
    if (prev) prev.addEventListener("click", function () { kgListState.page -= 1; renderKgList(); });
    const next = $("kgListNext");
    if (next) next.addEventListener("click", function () { kgListState.page += 1; renderKgList(); });
    window.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !modal.classList.contains("hidden")) {
        e.preventDefault();
        e.stopPropagation();
        closeKgList();
      }
    }, true);
  }

  /* 在指定容器中渲染某节点的关系图（知识卡片页右侧用，默认 2D） */
  function filteredCardGraph(view) {
    const centerId = view.center.id;
    const nodes = new Map();
    view.nodes.forEach(function (depth, id) {
      if (id === centerId) { nodes.set(id, depth); return; }
      const t = (nodeMeta.get(id) || {}).type;
      if (cardTypeHidden.has(t)) return;
      nodes.set(id, depth);
    });
    const edges = (view.edges || []).filter(function (e) { return nodes.has(e.from) && nodes.has(e.to); });
    return { nodes: nodes, edges: edges };
  }
  function redrawCardView() {
    const el = $("cardPageGraph");
    if (!el || !cardView) return;
    const vis = filteredCardGraph(cardView);
    renderCardLegend(cardView.nodes);
    if (window.echarts) {
      drawEgo2D(cardView.center, vis.nodes, vis.edges, el, null, "card", cardView.opts);
    } else if (typeof window.ForceGraph3D === "function") {
      drawEgo3D(cardView.center, vis.nodes, vis.edges, el, null, "card");
    } else {
      el.innerHTML = stateBoxHtml("error", "图谱组件未加载", { fill: true, icon: "!" });
    }
  }
  function toggleCardType(type) {
    if (!type) return;
    if (cardTypeHidden.has(type)) cardTypeHidden.delete(type); else cardTypeHidden.add(type);
    if (cardView) redrawCardView();
  }

  function renderCardGraph(el, nodeId) {
    if (!el) return;
    const my = ++cardSeq;
    cardCurrentId = nodeId;
    updateCardBackUI();
    stopCardGraph();
    cardView = null;
    el.innerHTML = stateBoxHtml("loading", "正在加载知识图谱…", { fill: true });
    const alive = function () { return my === cardSeq; };
    const fail = function (e) {
      if (!alive()) return;
      cardView = null;
      renderCardLegend(null);
      updateCardGraphBar(cardMode, "");
      el.innerHTML = stateBoxHtml("error", "加载失败：" + e.message, { fill: true, retry: true, icon: "!" });
      const retry = el.querySelector(".state-retry");
      if (retry) retry.addEventListener("click", function () { renderCardGraph(el, nodeId); });
    };
    if (cardMode === "full") {
      collectEgo(nodeId, alive).then(function (res) {
        if (!res || !alive()) return;
        const opts = {
          onNodeClick: function (d) {
            const meta = nodeMeta.get(d.id) || {};
            if (CARD_ATTR_TYPES[meta.type]) { openCardHubDialog(d.id); return true; }
            return false;
          },
        };
        cardView = { center: res.center, nodes: res.nodes, edges: res.edges, opts: opts };
        updateCardGraphBar("full", "完整模式：显示全部关联（较拥挤时可切回精简）");
        redrawCardView();
      }).catch(fail);
      return;
    }
    collectCardLite(nodeId, alive).then(function (raw) {
      if (!raw || !alive()) return null;
      return buildCardLiteView(raw).then(function (view) {
        if (!alive()) return;
        const opts = {
          labelOf: view.labelOf,
          hubInfo: view.hubInfo,
          aggInfo: view.aggInfo,
          onNodeClick: function (d) {
            if (view.aggInfo.has(d.id)) {
              openKgList({ title: d.name, items: view.aggInfo.get(d.id).hidden });
              return true;
            }
            if (view.hubInfo.has(d.id)) { openCardHubDialog(d.id); return true; }
            return false;
          },
        };
        cardView = { center: view.center, nodes: view.nodes, edges: view.edges, opts: opts };
        updateCardGraphBar("lite", view.note);
        redrawCardView();
      });
    }).catch(fail);
  }

  function exitFull() {
    fullMode = false;
    graphShown = false;
    updateBackUI();
    if (full && full.graph) {
      try { full.graph.pauseAnimation(); } catch (e) { /* ignore */ }
      if (full.graph.__stopLabels) { try { full.graph.__stopLabels(); } catch (e) { /* ignore */ } }
    }
    full = null;
    stopEgoGraph();
    stopEgo2d();
    stopFull2d();
    const slot = $("graphCanvas");
    if (slot) slot.innerHTML = '<p class="muted">在上方搜索节点（也可点击示例填入后搜索）。</p>';
  }

  function fetchAllPaged(path) {
    return kgGet(path + "?page=0&size=200").then(function (first) {
      const total = first.total || 0;
      const items = (first.items || []).slice();
      const pages = Math.ceil(total / 200);
      const rest = [];
      for (let p = 1; p < pages; p++) rest.push(p);
      const chunks = [];
      for (let i = 0; i < rest.length; i += 6) chunks.push(rest.slice(i, i + 6));
      return chunks.reduce(function (p, batch) {
        return p.then(function () {
          return Promise.all(batch.map(function (pg) {
            return kgGet(path + "?page=" + pg + "&size=200").catch(function () { return null; });
          })).then(function (list) {
            list.forEach(function (r) {
              if (r && r.items) items.push.apply(items, r.items);
            });
          });
        });
      }, Promise.resolve()).then(function () { return items; });
    });
  }

  /* ---------- 路径探索：两个实体之间有什么联系（全部由图谱关系推导） ---------- */
  let fullDataPromise = null;
  function loadFullData() {
    if (!fullDataPromise) {
      fullDataPromise = Promise.all([fetchAllPaged("/kg/nodes"), fetchAllPaged("/kg/triples")])
        .then(function (r) { return { nodes: r[0], edges: r[1] }; })
        .catch(function (e) { fullDataPromise = null; throw e; });
    }
    return fullDataPromise;
  }

  function findNodeByName(q) {
    const name = String(q || "").trim();
    if (!name) return Promise.resolve(null);
    return kgGet("/kg/nodes?q=" + encodeURIComponent(name) + "&size=20").then(function (d) {
      const items = d.items || [];
      const hit = items.find(function (it) { return it.name === name; }) || items[0];
      if (!hit) return null;
      nodeMeta.set(hit.id, { type: hit.type, name: hit.name || hit.id });
      return { id: hit.id, name: hit.name || hit.id, type: hit.type };
    });
  }

  function findShortestPath(data, fromId, toId) {
    if (fromId === toId) return { nodes: [fromId], edges: [] };
    const adj = new Map();
    data.edges.forEach(function (e) {
      if (!adj.has(e.subject)) adj.set(e.subject, []);
      if (!adj.has(e.object)) adj.set(e.object, []);
      adj.get(e.subject).push({ to: e.object, pred: e.predicate, subj: e.subject, obj: e.object });
      adj.get(e.object).push({ to: e.subject, pred: e.predicate, subj: e.subject, obj: e.object });
    });
    const prev = new Map();
    prev.set(fromId, null);
    const queue = [fromId];
    while (queue.length) {
      const cur = queue.shift();
      const list = adj.get(cur) || [];
      for (let i = 0; i < list.length; i++) {
        const nx = list[i];
        if (prev.has(nx.to)) continue;
        prev.set(nx.to, { from: cur, edge: nx });
        if (nx.to === toId) {
          const pathNodes = [toId];
          const pathEdges = [];
          let p = toId;
          while (prev.get(p)) {
            const pp = prev.get(p);
            pathEdges.unshift({ from: pp.from, to: p, predicate: pp.edge.pred, subject: pp.edge.subj, object: pp.edge.obj });
            pathNodes.unshift(pp.from);
            p = pp.from;
          }
          return { nodes: pathNodes, edges: pathEdges };
        }
        queue.push(nx.to);
      }
    }
    return null;
  }

  function drawPath2D(path, nameMap) {
    const slot = $("graphCanvas");
    if (!slot) return;
    stopEgoGraph();
    stopEgo2d();
    stopFull2d();
    fullMode = false;
    updateBackUI();
    if (!window.echarts) { slot.innerHTML = '<p class="muted">当前环境不支持 2D 路径视图。</p>'; return; }
    slot.innerHTML = "";
    const chart = echarts.init(slot);
    const nodes = path.nodes.map(function (id) {
      const meta = nodeMeta.get(id) || {};
      const nm = meta.name || nameMap.get(id) || id;
      const type = meta.type || "";
      const tm = TYPE_META[type] || { label: "节点", color: "#8a938a" };
      return {
        id: id, name: nm, dispName: nm, _type: type,
        symbol: "circle", symbolSize: 18,
        itemStyle: { color: tm.color, borderColor: "#fffdf7", borderWidth: 2, shadowBlur: 6, shadowColor: "rgba(60,70,50,.25)" },
        label: { show: true, position: "bottom", fontSize: 12, color: "#2c3a2f", width: 96, overflow: "break", distance: 6 },
      };
    });
    const links = path.edges.map(function (e) {
      return {
        source: e.from, target: e.to, predicate: e.predicate,
        label: { show: true, formatter: PRED_LABEL[e.predicate] || e.predicate, fontSize: 11, color: "#5f6c60", backgroundColor: "#fffdf7", borderColor: "#ddd6c3", borderWidth: 1, borderRadius: 4, padding: [2, 5] },
        lineStyle: { color: PRED_COLOR[e.predicate] || "#a9b6a3", opacity: 0.8, width: 1.6, curveness: 0.06 },
        emphasis: { focus: "none", scale: false },
        edgeSymbol: ["none", "none"],
      };
    });
    const option = {
      backgroundColor: "#f2f5f2",
      series: [{
        type: "graph", layout: "force", animation: false, roam: true,
        force: { repulsion: 900, edgeLength: [130, 200], gravity: 0.08, friction: 0.6, layoutAnimation: false },
        edgeSymbol: ["none", "none"], edgeSymbolSize: 4,
        label: { show: true },
        labelLayout: { hideOverlap: true },
        emphasis: { focus: "none", scale: false },
        data: nodes, links: links,
      }],
    };
    chart.setOption(option);
    freezeLayout2D(chart, option);
    attachHover2D(chart, function () { return option; }, slot);
    chart.on("click", function (p) {
      if (p.dataType !== "node") return;
      showFloatCard(p.data.id, p.data.name, p.data._type, slot);
    });
    chart.on("dblclick", function (p) {
      if (p.dataType !== "node") return;
      focusNode(p.data.id);
    });
    ego2d = chart;
    const detail = $("graphDetail");
    if (detail) detail.textContent = "路径探索：" + path.nodes.map(function (id) { return (nodeMeta.get(id) || {}).name || id; }).join(" → ") + " · 点击节点查看详情 · 双击以它为中心";
  }

  function renderPathResult(a, b, path, nameMap) {
    const box = $("kgPathResult");
    if (!box) return;
    box.hidden = false;
    const typeLabel = function (id) { return (TYPE_META[(nodeMeta.get(id) || {}).type] || {}).label || "节点"; };
    const chain = path.nodes.map(function (id, i) {
      let html = '<button type="button" class="kg-path-node" data-id="' + esc(id) + '">' + esc(nameMap.get(id) || id) + "<small>" + esc(typeLabel(id)) + "</small></button>";
      if (i < path.edges.length) {
        const e = path.edges[i];
        html += '<span class="kg-path-rel" title="' + esc(e.predicate) + '">' + esc(PRED_LABEL[e.predicate] || e.predicate) + "</span>";
      }
      return html;
    }).join("");
    const sentence = path.edges.map(function (e) {
      return "「" + (nameMap.get(e.subject) || e.subject) + "」" + (PRED_LABEL[e.predicate] || e.predicate) + "「" + (nameMap.get(e.object) || e.object) + "」";
    }).join("；");
    box.innerHTML =
      '<div class="kg-path-head"><span class="seal">联系路径</span><span class="kg-path-meta">' +
      esc(nameMap.get(a.id) || a.name) + " ↔ " + esc(nameMap.get(b.id) || b.name) + " · 经 " + Math.max(0, path.edges.length - 1) + " 个中间实体</span>" +
      '<button type="button" class="kg-path-close" title="关闭">×</button></div>' +
      '<div class="kg-path-chain">' + chain + "</div>" +
      '<div class="kg-path-sentence">' + esc(sentence) + "</div>";
    box.querySelector(".kg-path-close").addEventListener("click", function () { box.hidden = true; });
    box.querySelectorAll(".kg-path-node").forEach(function (el) {
      el.addEventListener("click", function () { focusNode(el.dataset.id); });
    });
  }

  function runPathExplore() {
    const from = ($("kgPathFrom") || {}).value || "";
    const to = ($("kgPathTo") || {}).value || "";
    const box = $("kgPathResult");
    if (!box) return;
    box.hidden = false;
    if (!from.trim() || !to.trim()) {
      box.innerHTML = '<span class="muted">请填写起点与终点，例如「人参」和「西洋参」。</span>';
      return;
    }
    box.innerHTML = '<span class="muted">正在查找两实体之间的联系…（首次需加载全库数据）</span>';
    Promise.all([findNodeByName(from), findNodeByName(to), loadFullData()]).then(function (r) {
      const a = r[0], b = r[1], data = r[2];
      if (!a || !b) {
        box.innerHTML = '<span class="muted">' + (!a ? "未找到起点「" + esc(from.trim()) + "」" : "") + (!a && !b ? "，" : "") + (!b ? "未找到终点「" + esc(to.trim()) + "」" : "") + "，请换个名称试试。</span>";
        return;
      }
      const path = findShortestPath(data, a.id, b.id);
      if (!path) {
        box.innerHTML = '<span class="muted">「' + esc(a.name) + "」与「" + esc(b.name) + "」之间暂无可核实的关系链路。</span>";
        return;
      }
      const nameMap = new Map();
      data.nodes.forEach(function (n) {
        const m = nodeMeta.get(n.id) || {};
        nameMap.set(n.id, m.name || n.name || n.id);
      });
      nameMap.set(a.id, a.name);
      nameMap.set(b.id, b.name);
      ensureMeta(path.nodes, nameMap).then(function () {
        renderPathResult(a, b, path, nameMap);
        drawPath2D(path, nameMap);
      });
    }).catch(function (e) {
      box.innerHTML = '<span class="muted">路径查找失败：' + esc(e.message) + "</span>";
    });
  }

  /* ---------- 讲解路线：每一步旁白都由真实邻域数据生成 ---------- */
  let tourState = null;
  function tourRender() {
    const box = $("kgTour");
    if (!box || !tourState) return;
    const step = tourState.steps[tourState.index];
    box.hidden = false;
    box.innerHTML =
      '<div class="kg-tour-head"><span class="seal">讲解</span><span class="kg-tour-step">第 ' + (tourState.index + 1) + " / " + tourState.steps.length + " 步</span>" +
      '<button type="button" class="kg-tour-close" title="结束讲解">×</button></div>' +
      '<p class="kg-tour-text">' + esc(step.narr) + "</p>" +
      '<div class="kg-tour-actions">' +
      '<button type="button" class="btn-ghost kg-tour-prev"' + (tourState.index <= 0 ? " disabled" : "") + ">上一步</button>" +
      '<button type="button" class="btn-primary kg-tour-next"' + (tourState.index >= tourState.steps.length - 1 ? " disabled" : "") + ">下一步</button>" +
      "</div>";
    box.querySelector(".kg-tour-prev").addEventListener("click", function () {
      if (tourState.index > 0) { tourState.index -= 1; tourRender(); focusNode(tourState.steps[tourState.index].id); }
    });
    box.querySelector(".kg-tour-next").addEventListener("click", function () {
      if (tourState.index < tourState.steps.length - 1) { tourState.index += 1; tourRender(); focusNode(tourState.steps[tourState.index].id); }
    });
    box.querySelector(".kg-tour-close").addEventListener("click", function () { tourState = null; box.hidden = true; });
  }
  function startTour(name) {
    const box = $("kgTour");
    if (!box) return;
    box.hidden = false;
    box.innerHTML = '<span class="muted">正在准备讲解路线…</span>';
    findNodeByName(name).then(function (start) {
      if (!start) { box.innerHTML = '<span class="muted">未找到「' + esc(name) + '」。</span>'; return null; }
      return kgGet("/kg/nodes/" + encodeURIComponent(start.id) + "/neighbors").then(function (nb) {
        const nm = metaOf(nb.node || {}).name || start.name;
        const out = nb.out || [], inn = nb.in || [];
        const eff = out.filter(function (e) { return e.predicate === "HAS_EFFICACY" && e.peer_name; }).map(function (e) { return e.peer_name; });
        const treats = out.filter(function (e) { return e.predicate === "TREATS" && e.peer_name; }).map(function (e) { return e.peer_name; });
        const formulas = inn.filter(function (e) { return e.predicate === "CONTAINS" && e.peer; }).map(function (e) { return { id: e.peer, name: e.peer_name || e.peer }; });
        const steps = [];
        steps.push({
          id: start.id,
          narr: "「" + nm + "」（" + ((TYPE_META[start.type] || {}).label || "节点") + "）" +
            (eff.length ? " · 功效：" + eff.slice(0, 4).join("、") : "") +
            (treats.length ? " · 主治：" + treats.slice(0, 4).join("、") : "") +
            (formulas.length ? " · 含于方剂：" + formulas.slice(0, 3).map(function (f) { return f.name; }).join("、") + "（共 " + formulas.length + " 首）" : ""),
        });
        if (!formulas.length) return steps;
        const f = formulas[0];
        nodeMeta.set(f.id, { type: "formula", name: f.name });
        return kgGet("/kg/nodes/" + encodeURIComponent(f.id) + "/neighbors").then(function (fnb) {
          const fout = fnb.out || [];
          const herbs = fout.filter(function (e) { return e.predicate === "CONTAINS" && e.peer; }).map(function (e) { return { id: e.peer, name: e.peer_name || e.peer }; });
          const syms = fout.filter(function (e) { return e.predicate === "TREATS" && e.peer; }).map(function (e) { return { id: e.peer, name: e.peer_name || e.peer }; });
          steps.push({
            id: f.id,
            narr: "顺着「含有」关系来到方剂「" + f.name + "」" +
              (herbs.length ? " · 组成（" + herbs.length + " 味）：" + herbs.slice(0, 6).map(function (x) { return x.name; }).join("、") : "") +
              (syms.length ? " · 治疗：" + syms.slice(0, 4).map(function (x) { return x.name; }).join("、") : ""),
          });
          if (syms.length) {
            const s = syms[0];
            nodeMeta.set(s.id, { type: "symptom", name: s.name });
            steps.push({ id: s.id, narr: "症状「" + s.name + "」与方剂「" + f.name + "」相连；双击任一节点可以继续探索它自己的邻域。" });
          } else if (herbs.length) {
            const hb = herbs[0];
            nodeMeta.set(hb.id, { type: "herb", name: hb.name });
            steps.push({ id: hb.id, narr: "方剂「" + f.name + "」含药材「" + hb.name + "」，点击节点可以查看它的性味归经与功效。" });
          }
          return steps;
        });
      });
    }).then(function (steps) {
      if (!steps || !steps.length) return;
      tourState = { steps: steps, index: 0 };
      tourRender();
      focusNode(steps[0].id);
    }).catch(function (e) {
      box.innerHTML = '<span class="muted">讲解路线加载失败：' + esc(e.message) + "</span>";
    });
  }
  /* ---------- 讲解路线起点：从图谱里取“含于方剂最多的 50 味药材”，不再写死 ---------- */
let tourChoicesCache = null;
function loadTourChoices(box) {
  const render = function (herbs) {
    const boxEl = box.querySelector(".kg-tour-choices");
    if (!boxEl) return;
    if (!herbs.length) { boxEl.innerHTML = '<span class="muted">图谱中暂无可讲解的药材。</span>'; return; }
    boxEl.innerHTML = herbs.map(function (h) {
      return '<button type="button" class="kg-tour-start" data-name="' + esc(h.name) + '" title="含于方剂 ' + h.n + ' 首">' + esc(h.name) + "</button>";
    }).join("");
    boxEl.querySelectorAll(".kg-tour-start").forEach(function (b) {
      b.addEventListener("click", function () { startTour(b.dataset.name); });
    });
    const step = box.querySelector(".kg-tour-step");
    if (step) step.textContent = "选一味药开始（共 " + herbs.length + " 味）";
  };
  if (tourChoicesCache) { render(tourChoicesCache); return; }
  kgGet("/kg/triples?predicate=CONTAINS&page=0&size=200").then(function (first) {
    const total = first.total || 0;
    const pages = Math.max(1, Math.ceil(total / 200));
    const rest = [];
    for (let pg = 1; pg < pages; pg++) rest.push(pg);
    const chunks = [];
    for (let i = 0; i < rest.length; i += 6) chunks.push(rest.slice(i, i + 6));
    return chunks.reduce(function (pr, batch) {
      return pr.then(function () {
        return Promise.all(batch.map(function (pg) {
          return kgGet("/kg/triples?predicate=CONTAINS&page=" + pg + "&size=200").catch(function () { return null; });
        })).then(function (list) {
          list.forEach(function (r) { if (r && r.items) first.items.push.apply(first.items, r.items); });
        });
      });
    }, Promise.resolve()).then(function () { return first.items; });
  }).then(function (items) {
    const map = new Map();
    (items || []).forEach(function (t) {
      if (!t || t.predicate !== "CONTAINS" || !t.object || !t.object_name) return;
      if (!map.has(t.object)) map.set(t.object, { id: t.object, name: t.object_name, n: 0 });
      map.get(t.object).n += 1;
    });
    const herbs = Array.from(map.values()).sort(function (a, b) {
      return b.n - a.n || a.name.localeCompare(b.name, "zh-Hans-CN");
    }).slice(0, 50);
    tourChoicesCache = herbs;
    render(herbs);
  }).catch(function (e) {
    const boxEl = box.querySelector(".kg-tour-choices");
    if (boxEl) boxEl.innerHTML = '<span class="muted">加载失败：' + esc(e.message) + '</span>';
  });
}

function bindExploreTools() {
    const go = $("kgPathGo");
    if (go) go.addEventListener("click", runPathExplore);
    ["kgPathFrom", "kgPathTo"].forEach(function (id) {
      const inp = $(id);
      if (inp) inp.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); runPathExplore(); } });
    });
    const tourBtn = $("kgTourBtn");
    if (tourBtn) tourBtn.addEventListener("click", function () {
      const box = $("kgTour");
      if (!box) return;
      box.hidden = false;
      box.innerHTML =
        '<div class="kg-tour-head"><span class="seal">讲解</span><span class="kg-tour-step">选一味药开始</span>' +
        '<button type="button" class="kg-tour-close" title="结束讲解">×</button></div>' +
        '<div class="kg-tour-choices"><span class="muted">正在从知识图谱加载药材…</span></div>' +
        '<p class="kg-tour-text">讲解路线会从这味药的图谱邻域出发，逐步走到它所在的方剂与所治的症状；每一步旁白都来自图谱中的真实关系。</p>';
      box.querySelector(".kg-tour-close").addEventListener("click", function () { box.hidden = true; });
      loadTourChoices(box);
    });
  }
  function layoutFull(nodes, edges, idx) {
    const n = nodes.length;
    const pos = new Float64Array(n * 2);
    for (let i = 0; i < n; i++) {
      const a = Math.random() * Math.PI * 2;
      const r = Math.sqrt(Math.random()) * 700;
      pos[2 * i] = Math.cos(a) * r;
      pos[2 * i + 1] = Math.sin(a) * r;
    }
    const adj = [];
    edges.forEach(function (e) {
      const a = idx.get(e.subject);
      const b = idx.get(e.object);
      if (a !== undefined && b !== undefined) adj.push(a, b);
    });

    const cell = 110;
    const rep = 58;
    const ideal = 46;
    const iterations = 110;

    for (let it = 0; it < iterations; it++) {
      const cool = 0.7 * (1 - it / iterations) + 0.08;
      const grid = new Map();
      for (let i = 0; i < n; i++) {
        const gx = Math.floor(pos[2 * i] / cell);
        const gy = Math.floor(pos[2 * i + 1] / cell);
        const key = gx + ":" + gy;
        let arr = grid.get(key);
        if (!arr) { arr = []; grid.set(key, arr); }
        arr.push(i);
      }
      for (let i = 0; i < n; i++) {
        const gx = Math.floor(pos[2 * i] / cell);
        const gy = Math.floor(pos[2 * i + 1] / cell);
        for (let ox = -1; ox <= 1; ox++) {
          for (let oy = -1; oy <= 1; oy++) {
            const arr = grid.get((gx + ox) + ":" + (gy + oy));
            if (!arr) continue;
            for (let t = 0; t < arr.length; t++) {
              const j = arr[t];
              if (j <= i) continue;
              let dx = pos[2 * i] - pos[2 * j];
              let dy = pos[2 * i + 1] - pos[2 * j + 1];
              const d = Math.hypot(dx, dy) || 0.01;
              if (d < rep) {
                const f = (rep - d) / d * 0.5 * cool;
                dx *= f; dy *= f;
                pos[2 * i] += dx; pos[2 * i + 1] += dy;
                pos[2 * j] -= dx; pos[2 * j + 1] -= dy;
              }
            }
          }
        }
      }
      for (let k = 0; k < adj.length; k += 2) {
        const a = adj[k];
        const b = adj[k + 1];
        let dx = pos[2 * b] - pos[2 * a];
        let dy = pos[2 * b + 1] - pos[2 * a + 1];
        const d = Math.hypot(dx, dy) || 0.01;
        const f = (d - ideal) / d * 0.12 * cool;
        dx *= f; dy *= f;
        pos[2 * a] += dx; pos[2 * a + 1] += dy;
        pos[2 * b] -= dx; pos[2 * b + 1] -= dy;
      }
    }
    return pos;
  }

  function fitFull() {
    const f = full;
    if (!f) return;
    const w = f.canvas.width / f.dpr;
    const h = f.canvas.height / f.dpr;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (let i = 0; i < f.nodes.length; i++) {
      const x = f.pos[2 * i];
      const y = f.pos[2 * i + 1];
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
    const bw = Math.max(1, maxX - minX);
    const bh = Math.max(1, maxY - minY);
    f.k = Math.min(w / (bw + 120), h / (bh + 120));
    f.ox = w / 2 - (minX + bw / 2) * f.k;
    f.oy = h / 2 - (minY + bh / 2) * f.k;
  }

  function drawFull() {
    const f = full;
    if (!f) return;
    const canvas = f.canvas;
    const ctx = f.ctx;
    const w = canvas.width / f.dpr;
    const h = canvas.height / f.dpr;
    ctx.setTransform(f.dpr, 0, 0, f.dpr, 0, 0);
    ctx.fillStyle = "#07131f";
    ctx.fillRect(0, 0, w, h);
    ctx.setTransform(f.dpr * f.k, 0, 0, f.dpr * f.k, f.dpr * f.ox, f.dpr * f.oy);

    ctx.strokeStyle = "rgba(120,170,220,0.16)";
    ctx.lineWidth = 0.7 / f.k;
    ctx.beginPath();
    for (let i = 0; i < f.edges.length; i++) {
      const a = f.edgeIdx[2 * i];
      const b = f.edgeIdx[2 * i + 1];
      ctx.moveTo(f.pos[2 * a], f.pos[2 * a + 1]);
      ctx.lineTo(f.pos[2 * b], f.pos[2 * b + 1]);
    }
    ctx.stroke();

    for (let i = 0; i < f.nodes.length; i++) {
      ctx.fillStyle = FULL_COLOR[f.nodes[i].type] || "#8fa3b8";
      const deg = f.deg ? f.deg[i] : 0;
      ctx.beginPath();
      ctx.arc(f.pos[2 * i], f.pos[2 * i + 1], 2.6 + Math.min(7, deg * 0.35), 0, Math.PI * 2);
      ctx.fill();
    }

    if (f.hover !== null && f.hover !== undefined) {
      const i = f.hover;
      const x = f.pos[2 * i];
      const y = f.pos[2 * i + 1];
      ctx.fillStyle = "#ffffff";
      ctx.beginPath();
      ctx.arc(x, y, 7, 0, Math.PI * 2);
      ctx.fill();
      const node = f.nodes[i];
      const meta = nodeMeta.get(node.id) || {};
      const name = meta.name || node.name || node.id;
      ctx.font = (14 / f.k) + "px system-ui, sans-serif";
      ctx.fillStyle = "#eaf3fb";
      ctx.fillText(name, x + 10 / f.k, y - 8 / f.k);
    }
  }

  function stopFull2d() {
    if (full2d) {
      try { full2d.dispose(); } catch (e) { /* ignore */ }
      full2d = null;
    }
  }

  function enterFull() {
    const slot = $("graphCanvas");
    if (!slot) return;
    seq += 1;                 // 使尚未返回的 focusNode 请求失效，避免覆盖全库图
    stopEgoGraph();
    stopEgo2d();
    stopFull2d();
    fullMode = true;
    updateBackUI();
    slot.innerHTML = '<p class="muted">正在加载全库图谱…</p>';

    Promise.all([fetchAllPaged("/kg/nodes"), fetchAllPaged("/kg/triples")])
      .then(function (res) {
        if (!fullMode) return;
        if (mode2d && window.echarts) {
          enterFullEcharts(slot, res[0], res[1]);
        } else if (typeof window.ForceGraph3D === "function") {
          enterFull3D(slot, res[0], res[1]);
        } else {
          enterFull2D(slot, res[0], res[1]);
        }
      })
      .catch(function (e) {
        if (!fullMode) return;
        slot.innerHTML = stateBoxHtml("error", "加载失败：" + e.message, { fill: true, icon: "!" });
      });
  }

  /* ---------- 全库 2D 图（ECharts 浅色，核心骨架） ---------- */
  function enterFullEcharts(slot, nodes, edges) {
    const ALL_TYPES = ["herb", "formula", "symptom", "efficacy", "plant", "part", "season"];
    const CORE_TYPES = ["herb", "formula"];
    const MAX_2D_NODES = 1200;   // 2D 全库图节点上限：超出则提示收窄条件（强制力导向大图会卡死）

    const ids = new Set();
    nodes.forEach(function (n) { ids.add(n.id); });

    const deg = {};
    const allEdges = [];
    edges.forEach(function (e) {
      if (!ids.has(e.subject) || !ids.has(e.object)) return;
      allEdges.push({ source: e.subject, target: e.object, predicate: e.predicate });
      deg[e.subject] = (deg[e.subject] || 0) + 1;
      deg[e.object] = (deg[e.object] || 0) + 1;
    });

    const typeCount = {};
    const master = [];
    const masterById = new Map();
    nodes.forEach(function (n) {
      typeCount[n.type] = (typeCount[n.type] || 0) + 1;
      if (!deg[n.id]) return;
      const meta = nodeMeta.get(n.id) || {};
      const nm = meta.name || n.name || n.id;
      const obj = {
        id: n.id,
        name: nm,
        baseName: nm,
        dispName: nm,
        type: n.type,
        deg: deg[n.id],
      };
      master.push(obj);
      masterById.set(n.id, obj);
    });

    /* 核心度：药材↔方剂 的 CONTAINS 关联数（用来筛出“核心骨架”） */
    const coreDeg = Object.create(null);
    allEdges.forEach(function (e) {
      if (e.predicate !== "CONTAINS") return;
      const a = masterById.get(e.source);
      const b = masterById.get(e.target);
      if (!a || !b) return;
      if ((a.type === "herb" && b.type === "formula") || (a.type === "formula" && b.type === "herb")) {
        coreDeg[e.source] = (coreDeg[e.source] || 0) + 1;
        coreDeg[e.target] = (coreDeg[e.target] || 0) + 1;
      }
    });

    const CORE_MIN = 8;
    const THRESH_STEPS = [8, 6, 4, 2];

    const state = {
      types: new Set(CORE_TYPES),
      collapse: true,
      expanded: new Set(),
      threshold: CORE_MIN,
      rendered: [],
      renderedLinks: [],
      hiddenLeafCount: 0,
      hiddenIso: 0,
      hubDeg: 0,
    };

    slot.innerHTML = "";
    const box = document.createElement("div");
    box.className = "kg-2d kg-2d-full";
    slot.appendChild(box);

    const chart = window.echarts.init(box, null, { renderer: "canvas" });
    full2d = chart;

    /* ECharts 初始化会清空容器，工具条要在它之后追加 */
    const bar = document.createElement("div");
    bar.className = "kg-filter-bar kg-filter-bar-light";
    box.appendChild(bar);

    const cats = ALL_TYPES;

    /* 植物 → 任一药材（用于给植物节点取缩略图） */
    const plantHerb = Object.create(null);
    allEdges.forEach(function (e) {
      if (e.predicate !== "FROM_PLANT") return;
      const a = masterById.get(e.source);
      const b = masterById.get(e.target);
      if (!a || !b) return;
      if (a.type === "herb" && b.type === "plant" && !plantHerb[b.id]) plantHerb[b.id] = a.id;
      else if (b.type === "herb" && a.type === "plant" && !plantHerb[a.id]) plantHerb[a.id] = b.id;
    });
    let viewSeq = 0;

    let curOption = null;
    const resetHover2D = attachHover2D(chart, function () { return curOption; }, box, $("graphDetail"));

    function buildView() {
      const cand = new Set();
      master.forEach(function (n) {
        if (!state.types.has(n.type)) return;
        if (state.threshold > 0 &&
            (n.type === "herb" || n.type === "formula") &&
            (coreDeg[n.id] || 0) < state.threshold) return;
        cand.add(n.id);
      });

      const actLinks = [];
      const actDeg = new Map();
      const adj = new Map();
      allEdges.forEach(function (e) {
        if (!cand.has(e.source) || !cand.has(e.target)) return;
        actLinks.push(e);
        actDeg.set(e.source, (actDeg.get(e.source) || 0) + 1);
        actDeg.set(e.target, (actDeg.get(e.target) || 0) + 1);
        if (!adj.has(e.source)) adj.set(e.source, []);
        if (!adj.has(e.target)) adj.set(e.target, []);
        adj.get(e.source).push(e.target);
        adj.get(e.target).push(e.source);
      });

      const hiddenLeaf = new Set();
      const parentHidden = new Map();
      if (state.collapse) {
        actDeg.forEach(function (d, id) {
          if (d !== 1) return;
          const nb = adj.get(id);
          if (!nb || nb.length !== 1) return;
          const p = nb[0];
          if ((actDeg.get(p) || 0) <= 1) return;
          if (state.expanded.has(p)) return;
          hiddenLeaf.add(id);
          parentHidden.set(p, (parentHidden.get(p) || 0) + 1);
        });
      }

      const rendered = [];
      const renderedIds = new Set();
      let hiddenIso = 0;
      master.forEach(function (n) {
        if (!cand.has(n.id)) return;
        if ((actDeg.get(n.id) || 0) === 0) { hiddenIso += 1; return; }
        if (hiddenLeaf.has(n.id)) return;
        const hc = parentHidden.get(n.id) || 0;
        n._collapsed = hc;
        n.dispName = hc ? n.baseName + " +" + hc : n.baseName;
        rendered.push(n);
        renderedIds.add(n.id);
      });

      const renderedLinks = [];
      actLinks.forEach(function (e) {
        if (renderedIds.has(e.source) && renderedIds.has(e.target)) {
          renderedLinks.push({ source: e.source, target: e.target, predicate: e.predicate });
        }
      });

      state.rendered = rendered;
      state.renderedLinks = renderedLinks;
      state.hiddenLeafCount = hiddenLeaf.size;
      state.hiddenIso = hiddenIso;

      const my = ++viewSeq;
      if (rendered.length > MAX_2D_NODES) {
        /* 安全兜底：2D 强制力导向，节点过多会卡死主线程，先提示用户收窄条件 */
        chart.clear();
        curOption = null;
        resetHover2D();
        const d0 = $("graphDetail");
        if (d0) {
          d0.textContent = "节点过多（" + rendered.length + " 个），2D 图最多显示约 " + MAX_2D_NODES +
            " 个：请关闭部分类型，或使用「核心视图」/「更多」调整阈值（全量请切到 3D 模式查看）。";
        }
        return;
      }
      const needThumb = rendered.filter(function (n) {
        return (n.type === "herb" || n.type === "plant") && n.thumb === undefined;
      });
      Promise.all(needThumb.map(function (n) {
        const hid = n.type === "herb" ? n.id : (plantHerb[n.id] || "");
        return herbThumb(hid).then(function (url) { n.thumb = url || ""; });
      })).then(function () {
        if (my !== viewSeq) return;
        paint();
      });

      function paint() {
        const degList = rendered.map(function (n) { return n.deg || 0; })
          .sort(function (a, b) { return b - a; });
        state.hubDeg = degList.length ? degList[Math.min(40, degList.length - 1)] : 0;

        const hubDeg = state.hubDeg;
        const nameCount = Object.create(null);
        rendered.forEach(function (n) {
          const k = n.dispName || n.name;
          nameCount[k] = (nameCount[k] || 0) + 1;
        });
        const data = rendered.map(function (n) {
          const color = FULL_COLOR[n.type] || "#8fa3b8";
          const isCore = n.type === "herb" || n.type === "formula";
          const thumb = n.thumb || "";
          const nm = n.dispName || n.name;
          const dupName = (nameCount[nm] || 0) > 1
            ? nm + "（" + (((TYPE_META[n.type] || {}).label) || n.type || "节点") + "）"
            : nm;
          return {
            id: n.id,
            name: dupName,
            symbol: thumb ? ("image://" + thumb) : "circle",
            symbolSize: thumb
              ? (isCore ? Math.max(14, Math.min(22, 11 + (n.deg || 0) * 0.22)) : 12)
              : (isCore ? Math.max(7, Math.min(22, 5 + (n.deg || 0) * 0.35))
                : Math.max(5, Math.min(12, 4 + (n.deg || 0) * 0.2))),
            itemStyle: { color: color, borderColor: "#fff", borderWidth: 1.5 },
            label: {
              show: (n.deg || 0) >= hubDeg,
              position: "bottom",
              fontSize: 10,
              color: "#3a3a3a",
            },
            category: cats.indexOf(n.type),
            _type: n.type,
          };
        });

        const links = renderedLinks.map(function (e) {
          return {
            source: e.source,
            target: e.target,
            value: PRED_LABEL[e.predicate] || e.predicate,
            predColor: PRED_COLOR[e.predicate] || "#9db7d3",
            lineStyle: { color: "#b9c7d8", opacity: 0.3, width: 0.7 },
          };
        });

        const option = {
          backgroundColor: "#f2f5f2",
          tooltip: {
            confine: true,
            backgroundColor: "rgba(255,255,255,0.96)",
            borderColor: "#e2d8cc",
            textStyle: { color: "#444", fontSize: 13 },
            formatter: function (p) {
              if (p.dataType === "node") {
                const m = TYPE_META[p.data._type] || { label: p.data._type };
                return "<b>" + esc(p.data.name) + "</b> · " + esc(m.label);
              }
              return "";
            },
          },
          series: [{
            type: "graph",
            layout: "force",
            roam: true,
            draggable: true,
            zoom: 1,
            categories: cats.map(function (t) { return { name: (TYPE_META[t] || { label: t }).label }; }),
            data: data,
            links: links,
            force: { repulsion: 1200, edgeLength: [140, 260], gravity: 0.04, friction: 0.6, layoutAnimation: false },
            lineStyle: { width: 0.7, curveness: 0, opacity: 0.3 },
            emphasis: { focus: "none", scale: false },
            labelLayout: { hideOverlap: true },
            edgeSymbol: ["none", "none"],
            edgeSymbolSize: [3, 6],
            edgeLabel: { show: false },
          }],
        };
        chart.setOption(option, true);
        freezeLayout2D(chart, option);
        curOption = option;
        resetHover2D();

        const detail = $("graphDetail");
        if (detail) {
          detail.textContent = "全库 2D 图谱：显示 " + rendered.length + " 个节点 / " +
            renderedLinks.length + " 条关系" +
            (state.threshold ? "（药材/方剂 CONTAINS ≥ " + state.threshold + "）" : "") +
            (state.hiddenLeafCount ? "（已折叠 " + state.hiddenLeafCount + " 个叶子节点）" : "") +
            (state.hiddenIso ? "（隐藏 " + state.hiddenIso + " 个孤立节点）" : "") +
            
            " · 点击节点查看详情 · 双击以它为中心";
        }
      }
    }

    function renderBar() {
      let h = '<div class="kg-fbar-row"><span class="kg-fbar-label">显示类型</span>';
      ALL_TYPES.forEach(function (t) {
        const m = TYPE_META[t] || { label: t, color: "#999" };
        h += '<button type="button" class="kg-filter-chip"' +
          (state.types.has(t) ? ' data-on="1"' : "") +
          ' style="--tc:' + (m.color || "#999") + '"' +
          ' data-type="' + t + '"><i style="background:' + m.color + '"></i>' +
          esc(m.label) + "<em>" + (typeCount[t] || 0) + "</em></button>";
      });
      h += '</div><div class="kg-fbar-row"><span class="kg-fbar-label">展开范围</span>' +
        '<div class="kg-seg">';
      THRESH_STEPS.forEach(function (st) {
        const on = state.threshold === st;
        h += '<button type="button" class="kg-seg-btn' + (on ? " active" : "") +
          '" data-thr="' + st + '" title="药材/方剂 CONTAINS 关联数 ≥ ' + st + '">' +
          (st === CORE_MIN ? "核心" : "≥" + st) + "</button>";
      });
      h += '</div>' +
        '<label class="kg-switch"><input type="checkbox"' +
        (state.collapse ? " checked" : "") +
        '><span class="kg-switch-track"></span><span class="kg-switch-text">折叠叶子</span></label>' +
        '</div>';
      bar.innerHTML = h;
    }

    bar.addEventListener("click", function (ev) {
      const chip = ev.target.closest ? ev.target.closest(".kg-filter-chip") : null;
      if (chip) {
        const t = chip.dataset.type;
        if (state.types.has(t)) state.types.delete(t); else state.types.add(t);
        renderBar();
        buildView();
        return;
      }
      const seg = ev.target.closest ? ev.target.closest(".kg-seg-btn") : null;
      if (!seg) return;
      const st = Number(seg.dataset.thr);
      if (st === CORE_MIN) {
        state.types = new Set(CORE_TYPES);
        state.collapse = true;
        state.threshold = CORE_MIN;
      } else if (st) {
        state.threshold = st;
      }
      state.expanded.clear();
      renderBar();
      buildView();
    });
    bar.addEventListener("change", function (ev) {
      if (ev.target && ev.target.type === "checkbox") {
        state.collapse = ev.target.checked;
        state.expanded.clear();
        buildView();
      }
    });

    chart.on("click", function (p) {
      if (p.dataType !== "node") return;
      showFloatCard(p.data.id, p.data.name, p.data._type, slot);
    });
    chart.on("dblclick", function (p) {
      if (p.dataType !== "node") return;
      if (p.data.id) { exitFull(); focusNode(p.data.id); }
    });

    renderBar();
    buildView();
  }

  /* 3D 全库图：three.js + 3d-force-graph（本地 vendor 文件） */
  /* ---------- 全库 3D 图谱：类型筛选 + 叶子折叠 + 悬停高亮 ---------- */
  function enterFull3D(slot, nodes, edges) {
    const ALL_TYPES = ["herb", "formula", "symptom", "efficacy", "plant", "part", "season"];
    const CORE_TYPES = ["herb", "formula"];

    const ids = new Set();
    nodes.forEach(function (n) { ids.add(n.id); });

    const deg = {};
    const allEdges = [];
    edges.forEach(function (e) {
      if (!ids.has(e.subject) || !ids.has(e.object)) return;
      allEdges.push({ source: e.subject, target: e.object, predicate: e.predicate });
      deg[e.subject] = (deg[e.subject] || 0) + 1;
      deg[e.object] = (deg[e.object] || 0) + 1;
    });

    const typeCount = {};
    const master = [];
    const masterById = new Map();
    nodes.forEach(function (n) {
      typeCount[n.type] = (typeCount[n.type] || 0) + 1;
      if (!deg[n.id]) return;              // 没有任何连线的节点不显示
      const meta = nodeMeta.get(n.id) || {};
      const nm = meta.name || n.name || n.id;
      const val = 1.2 + Math.min(4.5, deg[n.id] * 0.12);
      const obj = {
        id: n.id,
        name: nm,
        baseName: nm,
        dispName: nm,
        type: n.type,
        deg: deg[n.id],
        val: val,
        r: Math.cbrt(val) * 4,
      };
      master.push(obj);
      masterById.set(n.id, obj);
    });

    /* 全量邻接（给节点信息面板用），此时 allEdges 的 source/target 还是 id */
    const fullAdj = new Map();
    allEdges.forEach(function (e) {
      if (!fullAdj.has(e.source)) fullAdj.set(e.source, []);
      if (!fullAdj.has(e.target)) fullAdj.set(e.target, []);
      fullAdj.get(e.source).push({ peer: e.target, predicate: e.predicate });
      fullAdj.get(e.target).push({ peer: e.source, predicate: e.predicate });
    });

    /* 核心度：药材↔方剂 的 CONTAINS 关联数（用来筛出“核心骨架”） */
    const coreDeg = Object.create(null);
    allEdges.forEach(function (e) {
      if (e.predicate !== "CONTAINS") return;
      const a = masterById.get(e.source);
      const b = masterById.get(e.target);
      if (!a || !b) return;
      if ((a.type === "herb" && b.type === "formula") || (a.type === "formula" && b.type === "herb")) {
        coreDeg[e.source] = (coreDeg[e.source] || 0) + 1;
        coreDeg[e.target] = (coreDeg[e.target] || 0) + 1;
      }
    });

    const CORE_MIN = 8;

    const state = {
      types: new Set(CORE_TYPES),
      collapse: true,
      expanded: new Set(),
      threshold: CORE_MIN,
      hovered: null,
      selected: null,
      query: "",
      lastClick: null,
      hubDeg: 0,
      rendered: [],
      renderedLinks: [],
      adj: new Map(),
      hiddenLeaves: new Set(),
      hiddenLeafCount: 0,
      hiddenIso: 0,
    };

    /* 布局缓存：上次位置直接沿用，避免每次进入都重新随机 */
    try {
      const raw = localStorage.getItem(LAYOUT_KEY);
      if (raw) {
        const cache = JSON.parse(raw) || {};
        master.forEach(function (n) {
          const p = cache[n.id];
          if (p && p.length === 3) { n.x = p[0]; n.y = p[1]; n.z = p[2]; }
        });
      }
    } catch (e) { /* ignore */ }

    slot.innerHTML = "";
    const box = document.createElement("div");
    box.className = "kg-3d";
    slot.appendChild(box);

    const Graph = window.ForceGraph3D()(box);

    /* 注意：3d-force-graph 初始化时会清空容器，工具条要放在它之后 */
    const bar = document.createElement("div");
    bar.className = "kg-filter-bar";
    box.appendChild(bar);

    Graph
      .backgroundColor("#07131f")
      .width(box.clientWidth || 1100)
      .height(box.clientHeight || 620)
      .nodeId("id")
      .nodeLabel(function (n) {
        const m = TYPE_META[n.type] || { label: n.type };
        let extra = "";
        if (n._collapsed) extra = " · 已折叠 " + n._collapsed + " 个关联节点，点击展开";
        return "<b>" + esc(n.dispName || n.name) + "</b> · " + esc(m.label) + extra;
      })
      .nodeVal(function (n) { return n.val; })
      .nodeColor(function (n) { return FULL_COLOR[n.type] || "#8fa3b8"; })
      .nodeOpacity(0.92)
      .nodeResolution(5)
      .linkColor(function (l) { return PRED_COLOR[l.predicate] || "rgba(120,170,220,0.30)"; })
      .linkOpacity(0.1)
      .linkWidth(0.25)
      .d3VelocityDecay(0.35)
      .warmupTicks(20)
      .cooldownTicks(80)
      .onEngineStop(function () { fitCamera(); })
      .onNodeHover(function (n) {
        if (n === state.hovered) return;
        state.hovered = n;
        applyHighlight();
      })
      .onNodeClick(function (n) {
        /* 双击 = 以该节点为中心展开关系图 */
        const now = Date.now();
        const lc = state.lastClick;
        if (lc && lc.id === n.id && now - lc.t < 380) {
          state.lastClick = null;
          exitFull();
          focusNode(n.id);
          return;
        }
        state.lastClick = { id: n.id, t: now };
        selectNode(n);
      });

    function fitCamera() {
      try {
        if (!state.rendered.length) return;
        let sx = 0, sy = 0, sz = 0, cnt = 0;
        state.rendered.forEach(function (n) {
          if (n.x !== undefined) { sx += n.x; sy += n.y; sz += n.z; cnt += 1; }
        });
        if (!cnt) return;
        const cx = sx / cnt, cy = sy / cnt, cz = sz / cnt;
        let rs = 0;
        state.rendered.forEach(function (n) {
          if (n.x !== undefined) rs += Math.hypot(n.x - cx, n.y - cy, n.z - cz);
        });
        const r = rs / cnt;
        Graph.cameraPosition(
          { x: cx, y: cy, z: cz + Math.max(220, r * 3.2) },
          { x: cx, y: cy, z: cz },
          0
        );
        saveLayoutCache();
      } catch (e) { /* ignore */ }
    }

    function saveLayoutCache() {
      try {
        const cache = {};
        state.rendered.forEach(function (n) {
          if (n.x !== undefined) cache[n.id] = [Math.round(n.x), Math.round(n.y), Math.round(n.z)];
        });
        let old = {};
        try { old = JSON.parse(localStorage.getItem(LAYOUT_KEY) || "{}") || {}; } catch (e) { old = {}; }
        Object.keys(old).forEach(function (k) { if (!cache[k]) cache[k] = old[k]; });
        localStorage.setItem(LAYOUT_KEY, JSON.stringify(cache));
      } catch (e) { /* ignore */ }
    }

    function applyHighlight() {
      const hov = state.hovered || state.selected;
      const lit = new Set();
      if (hov) {
        lit.add(hov.id);
        (state.adj.get(hov.id) || []).forEach(function (x) { lit.add(x); });
      }
      state.rendered.forEach(function (n) {
        const obj = n.__threeObj;
        if (!obj || !obj.material) return;
        const mat = obj.material;
        if (mat.__baseOp === undefined) mat.__baseOp = mat.opacity;
        mat.transparent = true;
        mat.opacity = (!hov || lit.has(n.id)) ? mat.__baseOp : 0.07;
      });
      state.renderedLinks.forEach(function (l) {
        const line = l.__lineObj;
        if (!line || !line.material) return;
        const mat = line.material;
        if (mat.__baseOp === undefined) mat.__baseOp = mat.opacity;
        const s = (l.source && l.source.id !== undefined) ? l.source.id : l.source;
        const t = (l.target && l.target.id !== undefined) ? l.target.id : l.target;
        const on = !hov || s === hov.id || t === hov.id;
        mat.transparent = true;
        mat.opacity = on ? Math.max(mat.__baseOp, 0.5) : 0.02;
      });
    }

    function buildView() {
      const cand = new Set();
      master.forEach(function (n) {
        if (!state.types.has(n.type)) return;
        if (state.threshold > 0 &&
            (n.type === "herb" || n.type === "formula") &&
            (coreDeg[n.id] || 0) < state.threshold) return;
        cand.add(n.id);
      });

      const sidOf = function (v) { return (v && v.id !== undefined) ? v.id : v; };

      const actLinks = [];
      const actDeg = new Map();
      const adj = new Map();
      allEdges.forEach(function (e) {
        const s = sidOf(e.source);
        const t = sidOf(e.target);
        if (!cand.has(s) || !cand.has(t)) return;
        actLinks.push(e);
        actDeg.set(s, (actDeg.get(s) || 0) + 1);
        actDeg.set(t, (actDeg.get(t) || 0) + 1);
        if (!adj.has(s)) adj.set(s, []);
        if (!adj.has(t)) adj.set(t, []);
        adj.get(s).push(t);
        adj.get(t).push(s);
      });

      const hiddenLeaf = new Set();
      const parentHidden = new Map();
      if (state.collapse) {
        actDeg.forEach(function (d, id) {
          if (d !== 1) return;
          const nb = adj.get(id);
          if (!nb || nb.length !== 1) return;
          const p = nb[0];
          if ((actDeg.get(p) || 0) <= 1) return;
          if (state.expanded.has(p)) return;
          hiddenLeaf.add(id);
          parentHidden.set(p, (parentHidden.get(p) || 0) + 1);
        });
      }

      const rendered = [];
      const renderedIds = new Set();
      let hiddenIso = 0;
      master.forEach(function (n) {
        if (!cand.has(n.id)) return;
        if ((actDeg.get(n.id) || 0) === 0) { hiddenIso += 1; return; }
        if (hiddenLeaf.has(n.id)) return;
        const hc = parentHidden.get(n.id) || 0;
        n._collapsed = hc;
        n.dispName = hc ? n.baseName + " +" + hc : n.baseName;
        rendered.push(n);
        renderedIds.add(n.id);
      });

      const renderedLinks = [];
      actLinks.forEach(function (e) {
        const s = sidOf(e.source);
        const t = sidOf(e.target);
        if (renderedIds.has(s) && renderedIds.has(t)) {
          renderedLinks.push({ source: s, target: t, predicate: e.predicate });
        }
      });

      state.rendered = rendered;
      state.renderedLinks = renderedLinks;
      disambiguateNames(rendered);
      state.adj = adj;
      state.hiddenLeafCount = hiddenLeaf.size;
      state.hiddenLeaves = hiddenLeaf;
      state.hiddenIso = hiddenIso;
      state.hovered = null;
      if (state.selected && rendered.indexOf(state.selected) < 0) {
        state.selected = null;
        showPanel(null);
      }

      /* 枢纽阈值：标签只优先给高连接节点显示（前 ~70 名） */
      const degList = rendered.map(function (n) { return n.deg || 0; })
        .sort(function (a, b) { return b - a; });
      state.hubDeg = degList.length ? degList[Math.min(70, degList.length - 1)] : 0;

      Graph.graphData({ nodes: rendered, links: renderedLinks });
    }

    function updateDetail() {
      const detail = $("graphDetail");
      if (!detail) return;
      detail.textContent = "全库 3D 图谱：显示 " + state.rendered.length + " 个节点 / " +
        state.renderedLinks.length + " 条关系" +
        (state.threshold ? "（核心：药材/方剂 CONTAINS ≥ " + state.threshold + "）" : "") +
        (state.hiddenLeafCount ? "（已折叠 " + state.hiddenLeafCount + " 个叶子节点）" : "") +
        (state.hiddenIso ? "（隐藏 " + state.hiddenIso + " 个孤立节点）" : "") +
        " · 悬停高亮邻域 · 点击节点查看关系图";
    }

    /* ---------- 节点信息面板 + 定位 ---------- */
    const panel = document.createElement("div");
    panel.className = "kg-node-panel hidden";
    box.appendChild(panel);

    function flyToNode(n, dur) {
      try {
        if (!n || n.x === undefined) return;
        const dist = 200 + (n.r || 4) * 16;
        Graph.cameraPosition(
          { x: n.x + dist * 0.5, y: n.y + dist * 0.35, z: n.z + dist },
          { x: n.x, y: n.y, z: n.z },
          dur || 600
        );
      } catch (e) { /* ignore */ }
    }

    function showPanel(n) {
      if (!n) { panel.classList.add("hidden"); panel.innerHTML = ""; return; }
      const m = TYPE_META[n.type] || { label: n.type };
      const nb = fullAdj.get(n.id) || [];
      let list = "";
      for (let i = 0; i < nb.length && i < 12; i++) {
        const peer = masterById.get(nb[i].peer);
        const pm = peer ? (TYPE_META[peer.type] || {}) : {};
        list += '<button type="button" class="kg-nb" data-id="' + esc(nb[i].peer) + '">' +
          '<i style="background:' + (pm.color || "#888") + '"></i>' +
          esc(peer ? peer.name : nb[i].peer) +
          "<em>" + esc(PRED_LABEL[nb[i].predicate] || nb[i].predicate) + "</em></button>";
      }
      if (nb.length > 12) list += '<span class="kg-nb-more">… 还有 ' + (nb.length - 12) + " 个</span>";
      panel.innerHTML =
        '<div class="kg-panel-head">' +
        '<i style="background:' + (m.color || "#999") + '"></i>' +
        "<b>" + esc(n.dispName || n.name) + "</b><em>" + esc(m.label) + "</em>" +
        "</div>" +
        '<div class="kg-panel-sub">共 ' + nb.length + " 个关联关系" +
        (n._collapsed ? " · 已折叠 " + n._collapsed + " 个节点" : "") + "</div>" +
        '<div class="kg-panel-list">' + (list || '<span class="kg-nb-more">暂无关联</span>') + "</div>" +
        '<div class="kg-panel-actions">' +
        '<button type="button" class="kg-panel-btn" data-pact="focus">查看关系图</button>' +
        ((n.type === "herb" || n.type === "formula")
          ? '<button type="button" class="kg-panel-btn" data-pact="card">查看知识卡片</button>' : "") +
        (n._collapsed ? '<button type="button" class="kg-panel-btn" data-pact="expand">展开折叠节点</button>' : "") +
        "</div>";
      panel.classList.remove("hidden");
    }

    function selectNode(n) {
      state.selected = n;
      state.hovered = null;
      showPanel(n);
      applyHighlight();
      flyToNode(n, 600);
    }

    panel.addEventListener("click", function (ev) {
      const nbBtn = ev.target.closest ? ev.target.closest(".kg-nb") : null;
      if (nbBtn) {
        const peer = masterById.get(nbBtn.dataset.id);
        if (peer && state.rendered.indexOf(peer) >= 0) selectNode(peer);
        return;
      }
      const act = ev.target.closest ? ev.target.closest(".kg-panel-btn") : null;
      if (!act || !state.selected) return;
      const n = state.selected;
      if (act.dataset.pact === "focus") {
        exitFull();
        focusNode(n.id);
      } else if (act.dataset.pact === "card") {
        if (n.type === "herb" && typeof window.openHerb === "function") window.openHerb(n.id);
        else if (n.type === "formula" && typeof window.openFormula === "function") window.openFormula(n.id);
      } else if (act.dataset.pact === "expand") {
        state.expanded.add(n.id);
        buildView();
        updateDetail();
        showPanel(state.selected);
      }
    });

    function locateNode(id) {
      const target = masterById.get(id);
      if (!target) return;
      if (!state.types.has(target.type)) state.types.add(target.type);
      buildView();
      if (state.rendered.indexOf(target) < 0) {
        const ab = state.adj.get(id) || [];
        if (ab.length) { state.expanded.add(ab[0]); buildView(); }
      }
      renderBar();
      updateDetail();
      if (state.rendered.indexOf(target) >= 0) selectNode(target);
    }

    function doFind() {
      const q = (state.query || "").trim();
      if (!q) return;
      kgGet("/kg/nodes?q=" + encodeURIComponent(q) + "&size=8").then(function (d) {
        const items = d.items || [];
        if (!items.length) { flashBar("未找到「" + q + "」"); return; }
        let pick = null;
        for (let i = 0; i < items.length; i++) {
          if (items[i].name === q) { pick = items[i]; break; }
        }
        if (!pick) pick = items[0];
        locateNode(pick.id);
      }).catch(function (e) { flashBar("搜索失败：" + e.message); });
    }

    function flashBar(msg) {
      const tip = document.createElement("div");
      tip.className = "kg-filter-tip";
      tip.textContent = msg;
      box.appendChild(tip);
      setTimeout(function () { if (tip.parentNode) tip.parentNode.removeChild(tip); }, 2200);
    }

    function renderBar() {
      let h = '<div class="kg-fbar-row"><span class="kg-fbar-label">显示类型</span>';
      ALL_TYPES.forEach(function (t) {
        const m = TYPE_META[t] || { label: t, color: "#999" };
        h += '<button type="button" class="kg-filter-chip"' +
          (state.types.has(t) ? ' data-on="1"' : "") +
          ' style="--tc:' + (m.color || "#999") + '"' +
          ' data-type="' + t + '"><i style="background:' + m.color + '"></i>' +
          esc(m.label) + "<em>" + (typeCount[t] || 0) + "</em></button>";
      });
      h += '</div><div class="kg-fbar-row">' +
        '<input class="kg-filter-find" placeholder="全库定位：药名/方名…" value="' +
        esc(state.query || "") + '">' +
        '<button type="button" class="kg-filter-btn" data-act="find">定位</button>' +
        '<button type="button" class="kg-filter-btn" data-act="reset">重置视角</button>' +
        '<button type="button" class="kg-filter-btn" data-act="all">全部显示</button>' +
        '<button type="button" class="kg-filter-btn" data-act="core">核心视图</button>' +
        '<label class="kg-switch"><input type="checkbox"' +
        (state.collapse ? " checked" : "") +
        '><span class="kg-switch-track"></span><span class="kg-switch-text">折叠叶子</span></label>' +
        "</div>";
      bar.innerHTML = h;
    }

    bar.addEventListener("click", function (ev) {
      const chip = ev.target.closest ? ev.target.closest(".kg-filter-chip") : null;
      if (chip) {
        const t = chip.dataset.type;
        if (state.types.has(t)) state.types.delete(t); else state.types.add(t);
        renderBar();
        buildView();
        updateDetail();
        return;
      }
      const btn = ev.target.closest ? ev.target.closest(".kg-filter-btn") : null;
      if (btn) {
        const act = btn.dataset.act;
        if (act === "find") { doFind(); return; }
        if (act === "reset") {
          state.selected = null;
          showPanel(null);
          applyHighlight();
          fitCamera();
          return;
        }
        if (act === "core") {
          state.types = new Set(CORE_TYPES);
          state.collapse = true;
          state.threshold = CORE_MIN;
        } else {
          ALL_TYPES.forEach(function (t) { state.types.add(t); });
          state.collapse = false;
          state.threshold = 0;
        }
        state.expanded.clear();
        state.selected = null;
        showPanel(null);
        renderBar();
        buildView();
        updateDetail();
      }
    });
    bar.addEventListener("input", function (ev) {
      if (ev.target && ev.target.classList && ev.target.classList.contains("kg-filter-find")) {
        state.query = ev.target.value;
      }
    });
    bar.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" && ev.target &&
          ev.target.classList && ev.target.classList.contains("kg-filter-find")) {
        ev.preventDefault();
        state.query = ev.target.value;
        doFind();
      }
    });
    bar.addEventListener("change", function (ev) {
      if (ev.target && ev.target.type === "checkbox") {
        state.collapse = ev.target.checked;
        state.expanded.clear();
        buildView();
        updateDetail();
      }
    });

    try {
      Graph.d3Force("charge").strength(-28);
      Graph.d3Force("link").distance(26);
    } catch (e) { /* 忽略力参数设置失败 */ }

    full = { graph: Graph };
    attachNodeLabels(Graph, box, function () { return state.rendered; }, {
      maxLabels: 140,
      lod: function (n, sr) {
        if (state.hovered === n || state.selected === n) return true;
        if ((n.deg || 0) >= state.hubDeg) return true;
        return sr >= 9;
      },
      priority: function (n) { return n.deg || 0; },
    });

    renderBar();
    buildView();
    updateDetail();
    setTimeout(function () { try { fitCamera(); } catch (e) { /* ignore */ } }, 1800);
  }

  /* 兜底：2D Canvas 全库图（无 WebGL 库时使用） */
  function enterFull2D(slot, nodes, edges) {
    const canvas = document.createElement("canvas");
    canvas.className = "kg-full-canvas";
    canvas.width = (slot.clientWidth || 1100) * (window.devicePixelRatio || 1);
    canvas.height = 620 * (window.devicePixelRatio || 1);
    canvas.style.width = "100%";
    canvas.style.height = "620px";

    (function () {
      const idx = new Map();
      nodes.forEach(function (n, i) { idx.set(n.id, i); });
      const pos = layoutFull(nodes, edges, idx);
      const edgeIdx = [];
      edges.forEach(function (e) {
        const a = idx.get(e.subject);
        const b = idx.get(e.object);
        if (a !== undefined && b !== undefined) edgeIdx.push(a, b);
      });
      const deg = new Uint16Array(nodes.length);
      for (let i = 0; i < edgeIdx.length; i += 2) {
        deg[edgeIdx[i]] += 1;
        deg[edgeIdx[i + 1]] += 1;
      }
      slot.innerHTML = "";
      slot.appendChild(canvas);
      full = {
        nodes: nodes,
        edges: edges,
        edgeIdx: edgeIdx,
        deg: deg,
        pos: pos,
        canvas: canvas,
        ctx: canvas.getContext("2d"),
        dpr: window.devicePixelRatio || 1,
        k: 1,
        ox: 0,
        oy: 0,
        hover: null,
      };
      fitFull();
      drawFull();
      bindFullEvents(canvas);
      const detail = $("graphDetail");
      if (detail) {
        detail.textContent = "全库图谱：" + nodes.length + " 个节点 / " +
          edges.length + " 条关系 · 滚轮缩放 · 拖拽平移 · 悬停查看名称";
      }
    })();
  }

  function bindFullEvents(canvas) {
    let dragStart = null;

    canvas.addEventListener("wheel", function (e) {
      if (!full) return;
      e.preventDefault();
      const rect = canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      const k2 = Math.min(12, Math.max(0.15, full.k * (e.deltaY < 0 ? 1.15 : 1 / 1.15)));
      const wx = (mx - full.ox) / full.k;
      const wy = (my - full.oy) / full.k;
      full.k = k2;
      full.ox = mx - wx * k2;
      full.oy = my - wy * k2;
      drawFull();
    }, { passive: false });

    canvas.addEventListener("mousedown", function (e) {
      if (e.button !== 0 || !full) return;
      dragStart = { sx: e.clientX, sy: e.clientY, ox: full.ox, oy: full.oy, moved: false };
    });

    window.addEventListener("mousemove", function (e) {
      if (!full) return;
      const rect = canvas.getBoundingClientRect();
      if (dragStart) {
        const dx = e.clientX - dragStart.sx;
        const dy = e.clientY - dragStart.sy;
        if (!dragStart.moved && Math.abs(dx) < 4 && Math.abs(dy) < 4) return;
        dragStart.moved = true;
        full.ox = dragStart.ox + dx;
        full.oy = dragStart.oy + dy;
        drawFull();
        return;
      }
      if (e.target !== canvas) { if (full.hover !== null) { full.hover = null; drawFull(); } return; }
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      const wx = (mx - full.ox) / full.k;
      const wy = (my - full.oy) / full.k;
      const pick = 10 / full.k;
      let best = null;
      let bestD = pick * pick;
      for (let i = 0; i < full.nodes.length; i++) {
        const dx = full.pos[2 * i] - wx;
        const dy = full.pos[2 * i + 1] - wy;
        const d2 = dx * dx + dy * dy;
        if (d2 < bestD) { bestD = d2; best = i; }
      }
      if (best !== full.hover) { full.hover = best; drawFull(); }
    });

    window.addEventListener("mouseup", function () {
      if (dragStart && dragStart.moved) {
        setTimeout(function () { dragMoved = false; }, 0);
      }
      dragStart = null;
    });

    canvas.addEventListener("click", function (e) {
      if (!full) return;
      const rect = canvas.getBoundingClientRect();
      const wx = (e.clientX - rect.left - full.ox) / full.k;
      const wy = (e.clientY - rect.top - full.oy) / full.k;
      const pick = 10 / full.k;
      let best = null;
      let bestD = pick * pick;
      for (let i = 0; i < full.nodes.length; i++) {
        const dx = full.pos[2 * i] - wx;
        const dy = full.pos[2 * i + 1] - wy;
        const d2 = dx * dx + dy * dy;
        if (d2 < bestD) { bestD = d2; best = i; }
      }
      if (best !== null) {
        const id = full.nodes[best].id;
        exitFull();
        focusNode(id);
      }
    });
  }

  /* ---------- 启动 ---------- */
  function start() {
    init();
  }
  const graphTab = document.querySelector('.tab[data-tab="graph"]');
  if (graphTab) graphTab.addEventListener("click", start);
  if (document.getElementById("tab-graph")) start();

  /* 对外接口：知识卡片页右侧 3D 图谱 */
  window.SN_KG = {
    renderInto: function (el, nodeId, opts) { if (opts && opts.keep) navigateCardGraph(el, nodeId); else openCardGraph(el, nodeId); },
    dispose: function () {
      cardSeq += 1; stopCardGraph(); cardHistory = [];
      cardCurrentId = null; cardNodeId = null;
      cardMode = "lite"; cardView = null; cardTypeHidden.clear();
      cardHubCache.clear(); closeKgList();
      renderCardLegend(null); updateCardBackUI();
    },
  };
})();
