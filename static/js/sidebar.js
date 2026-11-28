// Project list helpers (the sidebar itself lives in shell.js).

let PROJECTS = [];
async function loadSidebar() {   // kept for the many places that call it after a change
  await loadOverview();
  return PROJECTS;
}

function stageLabel(stage) {
  return (STAGES[STAGE_INDEX[stage] ?? 0] || [])[1] || stage;
}

async function loadSystem() {
  SYS = await api("GET", "/api/system");
}
