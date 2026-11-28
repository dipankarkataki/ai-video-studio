// The Advisor panel on a project page: what may be missing or wrong, and one-click fixes.
const ADVICE_ICON = { error: "⛔", warn: "⚠️", info: "💡", fixed: "🔧" };
let adviceOpen = localStorage.getItem("adviceOpen") !== "0";

function advisorCard() {
  const tips = (data.advice || []).filter((t) => !sessionDismissed().includes(adviceKey(t)));
  if (!tips.length) return "";
  const worst = tips[0].level;
  const count = tips.filter((t) => t.level !== "fixed").length;
  const rows = tips.map((t, i) => `
    <div class="tip ${t.level}">
      <span class="tip-icon">${ADVICE_ICON[t.level]}</span>
      <div class="grow"><b>${esc(t.title)}</b>${t.detail ? `<div class="meta">${esc(t.detail)}</div>` : ""}</div>
      ${t.action ? `<button class="small ${t.level === "error" ? "primary" : ""}" data-tip="${i}" ${busy() ? "disabled" : ""}>${esc(t.action.label)}</button>` : ""}
      <button class="small ghost" data-dismiss="${i}" title="Hide until you reload">✕</button>
    </div>`).join("");
  return `<div class="card advisor ${worst}">
    <div class="row adv-head" id="advToggle" role="button" tabindex="0" aria-expanded="${adviceOpen}">
      <b>🧭 Advisor</b><span class="meta">${count ? `${count} suggestion${count > 1 ? "s" : ""}` : "automatic fixes"}</span>
      <span class="grow"></span><span class="meta">${adviceOpen ? "hide ▴" : "show ▾"}</span></div>
    <div ${adviceOpen ? "" : "hidden"}>${rows}
      ${data.stage === "script" ? `<div class="meta" style="margin-top:6px">The AI check runs once per draft.
        <a href="#" id="reReview">Check this draft again</a> after editing it.</div>` : ""}</div></div>`;
}

function adviceKey(t) { return `${data.slug}:${t.key}`; }
function sessionDismissed() { try { return JSON.parse(sessionStorage.getItem("adviceHidden") || "[]"); } catch { return []; } }

function bindAdvisor() {
  const tips = (data.advice || []).filter((t) => !sessionDismissed().includes(adviceKey(t)));
  const tg = $("#advToggle");
  if (tg) tg.onclick = tg.onkeydown = (e) => {
    if (e.type === "keydown" && e.key !== "Enter" && e.key !== " ") return;
    adviceOpen = !adviceOpen; localStorage.setItem("adviceOpen", adviceOpen ? "1" : "0"); render();
  };
  $$("[data-tip]").forEach((b) => (b.onclick = () => {
    const a = tips[+b.dataset.tip].action;
    if (a.confirm && !confirm(a.confirm)) return;
    act(() => api(a.method, a.url, a.body || undefined), "On it…");
  }));
  $$("[data-dismiss]").forEach((b) => (b.onclick = () => {
    const hidden = sessionDismissed();
    hidden.push(adviceKey(tips[+b.dataset.dismiss]));
    sessionStorage.setItem("adviceHidden", JSON.stringify(hidden));
    render();
  }));
  const rr = $("#reReview");
  if (rr) rr.onclick = (e) => { e.preventDefault(); act(() => api("POST", `/api/projects/${current}/review-script`), "Checking the draft…"); };
}

async function loadProjectSpend() {
  const el = $("#projSpend");
  if (!el) return;
  try {
    const s = await api("GET", `/api/projects/${current}/spend`);
    el.textContent = s.calls ? `AI spend ≈ ${money(s.usd)}` : "";
    el.style.display = s.calls ? "" : "none";
    el.title = Object.entries(s.by_step).map(([k, v]) => `${k}: ${money(v)}`).join("\n");
  } catch { /* not important enough to show an error */ }
}
