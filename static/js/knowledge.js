// The Knowledge page: the studio's own library. Research looks here before the internet.

async function renderKnowledgePage(q = "", cat = "", sub = "") {
  setTop([["Knowledge"]], `<span class="meta">Saved pages, books and research, filed in shelves. Searching here is free; a search looks on the fitting shelves first.</span>`);
  let d;
  try { d = await api("GET", `/api/reservoir?q=${encodeURIComponent(q)}&category=${encodeURIComponent(cat)}&sub=${encodeURIComponent(sub)}`); }
  catch (e) { return toast(e.message); }
  if (ROUTE[0] !== "knowledge") return;
  const c = d.counts;
  const link = (x) => /^https?:\/\//.test(x.url || "") ? `<a href="${esc(x.url)}" target="_blank" rel="noopener">open page ↗</a>` : "";
  const shelf = (x) => x.category ? `<span class="pill">${esc(x.category)}${x.subcategory ? ` · ${esc(x.subcategory)}` : ""}</span>` : "";
  const hit = (h) => `<div class="card"><div class="row"><b class="hi">${esc(h.title)}</b><span class="pill">${esc(h.kind)}</span>${shelf(h)}<span class="grow"></span>${link(h)}</div>
    <div class="meta hi" style="margin-top:6px;white-space:pre-wrap">${esc(h.passage.slice(0, 600))}</div></div>`;
  const names = d.shelves.map((x) => x.name);
  const move = (x) => `<select data-move="${esc(x.id)}" title="Put on another shelf"><option value="">Move to…</option>${
    d.shelves.map((s) => `<option value="${esc(s.name)}">${esc(s.name)}</option>`).join("")}</select>`;
  const item = (x) => `<div class="card"><div class="row"><b class="hi">${esc(x.title)}</b><span class="grow"></span>
      ${shelf(x)}${x.filed_by === "you" ? `<span class="pill ok">your shelf</span>` : ""}
      <span class="pill ${x.status === "saved" ? "ok" : "wait"}">${esc(x.status)}</span>${link(x)}</div>
    <div class="meta">${esc(x.kind)} · ${esc(x.source || "")} · ${x.words ? `${fmtN(x.words)} words` : esc(x.reason || "")}</div>
    ${x.summary ? `<div class="hi" style="margin-top:6px">${esc(x.summary)}</div>` : x.note ? `<div class="meta" style="margin-top:6px">${esc(x.note)}</div>` : ""}
    ${(x.bullets || []).length ? `<ul class="meta" style="margin:6px 0 0 18px">${x.bullets.map((b) => `<li>${esc(b)}</li>`).join("")}</ul>` : ""}
    <div class="row" style="margin-top:6px">${(x.topics || []).slice(0, 8).map((t) => `<span class="pill">${esc(t)}</span>`).join("")}<span class="grow"></span>${move(x)}</div></div>`;
  const chips = `<div class="row" style="flex-wrap:wrap;gap:6px">
      <button class="${cat ? "" : "primary"}" data-cat="">All shelves · ${fmtN(c.total)}</button>
      ${d.shelves.filter((x) => x.count).map((x) => `<button class="${cat === x.name ? "primary" : ""}" data-cat="${esc(x.name)}" title="${esc(x.about)}">${esc(x.name)} · ${fmtN(x.count)}</button>`).join("")}</div>
    ${(() => { const cur = d.shelves.find((x) => x.name === cat); return cur && cur.subs.length ? `<div class="row" style="flex-wrap:wrap;gap:6px;margin-top:6px">
      <button class="${sub ? "" : "primary"}" data-sub="">All of ${esc(cat)}</button>${cur.subs.map((x) => `<button class="${sub === x.name ? "primary" : ""}" data-sub="${esc(x.name)}">${esc(x.name)} · ${fmtN(x.count)}</button>`).join("")}</div>
      <div class="meta" style="margin-top:6px">${esc(cur.about)}</div>` : cur ? `<div class="meta" style="margin-top:6px">${esc(cur.about)}</div>` : ""; })()}`;
  const scope = d.hits ? `<div class="meta" style="margin-bottom:6px">${d.searched && d.searched.length ? `Looked on: ${d.searched.map(esc).join(", ")}${d.widened ? " — then wider, to fill the list" : ""}` : "Looked on the whole library"}.</div>` : "";
  $("#main").innerHTML = `
    <div class="ph"><div><h1>Knowledge</h1><div class="sub">${fmtN(c.saved)} saved · ${fmtN(c.links)} kept as links · ${fmtN(c.words)} words.
      For research and reference. Put only public-domain or licensed material in your videos.</div></div></div>
    <div class="card">${chips}</div>
    <div class="card"><div class="row"><input id="kq" class="hi grow" placeholder="${cat ? `Search only ${esc(cat)}` : "Search your library (Hindi or English)"}" value="${esc(q)}"><button class="primary" id="kfind">Search</button></div></div>
    <div class="card"><b>Add to the library</b>
      <div class="row" style="margin-top:8px"><input id="klink" class="grow" placeholder="https://… a page or PDF"><button id="kadd">Save page</button></div>
      <div class="row" style="margin-top:8px"><input type="file" id="kfile" multiple accept=".pdf,.docx,.txt,.md,.html,.htm"><span class="grow"></span>
        <button id="korg" title="File every item again - free, on this computer">File the library</button><button id="kpast">Save past research sources</button><button id="kinbox">Import from inbox</button></div>
      <div class="meta" style="margin-top:6px">For many books, copy them into <code>${esc(d.inbox)}</code> and press Import. A scanned book has no readable words yet.</div></div>
    ${d.hits ? `<h3>Matches</h3>${scope}${d.hits.map(hit).join("") || `<div class="meta">Nothing saved on this yet.</div>`}`
      : d.items.map(item).join("") || `<div class="meta">The library is empty. Press “Save past research sources” to start.</div>`}`;
  const find = () => renderKnowledgePage($("#kq").value.trim(), cat, sub);
  document.querySelectorAll("[data-cat]").forEach((b) => (b.onclick = () => renderKnowledgePage(q, b.dataset.cat, "")));
  document.querySelectorAll("[data-sub]").forEach((b) => (b.onclick = () => renderKnowledgePage(q, cat, b.dataset.sub)));
  document.querySelectorAll("[data-move]").forEach((sel) => (sel.onchange = async () => {
    if (!sel.value) return;
    try { await api("PUT", `/api/reservoir/${sel.dataset.move}/shelf`, { category: sel.value, subcategory: "" }); toast("Moved"); renderKnowledgePage(q, cat, sub); }
    catch (e) { toast(e.message); }
  }));
  $("#kfind").onclick = find;
  $("#kq").onkeydown = (e) => { if (e.key === "Enter") find(); };
  $("#kadd").onclick = () => act(() => api("POST", "/api/reservoir/link", { url: $("#klink").value.trim() }), "Saving - see Runs & queue");
  $("#korg").onclick = () => act(() => api("POST", "/api/reservoir/organize"), "Filing - see Runs & queue");
  $("#kpast").onclick = () => act(() => api("POST", "/api/reservoir/collect-past"), "Saving in the background - see Runs & queue");
  $("#kinbox").onclick = () => act(() => api("POST", "/api/reservoir/import-inbox"), "Reading the inbox - see Runs & queue");
  $("#kfile").onchange = async (e) => {
    for (const f of e.target.files) {
      const form = new FormData();
      form.append("file", f);
      const res = await fetch("/api/reservoir/upload", { method: "POST", body: form });
      if (!res.ok) toast((await res.json().catch(() => ({}))).detail || `${f.name} was not added`);
    }
    renderKnowledgePage();
  };
}
