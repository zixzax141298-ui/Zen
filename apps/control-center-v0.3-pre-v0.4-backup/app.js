(() => {
  "use strict";

  const workspaceData = [
    {name:"agent-analysis-01",id:"ws_demo_8f21",runtime:"Python 3.12",kind:"Py",status:"Running",cpu:"2 vCPU",memory:"4 GiB",updated:"2 min ago"},
    {name:"code-interpreter",id:"ws_demo_4a92",runtime:"Node.js 22",kind:"JS",status:"Paused",cpu:"2 vCPU",memory:"2 GiB",updated:"18 min ago"},
    {name:"build-worker-03",id:"ws_demo_1c73",runtime:"Rust stable",kind:"Rs",status:"Stopped",cpu:"2.5 vCPU",memory:"4 GiB",updated:"1 hour ago"}
  ];

  const activityData = [
    {title:"Execution completed",detail:"agent-analysis-01 · Illustrative event",time:"Today · 10:42",kind:"✓"},
    {title:"Workspace paused",detail:"code-interpreter · Illustrative event",time:"Today · 10:18",kind:"Ⅱ",tone:"amber"},
    {title:"Workspace initialized",detail:"build-worker-03 · Illustrative event",time:"Today · 09:54",kind:"＋"},
    {title:"Runtime profile selected",detail:"agent-analysis-01 · Python 3.12",time:"Today · 09:50",kind:"⌁"}
  ];

  const demoFiles = {
    "README.md":"# Demo workspace\\n\\nThis workspace contains illustrative files only.\\n\\n- Runtime: Python 3.12\\n- Execution: not connected\\n- Filesystem: local preview data",
    "main.py":`def main():\n    print("ZEN demo workspace")\n\nif __name__ == "__main__":\n    main()\n`,
    "requirements.txt":"# Demonstration only\\n# No packages are installed by this preview.",
    "output/result.json":'{\\n  "status": "DEMO",\\n  "execution_verified": false,\\n  "source": "local-preview"\\n}'
  };

  const pages = ["overview","workspaces","workspace-detail","activity","templates","security","resources","audit"];
  const pageTitles = {overview:"Overview",workspaces:"Workspaces","workspace-detail":"Workspace detail",activity:"Execution activity",templates:"Templates",security:"Security center",resources:"Resources & cost",audit:"Audit trail"};
  const $ = (id) => document.getElementById(id);
  let currentWorkspace = workspaceData[0];
  let toastTimer = null;

  function escapeHTML(value) {
    return String(value).replace(/[&<>"']/g, (char) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[char]));
  }

  function showToast(message) {
    const toast = $("toast");
    toast.textContent = message;
    toast.classList.add("show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toast.classList.remove("show"), 2600);
  }

  function navigate(page, updateHash = true) {
    if (!pages.includes(page)) return;
    pages.forEach((name) => $(name).classList.toggle("active", name === page));
    document.querySelectorAll("[data-page]").forEach((button) => {
      const active = button.dataset.page === page;
      button.classList.toggle("active", active);
      if (active) button.setAttribute("aria-current","page");
      else button.removeAttribute("aria-current");
    });
    $("breadcrumb").textContent = pageTitles[page];
    closeMenu();
    if (updateHash) {
      const nextHash = page === "overview" ? "" : `#${page}`;
      if (window.location.hash !== nextHash) window.history.replaceState(null,"",nextHash || window.location.pathname);
    }
    window.scrollTo({top:0,behavior:"smooth"});
  }

  function statusClass(status) {
    return status === "Running" ? "status-running" : status === "Paused" ? "status-paused" : "status-stopped";
  }

  function workspaceMarkup(item, compact = false) {
    return `<div class="workspace-item" role="button" tabindex="0" data-open-workspace="${escapeHTML(item.name)}">
      <div class="runtime-icon">${escapeHTML(item.kind)}</div>
      <div class="workspace-copy"><b>${escapeHTML(item.name)}</b><small>${escapeHTML(item.id)} · ${escapeHTML(item.runtime)}</small></div>
      <span class="status-badge ${statusClass(item.status)}">${escapeHTML(item.status)}</span>
      ${compact ? "" : '<span class="row-arrow">›</span>'}
    </div>`;
  }

  function activityMarkup(item, timeline = false) {
    if (timeline) return `<div class="timeline-entry"><span class="timeline-point ${item.tone || ""}">${escapeHTML(item.kind)}</span><div><b>${escapeHTML(item.title)}</b><p>${escapeHTML(item.detail)}</p><small>${escapeHTML(item.time)}</small></div></div>`;
    return `<div class="activity-row"><span class="activity-marker ${item.tone || ""}">${escapeHTML(item.kind)}</span><div class="activity-copy"><b>${escapeHTML(item.title)}</b><small>${escapeHTML(item.detail)}</small></div><span class="activity-time">${escapeHTML(item.time)}</span></div>`;
  }

  function renderWorkspaceLists() {
    $("overviewWorkspaceList").innerHTML = workspaceData.slice(0,3).map((item) => workspaceMarkup(item)).join("");
    renderWorkspaceTable();
  }

  function renderWorkspaceTable(query = "") {
    const normalized = query.trim().toLowerCase();
    const filtered = workspaceData.filter((item) => [item.name,item.id,item.runtime,item.status].join(" ").toLowerCase().includes(normalized));
    $("workspaceTable").innerHTML = filtered.length ? filtered.map((item) => `<tr>
      <td><strong>${escapeHTML(item.name)}</strong><small>${escapeHTML(item.id)}</small></td>
      <td>${escapeHTML(item.runtime)}</td><td><span class="status-badge ${statusClass(item.status)}">${escapeHTML(item.status)}</span></td>
      <td>${escapeHTML(item.cpu)} · ${escapeHTML(item.memory)}</td><td>${escapeHTML(item.updated)}</td>
      <td><button class="table-open" data-open-workspace="${escapeHTML(item.name)}">Inspect</button></td></tr>`).join("") : '<tr><td colspan="6">No matching workspaces in this preview.</td></tr>';
    $("resultCount").textContent = `${filtered.length} workspace${filtered.length === 1 ? "" : "s"}`;
  }

  function openWorkspace(name) {
    const item = workspaceData.find((entry) => entry.name === name);
    if (!item) return;
    currentWorkspace = item;
    $("detailName").textContent = item.name;
    $("detailMeta").textContent = `${item.id} · ${item.runtime}`;
    $("detailStatus").textContent = item.status;
    $("detailCpu").textContent = item.cpu;
    $("detailMemory").textContent = item.memory;
    $("detailRuntime").textContent = item.runtime;
    showFile("README.md");
    switchTab("terminal");
    navigate("workspace-detail");
  }

  function switchTab(tab) {
    document.querySelectorAll("[data-tab]").forEach((button) => {
      const active = button.dataset.tab === tab;
      button.classList.toggle("active", active);
      button.setAttribute("aria-selected", String(active));
    });
    ["terminal","files","output","artifacts"].forEach((name) => $(`tab-${name}`).classList.toggle("hidden", name !== tab));
  }

  function showFile(name) {
    if (!Object.hasOwn(demoFiles,name)) return;
    $("fileTitle").textContent = name;
    $("fileContent").textContent = demoFiles[name];
    document.querySelectorAll("[data-file]").forEach((button) => button.classList.toggle("selected",button.dataset.file === name));
  }

  function terminalLine(value, className = "") {
    const line = document.createElement("p");
    line.textContent = value;
    if (className) line.className = className;
    $("terminalOutput").appendChild(line);
    $("terminalOutput").scrollTop = $("terminalOutput").scrollHeight;
  }

  function runPreviewCommand(rawCommand) {
    const command = rawCommand.trim().toLowerCase();
    if (!command) return;
    terminalLine(`demo@zen:~$ ${rawCommand}`,"terminal-command");
    if (command === "clear") {
      $("terminalOutput").replaceChildren();
      return;
    }
    const responses = {
      help:["Available preview commands:","help | pwd | ls | whoami | runtime | status | clear","All commands are simulated. Arbitrary execution is disabled."],
      pwd:["/workspace/demo"],
      ls:["README.md  main.py  requirements.txt  output/"],
      whoami:["demo-agent (illustrative identity)"],
      runtime:[currentWorkspace.runtime],
      status:[`Workspace: ${currentWorkspace.name}`,`Lifecycle: ${currentWorkspace.status}`,"Runtime connection: NOT CONNECTED"]
    };
    if (Object.hasOwn(responses,command)) responses[command].forEach((line) => terminalLine(line));
    else terminalLine("BLOCKED: command is not in the local preview allowlist.","terminal-error");
  }

  function closeMenu() {
    $("sidebar").classList.remove("open");
    $("mobileScrim").classList.remove("show");
  }

  document.querySelectorAll("[data-page]").forEach((button) => button.addEventListener("click",() => navigate(button.dataset.page)));
  document.querySelectorAll("[data-go]").forEach((button) => button.addEventListener("click",() => navigate(button.dataset.go)));
  $("menuButton").addEventListener("click",() => {
    $("sidebar").classList.toggle("open");
    $("mobileScrim").classList.toggle("show");
  });
  $("mobileScrim").addEventListener("click",closeMenu);
  $("createWorkspace").addEventListener("click",() => showToast("Workspace creation is unavailable: control-plane API is not connected."));
  $("workspaceSearch").addEventListener("input",(event) => renderWorkspaceTable(event.target.value));
  document.addEventListener("click",(event) => {
    const target = event.target.closest("[data-open-workspace]");
    if (target) openWorkspace(target.dataset.openWorkspace);
  });
  document.addEventListener("keydown",(event) => {
    if (event.key === "Escape") closeMenu();
    const target = event.target.closest("[data-open-workspace]");
    if (target && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      openWorkspace(target.dataset.openWorkspace);
    }
  });
  document.querySelectorAll("[data-tab]").forEach((button) => button.addEventListener("click",() => switchTab(button.dataset.tab)));
  document.querySelectorAll("[data-file]").forEach((button) => button.addEventListener("click",() => showFile(button.dataset.file)));
  $("terminalForm").addEventListener("submit",(event) => {
    event.preventDefault();
    const input = $("terminalCommand");
    runPreviewCommand(input.value);
    input.value = "";
    input.focus();
  });
  window.addEventListener("hashchange",() => {
    const page = window.location.hash.slice(1);
    navigate(pages.includes(page) ? page : "overview",false);
  });

  $("overviewActivityList").innerHTML = activityData.slice(0,3).map((item) => activityMarkup(item)).join("");
  $("fullActivityList").innerHTML = activityData.map((item) => activityMarkup(item,true)).join("");
  renderWorkspaceLists();
  showFile("README.md");
  $("localDate").textContent = new Intl.DateTimeFormat("id-ID",{day:"2-digit",month:"short",year:"numeric"}).format(new Date());
  const initialPage = window.location.hash.slice(1);
  navigate(pages.includes(initialPage) ? initialPage : "overview",false);
})();