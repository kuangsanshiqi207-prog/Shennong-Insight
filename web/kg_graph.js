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
    herb: { label: "药材", color: "#2e9e5b" },
    formula: { label: "方剂", color: "#e87722" },
    symptom: { label: "症状", color: "#d64545" },
    efficacy: { label: "功效", color: "#7b61c9" },
    plant: { label: "植物", color: "#2b8a8a" },
    part: { label: "部位", color: "#b07d3a" },
    season: { label: "季节", color: "#8a8f98" },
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

  /** id -> {type, name} */
  const nodeMeta = new Map();

  let inited = false;
  let seq = 0;
  let view = { k: 1, x: 0, y: 0 };
  let vbSize = { w: 1200, h: 940 };

  function $(id) { return document.getElementById(id); }

  function esc(s) {
    return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function headers() {
    const t = localStorage.getItem("sn_token") || "";
    return t ? { Authorization: "Bearer " + t } : {};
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
    if (input) {
      input.addEventListener("keydown", function (e) {
        if (e.key === "Enter") { e.preventDefault(); doSearch(); }
      });
    }

    document.querySelectorAll(".kg-example").forEach(function (el) {
      el.addEventListener("click", function () { focusNode(el.dataset.id); });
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

  function focusNode(id) {
    const my = ++seq;
    const slot = $("graphCanvas");
    const detail = $("graphDetail");
    if (!slot) return;
    if (fullMode) exitFull();
    stopEgoGraph();
    slot.innerHTML = '<p class="muted">正在加载节点…</p>';

    kgGet("/kg/nodes/" + encodeURIComponent(id) + "/neighbors").then(function (nb) {
      if (my !== seq) return;
      const center = nb.node || { id: id };
      if (center.id) nodeMeta.set(id, metaOf(center));

      const nodes = new Map([[id, 0]]);
      const edgeMap = new Map();
      const names = new Map();
      (names.set(id, nodeMeta.get(id) ? nodeMeta.get(id).name : id), null);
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
        if (my !== seq || !expandable()) return Promise.resolve();
        const next = [];
        const runOne = function (i) {
          if (i >= frontier.length) return Promise.resolve();
          if (nodes.size >= MAX_NODES) return Promise.resolve();
          const pid = frontier[i];
          return kgGet("/kg/nodes/" + encodeURIComponent(pid) + "/neighbors")
            .then(function (nb2) {
              if (my !== seq) return null;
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
        if (my !== seq) return;
        const ids = Array.from(nodes.keys());
        return ensureMeta(ids, names).then(function () {
          if (my !== seq) return;
          if (typeof window.ForceGraph3D === "function") {
            drawEgo3D(center, nodes, Array.from(edgeMap.values()));
          } else {
            draw(center, nodes, Array.from(edgeMap.values()));
          }
        });
      });
    }).catch(function (e) {
      if (my === seq && slot) slot.innerHTML = '<p class="muted">加载失败：' + esc(e.message) + '</p>';
    });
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
  function attachNodeLabels(Graph, box, nodes) {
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
          items.sort(function (a, b) {
            return ((a.n.depth || 0) - (b.n.depth || 0)) * 1e6 + (a.d - b.d);
          });

          ctx.textBaseline = "middle";
          ctx.lineWidth = 3;
          ctx.strokeStyle = "rgba(4, 14, 26, 0.9)";
          ctx.fillStyle = "#dcebf8";

          const cell = 88;
          const used = new Set();
          let drawn = 0;

          for (let i = 0; i < items.length && drawn < 420; i++) {
            const it = items[i];
            ctx.font = (it.n.depth === 0
              ? "700 14px system-ui, 'Microsoft YaHei', PingFang SC, sans-serif"
              : "600 11px system-ui, 'Microsoft YaHei', PingFang SC, sans-serif");
            const raw = it.n.name || it.n.id || "";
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

  /* ---------- 3D 节点详情图（与全景图同款渲染） ---------- */
  function drawEgo3D(center, nodes, edges) {
    const slot = $("graphCanvas");
    if (!slot) return;
    stopEgoGraph();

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
      .height(620)
      .graphData({ nodes: gNodes, links: links })
      .nodeId("id")
      .nodeLabel(function (n) {
        const m = TYPE_META[n.type] || { label: n.type || "节点" };
        return "<b>" + esc(n.name) + "</b> · " + esc(m.label);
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
      .linkLabel(function (l) { return PRED_LABEL[l.predicate] || l.predicate; })
      .d3VelocityDecay(0.35)
      .warmupTicks(10)
      .cooldownTicks(120)
      .onNodeClick(function (n) { focusNode(n.id); })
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

    egoGraph = Graph;
    attachNodeLabels(Graph, box, gNodes);

    const detail = $("graphDetail");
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
    herb: "#5fd08a",
    formula: "#f2a33c",
    symptom: "#f4665c",
    efficacy: "#b18cf5",
    plant: "#4fd4d8",
    part: "#c9a06a",
    season: "#9fb0c4",
  };

  let fullMode = false;
  let full = null;
  let egoGraph = null;

  function stopEgoGraph() {
    if (egoGraph) {
      try { egoGraph.pauseAnimation(); } catch (e) { /* ignore */ }
      if (egoGraph.__stopLabels) { try { egoGraph.__stopLabels(); } catch (e) { /* ignore */ } }
      egoGraph = null;
    }
  }

  function exitFull() {
    fullMode = false;
    if (full && full.graph) {
      try { full.graph.pauseAnimation(); } catch (e) { /* ignore */ }
      if (full.graph.__stopLabels) { try { full.graph.__stopLabels(); } catch (e) { /* ignore */ } }
    }
    full = null;
    stopEgoGraph();
    const slot = $("graphCanvas");
    if (slot) slot.innerHTML = '<p class="muted">在上方搜索节点，或点击示例。</p>';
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

  function enterFull() {
    const slot = $("graphCanvas");
    if (!slot) return;
    stopEgoGraph();
    fullMode = true;
    slot.innerHTML = '<p class="muted">正在加载全库图谱…</p>';

    Promise.all([fetchAllPaged("/kg/nodes"), fetchAllPaged("/kg/triples")])
      .then(function (res) {
        if (!fullMode) return;
        if (typeof window.ForceGraph3D === "function") {
          enterFull3D(slot, res[0], res[1]);
        } else {
          enterFull2D(slot, res[0], res[1]);
        }
      })
      .catch(function (e) {
        if (!fullMode) return;
        slot.innerHTML = '<p class="muted">加载失败：' + esc(e.message) + '</p>';
      });
  }

  /* 3D 全库图：three.js + 3d-force-graph（本地 vendor 文件） */
  function enterFull3D(slot, nodes, edges) {
    const ids = new Set();
    nodes.forEach(function (n) { ids.add(n.id); });

    const deg = {};
    const links = [];
    edges.forEach(function (e) {
      if (!ids.has(e.subject) || !ids.has(e.object)) return;
      links.push({ source: e.subject, target: e.object, predicate: e.predicate });
      deg[e.subject] = (deg[e.subject] || 0) + 1;
      deg[e.object] = (deg[e.object] || 0) + 1;
    });

    let hiddenIsolated = 0;
    const gNodes = [];
    nodes.forEach(function (n) {
      if (!deg[n.id]) { hiddenIsolated += 1; return; }
      const meta = nodeMeta.get(n.id) || {};
      const val = 1.2 + Math.min(4.5, deg[n.id] * 0.12);
      gNodes.push({
        id: n.id,
        name: meta.name || n.name || n.id,
        type: n.type,
        deg: deg[n.id],
        val: val,
        r: Math.cbrt(val) * 4,
      });
    });

    slot.innerHTML = "";
    const box = document.createElement("div");
    box.className = "kg-3d";
    slot.appendChild(box);

    const Graph = window.ForceGraph3D()(box);
    Graph
      .backgroundColor("#07131f")
      .width(box.clientWidth || 1100)
      .height(620)
      .graphData({ nodes: gNodes, links: links })
      .nodeId("id")
      .nodeLabel(function (n) {
        const m = TYPE_META[n.type] || { label: n.type };
        return "<b>" + esc(n.name) + "</b> · " + esc(m.label);
      })
      .nodeVal(function (n) { return n.val; })
      .nodeColor(function (n) { return FULL_COLOR[n.type] || "#8fa3b8"; })
      .nodeOpacity(0.92)
      .nodeResolution(6)
      .linkColor(function () { return "rgba(120,170,220,0.30)"; })
      .linkOpacity(0.25)
      .linkWidth(0.35)
      .d3VelocityDecay(0.35)
      .warmupTicks(20)
      .cooldownTicks(80)
      .onEngineStop(function () {
        try {
          // 用度数>2 的核心节点算出中心与半径，直接把相机放到合适距离
          let sx = 0, sy = 0, sz = 0, cnt = 0;
          gNodes.forEach(function (n) {
            if ((n.deg || 0) > 2) { sx += n.x || 0; sy += n.y || 0; sz += n.z || 0; cnt += 1; }
          });
          if (cnt > 0) {
            const cxm = sx / cnt, cym = sy / cnt, czm = sz / cnt;
            let rs = 0;
            gNodes.forEach(function (n) {
              if ((n.deg || 0) > 2) {
                rs += Math.hypot((n.x || 0) - cxm, (n.y || 0) - cym, (n.z || 0) - czm);
              }
            });
            const r = rs / cnt;
            Graph.cameraPosition(
              { x: cxm, y: cym, z: czm + Math.max(300, r * 4) },
              { x: cxm, y: cym, z: czm },
              0
            );
          }
        } catch (e) { /* ignore */ }
      })
      .onNodeClick(function (n) {
        const id = n.id;
        exitFull();
        focusNode(id);
      });

    try {
      Graph.d3Force("charge").strength(-18);
      Graph.d3Force("link").distance(20);
    } catch (e) { /* 忽略力参数设置失败 */ }

    full = { graph: Graph };
    attachNodeLabels(Graph, box, gNodes);

    const detail = $("graphDetail");
    if (detail) {
      detail.textContent = "全库 3D 图谱：" + gNodes.length + " 个节点 / " +
        links.length + " 条关系" +
        (hiddenIsolated ? "（隐藏 " + hiddenIsolated + " 个无连线节点）" : "") +
        " · 左键拖动旋转 · 滚轮缩放 · 可拖动节点 · 点击节点查看关系图";
    }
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
})();
