// Start-up (loaded last: every other file's functions exist by now).

(async function boot() {
  await (window.remoteReady || null);   // on a remote device: paired and signing before the first request
  await loadSystem();
  await Promise.all([loadSounds(), loadChannels(), loadActiveChannel()]);
  renderChannelSwitch();   // needs both the channel list and the active channel
  startShell();
  route();
})();
