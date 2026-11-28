// Start-up (loaded last: every other file's functions exist by now).

(async function boot() {
  await loadSystem();
  await Promise.all([loadSounds(), loadChannels()]);
  startShell();
  route();
})();
