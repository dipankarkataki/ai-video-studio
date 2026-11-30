// Start-up (loaded last: every other file's functions exist by now).

(async function boot() {
  await loadSystem();
  await Promise.all([loadSounds(), loadChannels(), loadActiveChannel()]);
  renderChannelSwitch();   // needs both the channel list and the active channel
  startShell();
  route();
})();
