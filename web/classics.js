(() => {
  const el = id => document.getElementById("book" + id);
  const node = (tag, text) => {
    const item = document.createElement(tag);
    item.textContent = text;
    return item;
  };
  let book = "", page = 0, query = "", version = 0;
  function highlight(target, text, terms) {
    let rest = text;
    while (rest) {
      let first = rest.length, match = "";
      for (const term of terms) {
        const i = rest.indexOf(term);
        if (i >= 0 && i < first) { first = i; match = term; }
      }
      target.append(rest.slice(0, first));
      if (!match) break;
      target.append(node("mark", match));
      rest = rest.slice(first + match.length);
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
    el("Status").textContent = "正在检索…";
    el("Pager").hidden = true;
    el("Hits").replaceChildren();
    try {
      const data = await apiGet("/classics?" + new URLSearchParams({book, q:query, page}));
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
})();
