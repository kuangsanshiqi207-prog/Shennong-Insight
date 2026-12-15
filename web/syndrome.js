(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const typeCache = new Map();

  /* 实体类型查询（只读节点详情；结果缓存在本次页面生命周期内） */
  function typeOf(id) {
    if (typeCache.has(id)) return Promise.resolve(typeCache.get(id));
    return envelopeGet("/kg/nodes/" + encodeURIComponent(id)).then((n) => {
      typeCache.set(id, n.type);
      return n.type;
    }).catch(() => "");
  }

  async function searchSymptoms() {
    const q = $("synQuery").value.trim();
    const box = $("synSymptoms");
    box.innerHTML = '<span class="muted">正在查找…</span>';
    try {
      const d = await envelopeGet("/kg/nodes?type=symptom&q=" + encodeURIComponent(q) + "&size=30");
      const items = d.items || [];
      if (!items.length) { box.innerHTML = '<span class="muted">没有找到相关症状，换个说法试试。</span>'; return; }
      box.innerHTML = "";
      items.forEach((it) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "syn-chip";
        b.textContent = it.name;
        b.addEventListener("click", () => selectSymptom(it));
        box.append(b);
      });
      $("synSymLabel").textContent = "共 " + d.total + " 个症状匹配";
    } catch (e) {
      box.innerHTML = '<span class="muted">查找失败：' + esc(e.message) + "</span>";
    }
  }

  async function selectSymptom(node) {
    $("synSymLabel").textContent = "当前症状：" + node.name;
    $("synFormulas").innerHTML = '<span class="muted">正在查找相关方剂…</span>';
    $("synHerbs").innerHTML = '<span class="muted">选择一个方剂查看组成。</span>';
    $("synClassics").innerHTML = '<span class="muted">选择一味药材查看古籍记载。</span>';
    $("synFormulaLabel").textContent = "";
    $("synHerbLabel").textContent = "";
    $("synClassicsLabel").textContent = "";
    document.querySelectorAll("#synSymptoms .syn-chip").forEach((c) => c.classList.toggle("sel", c.textContent === node.name));
    try {
      const nb = await envelopeGet("/kg/nodes/" + encodeURIComponent(node.id) + "/neighbors");
      const treaters = (nb.in || []).filter((e) => e.predicate === "TREATS" && e.peer);
      const uniq = [];
      const seen = new Set();
      treaters.forEach((e) => { if (!seen.has(e.peer)) { seen.add(e.peer); uniq.push({ id: e.peer, name: e.peer_name || e.peer }); } });
      if (!uniq.length) { $("synFormulas").innerHTML = '<span class="muted">图谱里暂未找到治疗该症状的方剂。</span>'; return; }
      const withTypes = await Promise.all(uniq.slice(0, 80).map(async (x) => ({ ...x, type: await typeOf(x.id) })));
      const formulas = withTypes.filter((x) => x.type === "formula");
      const herbs = withTypes.filter((x) => x.type === "herb");
      const box = $("synFormulas");
      box.innerHTML = "";
      formulas.slice(0, 24).forEach((f) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "syn-chip";
        b.textContent = f.name;
        b.addEventListener("click", () => selectFormula(f));
        box.append(b);
      });
      if (!formulas.length) {
        const tip = document.createElement("span");
        tip.className = "syn-tip";
        tip.textContent = "图谱中没有方剂与此症状相连" + (herbs.length ? "，但以下药材可见于该症状：" : "。");
        box.append(tip);
      }
      if (herbs.length) {
        const tip = document.createElement("span");
        tip.className = "syn-tip";
        tip.textContent = "亦见于药材：" + herbs.slice(0, 8).map((x) => x.name).join("、");
        box.append(tip);
      }
      $("synFormulaLabel").textContent = "「" + node.name + "」关联方剂 " + formulas.length + " 首" + (formulas.length > 24 ? "（显示前 24 首）" : "");
    } catch (e) {
      $("synFormulas").innerHTML = '<span class="muted">加载失败：' + esc(e.message) + "</span>";
    }
  }

  async function selectFormula(f) {
    document.querySelectorAll("#synFormulas .syn-chip").forEach((c) => c.classList.toggle("sel", c.textContent === f.name));
    $("synFormulaLabel").textContent = "当前方剂：" + f.name;
    $("synHerbs").innerHTML = '<span class="muted">正在读取组成…</span>';
    $("synClassics").innerHTML = '<span class="muted">选择一味药材查看古籍记载。</span>';
    $("synHerbLabel").textContent = "";
    $("synClassicsLabel").textContent = "";
    try {
      const nb = await envelopeGet("/kg/nodes/" + encodeURIComponent(f.id) + "/neighbors");
      const out = nb.out || [];
      const herbs = [];
      const seen = new Set();
      out.filter((e) => e.predicate === "CONTAINS" && e.peer).forEach((e) => {
        if (!seen.has(e.peer)) { seen.add(e.peer); herbs.push({ id: e.peer, name: e.peer_name || e.peer }); }
      });
      const syms = out.filter((e) => e.predicate === "TREATS" && e.peer_name).map((e) => e.peer_name);
      const box = $("synHerbs");
      box.innerHTML = "";
      if (herbs.length) {
        herbs.slice(0, 30).forEach((h) => {
          const b = document.createElement("button");
          b.type = "button";
          b.className = "syn-chip";
          b.textContent = h.name;
          b.addEventListener("click", () => selectHerb(h));
          box.append(b);
        });
      } else {
        box.innerHTML = '<span class="muted">该方剂在图中暂无组成药材记录。</span>';
      }
      const attrs = (nb.node && nb.node.attrs) || {};
      const facts = [];
      if (attrs.indications) facts.push("主治：" + String(attrs.indications).slice(0, 120));
      if (syms.length) facts.push("图谱关联症状：" + syms.slice(0, 8).join("、"));
      if (attrs.source) facts.push("来源：" + String(attrs.source).slice(0, 60));
      if (facts.length) {
        const tip = document.createElement("p");
        tip.className = "syn-note";
        tip.textContent = facts.join(" · ");
        box.append(tip);
      }
      $("synHerbLabel").textContent = herbs.length ? "「" + f.name + "」含 " + herbs.length + " 味药材" : "「" + f.name + "」";
    } catch (e) {
      $("synHerbs").innerHTML = '<span class="muted">加载失败：' + esc(e.message) + "</span>";
    }
  }

  async function selectHerb(h) {
    document.querySelectorAll("#synHerbs .syn-chip").forEach((c) => c.classList.toggle("sel", c.textContent === h.name));
    $("synHerbLabel").textContent = "当前药材：" + h.name;
    $("synClassics").innerHTML = '<span class="muted">正在检索古籍…</span>';
    $("synClassicsLabel").textContent = "";
    try {
      const d = await apiGet("/classics?" + new URLSearchParams({ q: h.name, book: "", page: 0 }));
      const items = (d.items || []).slice(0, 3);
      const box = $("synClassics");
      if (!items.length) { box.innerHTML = '<span class="muted">古籍库中暂未检索到「' + esc(h.name) + '」的片段。</span>'; return; }
      box.innerHTML = "";
      items.forEach((row) => {
        const art = document.createElement("article");
        art.className = "syn-quote";
        const head = document.createElement("strong");
        head.textContent = "《" + row.title + "》 " + (row.section || "");
        const p = document.createElement("p");
        const pos = row.text.indexOf(h.name);
        const start = pos > 40 ? pos - 40 : 0;
        p.textContent = (start ? "…" : "") + row.text.slice(start, start + 160) + (start + 160 < row.text.length ? "…" : "");
        art.append(head, p);
        box.append(art);
      });
      const actions = document.createElement("div");
      actions.className = "syn-actions";
      const open = document.createElement("button");
      open.type = "button";
      open.className = "btn-ghost syn-open-herb";
      open.textContent = "查看「" + h.name + "」知识卡片";
      open.addEventListener("click", () => { if (typeof window.openHerb === "function") window.openHerb(h.id); });
      actions.append(open);
      box.append(actions);
      $("synClassicsLabel").textContent = "共 " + (d.total || items.length) + " 个片段，显示前 " + items.length + " 条";
    } catch (e) {
      $("synClassics").innerHTML = '<span class="muted">检索失败：' + esc(e.message) + "</span>";
    }
  }

  const q = $("synQuery");
  if (q) {
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); searchSymptoms(); } });
    $("synSearchBtn").addEventListener("click", searchSymptoms);
    searchSymptoms();
  }
  document.querySelector('.tab[data-tab="syndrome"]').addEventListener("click", () => {
    if (!$("synSymptoms").children.length) searchSymptoms();
  });
})();
