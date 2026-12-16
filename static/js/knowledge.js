// The Knowledge page: the studio's own library. Research looks here before the internet.

async function renderKnowledgePage(q = "") {
  setTop([["Knowledge"]], `<span class="meta">Saved pages, books and research. Searching here is free.</span>`);
  let d;
  try { d = await api("GET", `/api/reservoir?q=${encodeURIComponent(q)}`); } catch (e) { return toast(e.message); }
  if (ROUTE[0] !== "knowledge") return;
  const c = d.counts;
  const link = (x) => /^https?:\/\//.test(x.url || "") ? `<a href="${esc(x.url)}" target="_blank" rel="noopener">open page ↗</a>` : "";
  const hit = (h) => `<div class="card"><div class="row"><b class="hi">${esc(h.title)}</b><span class="pill">${esc(h.kind)}</span><span class="grow"></span>${link(h)}</div>
    <div class="meta hi" style="margin-top:6px;white-space:pre-wrap">${esc(h.passage.slice(0, 600))}</div></div>`;
  const item = (x) => `<div class="card"><div class="row"><b class="hi">${esc(x.title)}</b><span class="grow"></span>
      <span class="pill ${x.status === "saved" ? "ok" : "wait"}">${esc(x.status)}</span>${link(x)}</div>
    <div class="meta">${esc(x.kind)} · ${esc(x.source || "")} · ${x.words ? `${fmtN(x.words)} words` : esc(x.reason || "")}</div></div>`;
  $("#main").innerHTML = `
    <div class="ph"><div><h1>Knowledge</h1><div class="sub">${fmtN(c.saved)} saved · ${fmtN(c.links)} kept as links · ${fmtN(c.words)} words.
      For research and reference. Put only public-domain or licensed material in your videos.</div></div></div>
    <div class="card"><div class="row"><input id="kq" class="hi grow" placeholder="Search your library (Hindi or English)" value="${esc(q)}"><button class="primary" id="kfind">Search</button></div></div>
    <div class="card"><b>Add to the library</b>
      <div class="row" style="margin-top:8px"><input id="klink" class="grow" placeholder="https://… a page or PDF"><button id="kadd">Save page</button></div>
      <div class="row" style="margin-top:8px"><input type="file" id="kfile" multiple accept=".pdf,.docx,.txt,.md,.html,.htm"><span class="grow"></span>
        <button id="kpast">Save past research sources</button><button id="kinbox">Import from inbox</button></div>
      <div class="meta" style="margin-top:6px">For many books, copy them into <code>${esc(d.inbox)}</code> and press Import. A scanned book has no readable words yet.</div></div>
    ${d.hits ? `<h3>Matches</h3>${d.hits.map(hit).join("") || `<div class="meta">Nothing saved on this yet.</div>`}`
      : d.items.map(item).join("") || `<div class="meta">The library is empty. Press “Save past research sources” to start.</div>`}`;
  const find = () => renderKnowledgePage($("#kq").value.trim());
  $("#kfind").onclick = find;
  $("#kq").onkeydown = (e) => { if (e.key === "Enter") find(); };
  $("#kadd").onclick = () => act(() => api("POST", "/api/reservoir/link", { url: $("#klink").value.trim() }), "Saving - see Runs & queue");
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
