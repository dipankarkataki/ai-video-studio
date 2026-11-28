// Start-up (loaded last: every other file's functions exist by now).
// ------------------------------------------------------------------ boot

(async function boot() {
  await loadSystem();
  await loadSounds();
  await loadChannels();
  $("#newBtn").onclick = showNew;
  const p = new URLSearchParams(location.search).get("p");
  if (p) openProject(p);
  else showNew();
  setInterval(loadSidebar, 20000);
})();

