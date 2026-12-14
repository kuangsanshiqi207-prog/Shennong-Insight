(() => {
  const el = id => document.getElementById(id);
  const node = (tag, value) => {
    const n = document.createElement(tag);
    n.textContent = value;
    return n;
  };
  const input = el("termQuery");
  const size = 9;
  let library, category = "", page = 0, loading = false;
  const normalize = text => text.normalize("NFKC").toLowerCase().trim();

  function card(item) {
    const box = document.createElement("article");
    const header = document.createElement("header");
    header.append(node("h3", item.term), node("span", item.category));
    box.append(header);
    if (item.aliases.length) box.append(node("small", "也可搜 · " + item.aliases.join("、")));
    box.append(node("p", item.definition));
    const src = library.sources[item.source];
    const details = document.createElement("details");
    const link = node("a", "查看原文 ↗");
    link.href = src.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    details.append(node("summary", "参考来源"), node("div", src.title), node("div", src.section), link);
    box.append(details);
    return box;
  }

  function render() {
    if (!library) return;
    const keys = normalize(input.value).split(/\s+/).filter(Boolean);
    const hits = library.terms.filter(item => {
      if (category && category !== item.category) return false;
      const text = normalize([item.term, ...item.aliases, item.definition, item.category].join(" "));
      return keys.every(k => text.includes(k));
    });
    const total = library.terms.length;
    el("termStatus").textContent = category || keys.length ? "匹配 " + hits.length + " / " + total + " 条" : "共 " + total + " 条术语";
    for (const b of el("termFilters").children) b.setAttribute("aria-pressed", String(category === b.value));
    const cards = el("termCards");
    cards.replaceChildren(...hits.slice(page * size, (page + 1) * size).map(card));
    if (!hits.length) {
      const empty = node("div", "没有匹配的术语，试试更短的关键词。");
      const reset = node("button", "清除筛选");
      reset.onclick = () => { input.value = ""; category = ""; page = 0; render(); input.focus(); };
      empty.append(reset);
      cards.append(empty);
    }
    const pages = Math.ceil(hits.length / size);
    el("termPager").hidden = pages < 2;
    el("termPage").textContent = (page + 1) + " / " + pages;
    el("termPrev").disabled = !page;
    el("termNext").disabled = page + 1 >= pages;
  }

  async function load() {
    if (library || loading) return;
    loading = true;
    el("termStatus").textContent = "正在加载术语…";
    try {
      const response = await fetch("terms.json");
      if (!response.ok) throw new Error();
      library = await response.json();
      for (const name of new Set(["", ...library.terms.map(t => t.category)])) {
        const b = node("button", name || "全部");
        b.value = name;
        b.onclick = () => { category = name; page = 0; render(); };
        el("termFilters").append(b);
      }
      render();
    } catch {
      library = null;
      el("termFilters").replaceChildren();
      el("termStatus").textContent = "加载失败，请再次点击中医药术语重试";
    } finally {
      loading = false;
    }
  }

  function toggle(terms) {
    el("bookView").hidden = el("bookCount").hidden = terms;
    el("termView").hidden = !terms;
    el("showBooks").setAttribute("aria-pressed", String(!terms));
    el("showTerms").setAttribute("aria-pressed", String(terms));
    el("searchInput").placeholder = terms ? "搜索中医药术语" : "搜索古籍片段，如：甘草 蜜草";
    if (terms) load();
  }
  input.oninput = () => { page = 0; render(); };
  for (const [id, step] of [["termPrev", -1], ["termNext", 1]]) {
    el(id).onclick = () => {
      page += step;
      render();
      el("termView").scrollIntoView({block:"start"});
    };
  }
  el("showBooks").onclick = () => toggle(false);
  el("showTerms").onclick = () => toggle(true);
  const tab = document.querySelector('[data-tab="classics"]');
  tab.addEventListener("click", () => toggle(!el("termView").hidden));
  if (location.hash === "#terms") {
    tab.click();
    toggle(true);
    tab.scrollIntoView({block: "nearest", inline: "center"});
  }
})();
