(() => {
  const el = id => document.getElementById("book" + id);
  const node = (tag, text) => {
    const item = document.createElement(tag);
    item.textContent = text;
    return item;
  };
  const escRe = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  let book = "", page = 0, query = "", version = 0;

  /* 古籍实体高亮：药名/方名来自图谱节点接口（只读），点击打开对应知识卡片 */
  let entities = null;              // Map name -> {id, type}
  let entityNames = [];
  let entitiesPromise = null;
  function loadEntities() {
    if (entitiesPromise) return entitiesPromise;
    entitiesPromise = (async () => {
      const map = new Map();
      for (const type of ["herb", "formula"]) {
        let pageNo = 0;
        while (true) {
          const d = await envelopeGet("/kg/nodes?type=" + type + "&page=" + pageNo + "&size=200");
          const items = d.items || [];
          for (const it of items) {
            if (it && it.name && !map.has(it.name)) map.set(it.name, { id: it.id, type: it.type });
          }
          if (items.length < 200) break;
          pageNo += 1;
        }
      }
      entities = map;
      entityNames = [...map.keys()].sort((a, b) => b.length - a.length);
      return map;
    })().catch(() => { entities = new Map(); entityNames = []; return entities; });
    return entitiesPromise;
  }

  function highlight(target, text, terms) {
    const reTerms = terms.length
      ? new RegExp(terms.slice().sort((a, b) => b.length - a.length).map(escRe).join("|"), "g")
      : null;
    const reEnt = entityNames.length
      ? new RegExp(entityNames.map(escRe).join("|"), "g")
      : null;
    if (!reTerms && !reEnt) { target.append(text); return; }
    const nextMatch = (re, from) => {
      if (!re) return null;
      re.lastIndex = from;
      const m = re.exec(text);
      return m ? { index: m.index, text: m[0] } : null;
    };
    let pos = 0;
    while (pos < text.length) {
      const mt = nextMatch(reTerms, pos);
      const me = nextMatch(reEnt, pos);
      if (!mt && !me) { target.append(text.slice(pos)); break; }
      const next = Math.min(mt ? mt.index : Infinity, me ? me.index : Infinity);
      if (next > pos) target.append(text.slice(pos, next));
      let kind, name;
      if (mt && me && mt.index === me.index) {
        if (me.text.length >= mt.text.length) { kind = "entity"; name = me.text; }
        else { kind = "term"; name = mt.text; }
      } else if (me && me.index <= (mt ? mt.index : Infinity)) {
        kind = "entity"; name = me.text;
      } else {
        kind = "term"; name = mt.text;
      }
      if (kind === "entity" && entities && entities.has(name)) {
        const info = entities.get(name);
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "cls-entity" + (terms.includes(name) ? " cls-entity-hit" : "");
        btn.dataset.entity = name;
        btn.dataset.kind = info.type;
        btn.title = info.type === "herb" ? "查看药材知识卡片" : "查看方剂知识卡片";
        btn.textContent = name;
        target.append(btn);
      } else {
        target.append(node("mark", name));
      }
      pos = next + name.length;
    }
  }
  function renderHit(row, terms) {
    const card = document.createElement("article");
    const heading = document.createElement("h3");
    highlight(heading, "《" + row.title + "》 " + row.section, terms);
    card.append(heading, node("small", row.chunk_id));
    const body = document.createElement("p");
    const positions = terms.map(t => row.text.indexOf(t)).filter(i => i >= 0);
    const start = positions.length ? Math.max(0, Math.min(...positions) - 40) : 0;
    const preview = (start ? "…" : "") + row.text.slice(start, start + 180) +
      (start + 180 < row.text.length ? "…" : "");
    highlight(body, preview, terms);
    card.append(body);
    if (preview !== row.text) {
      const toggle = node("button", "展开完整片段");
      toggle.setAttribute("aria-expanded", "false");
      toggle.onclick = () => {
        const expand = toggle.getAttribute("aria-expanded") === "false";
        toggle.setAttribute("aria-expanded", String(expand));
        toggle.textContent = expand ? "收起" : "展开完整片段";
        body.replaceChildren();
        highlight(body, expand ? row.text : preview, terms);
      };
      card.append(toggle);
    }
    el("Hits").append(card);
  }
  async function load(reset = true) {
    if (reset) { page = 0; query = el("Query").value.trim(); }
    const current = ++version;
    el("Status").textContent = "正在翻阅古籍…";
    el("Pager").hidden = true;
    el("Hits").replaceChildren();
    try {
      const [data] = await Promise.all([
        apiGet("/classics?" + new URLSearchParams({book, q:query, page})),
        loadEntities(),
      ]);
      if (current !== version) return;
      el("Count").textContent = data.books.length + " 部古籍 · " +
        data.books.reduce((n,b) => n + b.count, 0).toLocaleString() + " 个片段";
      if (!el("Shelf").children.length) {
        for (const b of data.books) {
          const btn = document.createElement("button");
          btn.dataset.title = b.title;
          btn.append(node("strong", b.title), node("span", b.count + " 段"));
          btn.onclick = () => { book = book === b.title ? "" : b.title; load(); };
          el("Shelf").append(btn);
        }
      }
      for (const b of el("Shelf").children) b.setAttribute("aria-pressed", String(b.dataset.title === book));
      el("Reset").setAttribute("aria-pressed", String(!book));
      el("Status").textContent = (book || "全库") + " · " +
        (data.total ? data.total + " 个片段" : "未找到匹配片段，请缩短关键词或切换到全部古籍");
      const terms = query.split(/\s+/).filter(Boolean).sort((a,b) => b.length - a.length);
      data.items.forEach(row => renderHit(row, terms));
      const pages = Math.ceil(data.total / data.size);
      el("Pager").hidden = pages <= 1;
      el("Prev").disabled = !page;
      el("Next").disabled = page + 1 >= pages;
      el("Page").textContent = (page + 1) + " / " + pages;
    } catch {
      if (current === version) el("Status").textContent = "加载失败，请重新搜索。";
    }
  }
  el("Form").onsubmit = e => { e.preventDefault(); load(); };
  el("Query").onsearch = () => { if (!el("Query").value) load(); };
  el("Reset").onclick = () => { book = ""; load(); };
  for (const [key, delta] of [["Prev",-1],["Next",1]]) el(key).onclick = () => {
    page += delta; load(false); el("Form").scrollIntoView({block:"center"});
  };
  document.querySelector('[data-tab="classics"]').addEventListener("click", () => {
    if (!el("Shelf").children.length) load();
  });
  /* 点击文中的药名/方名 → 打开对应知识卡片页 */
  el("Hits").addEventListener("click", (e) => {
    const btn = e.target.closest && e.target.closest(".cls-entity");
    if (!btn || !entities) return;
    const info = entities.get(btn.dataset.entity);
    if (!info) return;
    if (info.type === "herb" && typeof window.openHerb === "function") window.openHerb(info.id);
    else if (info.type === "formula" && typeof window.openFormula === "function") window.openFormula(info.id);
  });
})();
