// The Story Library page: your story books, the ingredients found in them, and new stories cooked from a mix.

let sbTimer = null;
const SB = { picks: new Map(), parts: new Set(), minutes: 5, genre: "", notes: "", find: "", found: null };

async function renderStoryLibraryPage() {
  clearTimeout(sbTimer);
  setTop([["Story Library"]], `<span class="meta">Many recipe books, one new dish. AI runs only when you press a button.</span>`);
  let d, runs;
  try { [d, runs] = await Promise.all([api("GET", "/api/storybooks"), api("GET", "/api/runs")]); }
  catch (e) { return toast("⚠️ " + e.message); }
  if (ROUTE[0] !== "storybooks") return;
  const busy = (runs.agents || []).filter((t) => t.kind === "storybook" && ["queued", "running"].includes(t.state));
  const writing = busy.some((t) => t.title.includes("writing a story"));
  const failed = (runs.agents || []).filter((t) => t.kind === "storybook" && t.state === "error").slice(0, 2);
  // a book removed or re-read may no longer hold a chosen ingredient
  for (const [key, p] of SB.picks) {
    const b = d.books.find((x) => x.id === p.book);
    if (!b?.ingredients?.[p.kind]?.[p.index]) SB.picks.delete(key);
  }
  const label = { characters: "Characters", themes: "Themes", conflicts: "Conflicts", settings: "Settings", twists: "Twists" };
  const rightsSelect = (id, value, attr) => `<select ${attr} style="width:auto">${value ? "" : `<option value="">Your rights to this book…</option>`}${
    Object.entries(d.rights).map(([k, v]) => `<option value="${k}" ${k === value ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;

  const STAGE = { queued: "Waiting to start", reading: "Typing out the pages", splitting: "Finding the stories", analysing: "Reading each story" };
  const working = (b) => STAGE[b.pipeline?.stage];
  // pages are typed 8 to a call: say which pages, not which call
  const where = (b) => {
    const p = b.pipeline;
    if (p.stage === "reading" && b.pages) return ` - ${p.done * 8 + 1} to ${Math.min((p.done + 1) * 8, b.pages)} of ${b.pages}`;
    return p.total > 1 ? ` - part ${p.done + 1} of ${p.total}` : "";
  };
  const ticks = (b, title) => d.kinds.map((kind) => (b.ingredients[kind] || []).map((x, i) => [x, i]).filter(([x]) => (x.story || "") === title)
    .map(([x, i]) => {
      const key = `${b.id}:${kind}:${i}`;
      return `<label class="check" title="${esc(x.detail)}"><input type="checkbox" data-pick="${key}" ${SB.picks.has(key) ? "checked" : ""}>
        <span><span class="pill">${label[kind].replace(/s$/, "")}</span> <b class="hi">${esc(x.name)}</b> <span class="meta">${esc(x.detail)}</span></span></label>`;
    }).join("")).join("");
  const storyRows = (b) => (b.stories || []).filter((x) => x.kind === "story").map((x) => `
    <details data-part="${esc(b.id)}:${x.n}" ${SB.parts.has(`${b.id}:${x.n}`) ? "open" : ""}><summary><b class="hi">${esc(x.title)}</b>
      <span class="meta">${x.first_page ? `pages ${x.first_page}-${x.last_page}` : ""}${x.words ? ` · ${fmtN(x.words)} words` : ""}${x.flags.length ? ` · ${esc(x.flags.join("; "))}` : ""}</span></summary>
      <div class="meta hi" style="margin:6px 0">${esc(x.summary)}</div>${ticks(b, x.title)}
      ${x.words ? `<button class="small" data-text="${esc(b.id)}:${x.n}">Read the story</button><div data-textbox="${esc(b.id)}:${x.n}"></div>` : ""}</details>`).join("");
  const bookCard = (b) => `<div class="card"><div class="row"><b class="grow hi">📖 ${esc(b.title)}</b><span class="meta">${b.scanned ? `scanned · ${fmtN(b.pages)} pages` : `${fmtN(b.words)} words`}</span>
      ${rightsSelect(b.id, b.rights, `data-rights="${esc(b.id)}"`)}<button class="small danger" data-rmbook="${esc(b.id)}">Remove</button></div>
    ${working(b) ? `<div class="row" style="margin-top:8px"><span class="dot run"></span><span>${working(b)}${where(b)}</span></div>
      <div class="progress" style="margin-top:6px"><span style="width:${b.pipeline.total ? Math.round((b.pipeline.done / b.pipeline.total) * 100) : 5}%"></span></div>`
    : b.pipeline?.stage === "failed" || b.pipeline?.stage === "stopped" ? `<div class="err" style="margin-top:8px">${b.pipeline.stage === "failed" ? `Stopped: ${esc(b.pipeline.error)}` : "Stopped part way (the studio was closed)."}</div>
      <button class="primary small" data-read="${esc(b.id)}">Continue</button> <span class="meta">What is already done is not paid for again.</span>`
    : b.ingredients ? `<div class="meta" style="margin-top:6px">${esc(b.summary)}${(b.notes || []).map((n) => ` · ${esc(n)}`).join("")}</div>
      ${b.stories ? storyRows(b) : `<div class="meta">Read before stories were separated. <button class="small" data-read="${esc(b.id)}">Separate its stories</button></div>${ticks(b, "")}`}`
    : `<div class="row" style="margin-top:8px"><button class="primary small" data-read="${esc(b.id)}">Process this book · about ${money(d.estimates[b.id]?.usd || 0)}</button>
        <span class="meta">${b.scanned ? "Its pages are pictures, so they are typed out first. " : ""}Its stories are separated and each one's characters, themes and twists are listed.</span></div>`}</div>`;

  const storyCard = (s) => {
    const bad = (s.check?.names || []).length + (s.check?.copied || []).length + (s.check?.problems || []).length;
    return `<div class="card"><div class="row"><b class="grow hi">${esc(s.title)}</b><span class="meta">${fmtN(s.words)} words</span>
        <span class="pill ${bad || (s.unchecked || []).length ? "wait" : "ok"}">${bad ? "check before use" : (s.unchecked || []).length ? "copied lines not checked" : "no copying found"}</span>
        <button class="small primary" data-open="${esc(s.id)}">Read</button><button class="small danger" data-rmstory="${esc(s.id)}">Remove</button></div>
      <div class="meta hi">${esc(s.logline)}</div><div data-story="${esc(s.id)}"></div></div>`;
  };

  const chosen = [...SB.picks.values()];
  const readBooks = d.books.filter((b) => b.ingredients);
  $("#main").innerHTML = `
    <div class="ph"><div><h1>Story Library</h1><div class="sub">Add story books, pick characters and topics from different books, and get one new, complete story.</div></div></div>
    ${busy.map((t) => `<div class="card"><span class="dot run"></span> ${esc(t.title)} - ${esc(t.message || "working…")}</div>`).join("")}
    ${failed.map((t) => `<div class="card err">${esc(t.title)}: ${esc(t.error || "failed")}</div>`).join("")}
    <div class="card"><b>Add a story book</b>
      <div class="row" style="margin-top:8px"><input type="file" id="sbFile" accept=".pdf,.docx,.txt,.md"><input id="sbTitle" class="grow hi" placeholder="Title (optional)">
        ${rightsSelect("", "", `id="sbRights"`)}<button class="primary" id="sbAdd">Add</button></div>
      <div class="meta" style="margin-top:6px">The book is processed by itself when that costs up to ${money(d.auto_usd)}; a dearer one waits for your click.
        For a copyrighted book only its ideas are used: new names, new words. Scanned books are read from their pages.</div></div>
    ${d.books.some((b) => b.stories) ? `<div class="card"><div class="row"><input id="sbFind" class="grow hi" placeholder="Find a story - a name, a place, a thing (any language)" value="${esc(SB.find)}"><button id="sbFindGo">Find</button></div>
      ${SB.found ? (SB.found.map((r) => `<div style="margin-top:8px"><b class="hi">${esc(r.title)}</b> <span class="meta">from ${esc(r.book_title)}</span><div class="meta hi">${esc(r.summary)}</div></div>`).join("") || `<div class="meta" style="margin-top:8px">No story has these words.</div>`) : ""}</div>` : ""}
    <div class="group-h">Your books <span class="meta">${d.books.length}</span></div>
    ${d.books.map(bookCard).join("") || `<div class="empty">No books yet. Add your first story book above.</div>`}
    ${readBooks.length ? `<div class="group-h">Your recipe <span class="meta" id="sbCount">${chosen.length} ingredient(s) from ${new Set(chosen.map((p) => p.book)).size} book(s)</span></div>
    <div class="card"><div class="row"><button id="sbSurprise">🎲 Surprise me</button><button class="ghost" id="sbClear">Clear</button>
        <label>Minutes</label><input id="sbMin" type="number" min="0.5" max="60" step="0.5" value="${SB.minutes}" style="width:90px">
        <label>Genre</label><select id="sbGenre" style="width:auto">${d.genres.map((g) => `<option value="${esc(g.id)}" ${g.id === SB.genre ? "selected" : ""}>${esc(g.label)}</option>`).join("")}</select></div>
      <textarea id="sbNotes" class="hi" rows="2" placeholder="Anything you want in it: who the hero is, the mood, how it should end…" style="margin-top:8px">${esc(SB.notes)}</textarea>
      <div class="row" style="margin-top:8px"><button class="primary" id="sbCook" ${chosen.length < 2 || writing ? "disabled" : ""}>Cook the story</button>
        <span class="meta">The price is shown before anything is sent.</span></div></div>` : ""}
    ${d.stories.length ? `<div class="group-h">Your stories</div>${d.stories.map(storyCard).join("")}` : ""}`;

  const again = () => renderStoryLibraryPage();
  const call = async (method, url, body) => { try { await api(method, url, body); } catch (e) { toast("⚠️ " + e.message); } again(); };
  $("#sbAdd").onclick = async () => {
    const f = $("#sbFile").files[0];
    if (!f) return toast("Choose a file first");
    if (!$("#sbRights").value) return toast("Say what your rights to this book are");
    const form = new FormData();
    form.append("file", f); form.append("rights", $("#sbRights").value); form.append("title", $("#sbTitle").value);
    const res = await fetch("/api/storybooks/upload", { method: "POST", body: form });
    const got = await res.json().catch(() => ({}));
    if (!res.ok) return toast(got.detail || "The book was not added");
    toast(got.estimate?.auto ? `Added. Processing it now, about ${money(got.estimate.usd)}.` : `Added. Processing would cost about ${money(got.estimate?.usd || 0)} - press the button when you want it.`);
    again();
  };
  $$("[data-rights]").forEach((s) => (s.onchange = () => call("PUT", `/api/storybooks/books/${s.dataset.rights}`, { rights: s.value })));
  $$("[data-read]").forEach((b) => (b.onclick = () => { b.disabled = true; call("POST", `/api/storybooks/books/${b.dataset.read}/read`); }));
  $$("[data-rmbook]").forEach((b) => (b.onclick = () => { if (confirm("Take this book off the shelf? Its files are kept in the removed folder.")) call("DELETE", `/api/storybooks/books/${b.dataset.rmbook}`); }));
  $$("[data-rmstory]").forEach((b) => (b.onclick = () => { if (confirm("Remove this story?")) call("DELETE", `/api/storybooks/stories/${b.dataset.rmstory}`); }));
  $$("details[data-part]").forEach((el) => (el.ontoggle = () => { el.open ? SB.parts.add(el.dataset.part) : SB.parts.delete(el.dataset.part); }));
  $$("[data-text]").forEach((btn) => (btn.onclick = async () => {
    const [book, n] = btn.dataset.text.split(":");
    const box = $(`[data-textbox="${btn.dataset.text}"]`);
    if (box.innerHTML) { box.innerHTML = ""; return; }
    try { const s = await api("GET", `/api/storybooks/books/${book}/stories/${n}`); box.innerHTML = `<div class="hi" style="white-space:pre-wrap;line-height:1.7;margin-top:8px;max-height:420px;overflow:auto">${esc(s.text)}</div>`; }
    catch (e) { toast("⚠️ " + e.message); }
  }));
  if ($("#sbFind")) {
    const find = async () => { SB.find = $("#sbFind").value.trim(); try { SB.found = SB.find ? (await api("GET", `/api/storybooks/find?q=${encodeURIComponent(SB.find)}`)).rows : null; } catch (e) { toast("⚠️ " + e.message); } again(); };
    $("#sbFindGo").onclick = find;
    $("#sbFind").onkeydown = (e) => { if (e.key === "Enter") find(); };
  }
  const count = () => {
    const now = [...SB.picks.values()];
    if ($("#sbCount")) $("#sbCount").textContent = `${now.length} ingredient(s) from ${new Set(now.map((p) => p.book)).size} book(s)`;
    if ($("#sbCook")) $("#sbCook").disabled = now.length < 2 || writing;
  };
  $$("[data-pick]").forEach((c) => (c.onchange = () => {
    const [book, kind, index] = c.dataset.pick.split(":");
    c.checked ? SB.picks.set(c.dataset.pick, { book, kind, index: +index }) : SB.picks.delete(c.dataset.pick);
    count();
  }));
  if ($("#sbMin")) {
    SB.genre = $("#sbGenre").value;
    $("#sbMin").onchange = (e) => { SB.minutes = +e.target.value || 5; };
    $("#sbGenre").onchange = (e) => { SB.genre = e.target.value; };
    $("#sbNotes").oninput = (e) => { SB.notes = e.target.value; };
    $("#sbClear").onclick = () => { SB.picks.clear(); again(); };
    // one ingredient of each kind, spread across the books
    $("#sbSurprise").onclick = () => {
      SB.picks.clear();
      const order = [...readBooks].sort(() => Math.random() - 0.5);
      d.kinds.forEach((kind, n) => {
        const b = order.slice(n % order.length).concat(order).find((x) => (x.ingredients[kind] || []).length);
        if (!b) return;
        const index = Math.floor(Math.random() * b.ingredients[kind].length);
        SB.picks.set(`${b.id}:${kind}:${index}`, { book: b.id, kind, index });
      });
      again();
    };
    $("#sbCook").onclick = async () => {
      const body = { recipe: [...SB.picks.values()], minutes: SB.minutes, genre: SB.genre, notes: SB.notes };
      try {
        const price = await api("POST", "/api/storybooks/estimate", body);
        if (!confirm(`Write this story now? About ${money(price.usd)}.`)) return;
        await api("POST", "/api/storybooks/stories", body);
      } catch (e) { return toast("⚠️ " + e.message); }
      again();
    };
  }
  $$("[data-open]").forEach((b) => (b.onclick = async () => {
    const box = $(`[data-story="${b.dataset.open}"]`);
    if (box.innerHTML) { box.innerHTML = ""; return; }
    let s;
    try { s = await api("GET", `/api/storybooks/stories/${b.dataset.open}`); } catch (e) { return toast("⚠️ " + e.message); }
    const warn = [...(s.check.problems || []).map(esc), ...(s.check.names || []).map((n) => `The name “${esc(n)}” from an ideas-only book appears.`),
      ...(s.check.copied || []).map((c) => `Words copied from ${esc(c.book)}: “${esc(c.words)}”`)];
    box.innerHTML = `${warn.length ? `<div class="err">${warn.join("<br>")}</div>` : ""}
      <div class="hi" style="white-space:pre-wrap;margin:10px 0;line-height:1.7">${esc(s.story)}</div>
      <details><summary>What went into it</summary>${s.recipe.map((r) => `<div class="meta">${esc(r.kind)}: <b>${esc(r.name)}</b> from ${esc(r.book)}${r.ideas_only ? " (idea only)" : ""}</div>`).join("")}
        ${(s.used || []).map((u) => `<div class="meta">• ${esc(u.ingredient)} - ${esc(u.how)}</div>`).join("")}</details>
      <div class="row" style="margin-top:8px"><button class="primary" data-video>🎬 Make a video from it</button><button data-copy>Copy</button></div>`;
    box.querySelector("[data-video]").onclick = () => { sessionStorage.setItem("storyForVideo", s.story); location.hash = "#new/script"; };
    box.querySelector("[data-copy]").onclick = () => navigator.clipboard.writeText(`${s.title}\n\n${s.story}`).then(() => toast("Copied"));
  }));
  if (busy.length) sbTimer = setTimeout(() => { if (ROUTE[0] === "storybooks") again(); }, 4000);
}
