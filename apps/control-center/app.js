(() => {
  "use strict";

  const workspaces = [
    {id:"ws-001",name:"Research Workspace",description:"Research and document analysis",status:"Running",runtime:"Python 3.12",cpu:4,memory:4,consumed:2.8,storage:18,last:"2 min ago",template:"Python Research",created:"25 Dec 2026"},
    {id:"ws-002",name:"Code Interpreter",description:"Code execution and validation tasks",status:"Running",runtime:"Python 3.12",cpu:2,memory:2,consumed:1.4,storage:12,last:"8 min ago",template:"Python Minimal",created:"24 Dec 2026"},
    {id:"ws-003",name:"Data Analysis Lab",description:"Tabular data exploration",status:"Paused",runtime:"Python 3.11",cpu:2,memory:4,consumed:2.2,storage:12,last:"1 hour ago",template:"Data Science",created:"23 Dec 2026"}
  ];

  const events = [
    {icon:"✓",title:"Execution completed",detail:"Research Workspace · task-8f31",time:"2 min ago",actor:"system",action:"Execution completed",resource:"task-8f31",result:"SUCCESS"},
    {icon:"Ⅱ",title:"Workspace paused",detail:"Data Analysis Lab · manual action (demo)",time:"18 min ago",actor:"Zen Admin",action:"Workspace paused",resource:"ws-003",result:"SUCCESS"},
    {icon:"＋",title:"Workspace created",detail:"Code Interpreter · Python Minimal",time:"Yesterday",actor:"Zen Admin",action:"Workspace created",resource:"ws-002",result:"SUCCESS"},
    {icon:"↻",title:"Environment initialized",detail:"Research Workspace · Python 3.12",time:"Yesterday",actor:"system",action:"Environment initialized",resource:"ws-001",result:"SUCCESS"},
    {icon:"!",title:"Policy check unavailable",detail:"No connected runtime evidence source",time:"Yesterday",actor:"system",action:"Evidence source unavailable",resource:"security-preview",result:"UNKNOWN"}
  ];

  const demoFiles = {
    "README.md":"# Research Workspace\n\nThis is illustrative preview content.\n\n- Runtime: Python 3.12\n- Purpose: research and document analysis\n- Environment: local demo only\n\nNo real filesystem or runtime is connected.",
    "main.py":"def analyze(items):\n    \"\"\"Return a simple summary for demo purposes.\"\"\"\n    return {\n        \"count\": len(items),\n        \"total\": sum(items),\n    }\n\nif __name__ == \"__main__\":\n    print(analyze([2, 4, 6]))\n",
    "requirements.txt":"# Illustrative dependency list\npandas==2.2.3\nnumpy==2.1.3\n",
    "result.json":"{\n  \"status\": \"demo\",\n  \"records_processed\": 3,\n  \"verified\": false\n}\n"
  };

  const templates = [
    {icon:"⌘",name:"Python Minimal",desc:"Lightweight Python environment for simple scripts and utility tasks.",runtime:"Python 3.12",cpu:"1–2 vCPU",memory:"2–4 GiB"},
    {icon:"▤",name:"Python Research",desc:"General-purpose workspace for research, document processing, and analysis.",runtime:"Python 3.12",cpu:"2–4 vCPU",memory:"4–8 GiB"},
    {icon:"▥",name:"Data Science",desc:"Illustrative data analysis profile with common scientific libraries.",runtime:"Python 3.11",cpu:"2–4 vCPU",memory:"4–8 GiB"}
  ];

  const securityControls = [
    ["Process isolation","Boundary between host processes and workload processes."],
    ["Filesystem isolation","Workspace filesystem scope and mount restrictions."],
    ["Network isolation","Egress and ingress policy enforcement."],
    ["Resource limits","CPU, memory, process, and storage enforcement."],
    ["Secret isolation","Credential exposure and secret-access controls."],
    ["Cleanup verification","Evidence that workload processes and resources are removed."]
  ];

  const $ = (selector, root=document) => root.querySelector(selector);
  const $$ = (selector, root=document) => [...root.querySelectorAll(selector)];
  let selectedWorkspace = workspaces[0].id;
  let selectedFile = "README.md";
  let toastTimer;

  function escapeHTML(value) {
    return String(value).replace(/[&<>"']/g, char => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[char]));
  }
  function statusKey(status) {
    const normalized = String(status || "").trim().toLowerCase();
    if (normalized === "running") return "running";
    if (normalized === "paused") return "paused";
    if (normalized === "stopped" || normalized === "terminated") return "stopped";
    if (normalized === "failed" || normalized === "error") return "failed";
    return "unknown";
  }
  function statusLabel(status) {
    const key = statusKey(status);
    if (key === "unknown") return "Unknown";
    if (key === "failed") return "Failed";
    if (key === "stopped") return "Stopped";
    return key[0].toUpperCase() + key.slice(1);
  }
  function statusChip(status) {
    const key = statusKey(status);
    return `<span class="status-chip ${key}">${escapeHTML(statusLabel(status))}</span>`;
  }
  function workspaceIcon(name) {
    return name.includes("Research") ? "⌕" : name.includes("Code") ? "</>" : "▥";
  }
  function workspaceRow(item) {
    return `<tr><td><div class="workspace-name"><span class="workspace-symbol">${workspaceIcon(item.name)}</span><span><strong>${escapeHTML(item.name)}</strong><small>${escapeHTML(item.id)}</small></span></div></td><td>${statusChip(item.status)}</td><td>${escapeHTML(item.runtime)}</td><td>${item.memory} GiB</td><td>${escapeHTML(item.last)}</td><td><button class="row-action" data-open-workspace="${item.id}">Inspect →</button></td></tr>`;
  }
  function activityMarkup(item) {
    return `<div class="activity-item"><span class="activity-marker">${escapeHTML(item.icon)}</span><div class="activity-copy"><strong>${escapeHTML(item.title)}</strong><small>${escapeHTML(item.detail)}</small></div><span class="activity-time">${escapeHTML(item.time)}</span></div>`;
  }
  function showToast(message) {
    const toast = $("#toast");
    toast.textContent = message;
    toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove("show"), 2600);
  }
  function navigate(page) {
    $$(".page").forEach(section => section.classList.toggle("active", section.id === `page-${page}`));
    $$(".nav-link[data-page]").forEach(button => button.classList.toggle("active", button.dataset.page === page));
    const active = $(`.nav-link[data-page="${page}"]`);
    $("#breadcrumbCurrent").textContent = active ? active.textContent.trim() : "Workspace detail";
    closeMobileNav();
    window.scrollTo({top:0,behavior:"smooth"});
  }
  function openWorkspace(id) {
    const item = workspaces.find(workspace => workspace.id === id);
    if (!item) return;
    selectedWorkspace = id;
    $("#detailTitle").textContent = item.name;
    $("#detailSubtitle").textContent = `${item.description} · ${item.id}`;
    $("#detailStatus").innerHTML = statusChip(item.status);
    $("#detailPauseBtn").textContent = item.status === "Paused" ? "Resume (demo)" : "Pause (demo)";
    $("#workspaceInfo").innerHTML = [
      ["Workspace ID",item.id],["Runtime",item.runtime],["CPU allocation",`${item.cpu} vCPU`],
      ["Memory allocated",`${item.memory} GiB`],["Memory consumed",`${item.consumed} GiB`],
      ["Storage allocated",`${item.storage} GiB`],["Template",item.template],["Created",item.created]
    ].map(([key,value]) => `<div><dt>${escapeHTML(key)}</dt><dd>${escapeHTML(value)}</dd></div>`).join("");
    renderFiles();
    renderDetailTab("output");
    $("#terminalOutput").innerHTML = "<p>ZEN local preview terminal</p><p>Commands: help, ls, pwd, whoami, status, cat README.md</p>";
    navigate("workspace-detail");
  }
  function renderFiles() {
    $("#demoFileList").innerHTML = Object.keys(demoFiles).map(name =>
      `<button class="file-entry ${name === selectedFile ? "active" : ""}" data-file="${escapeHTML(name)}">▤ &nbsp;${escapeHTML(name)}</button>`
    ).join("");
    $("#previewFileName").textContent = selectedFile;
    $("#demoFileContent").textContent = demoFiles[selectedFile] || "No preview available.";
  }
  function renderDetailTab(tab) {
    $$(".tab").forEach(button => {
      const active = button.dataset.detailTab === tab;
      button.classList.toggle("active", active);
      button.setAttribute("aria-selected", String(active));
    });
    $("#detailTabContent").textContent = tab === "output"
      ? "Illustrative execution output\n\nNo workload has been executed by this frontend preview.\nRuntime evidence: UNKNOWN"
      : "Artifacts\n\nNo real artifacts are attached.\nThis section is a static interaction preview.";
  }
  function renderWorkspaces() {
    const query = $("#workspaceSearch").value.trim().toLowerCase();
    const status = $("#workspaceStatusFilter").value;
    const filtered = workspaces.filter(item =>
      (status === "all" || item.status === status) &&
      `${item.name} ${item.id} ${item.description}`.toLowerCase().includes(query)
    );
    $("#workspaceCount").textContent = `${filtered.length} workspace${filtered.length === 1 ? "" : "s"}`;
    $("#workspaceGrid").innerHTML = filtered.length ? filtered.map(item => `
      <article class="workspace-card">
        <div class="workspace-card-head"><span class="workspace-symbol">${workspaceIcon(item.name)}</span>${statusChip(item.status)}</div>
        <h3>${escapeHTML(item.name)}</h3><p>${escapeHTML(item.description)}</p>
        <div class="workspace-card-meta"><span>Runtime<br><strong>${escapeHTML(item.runtime)}</strong></span><span>Memory<br><strong>${item.memory} GiB</strong></span><span>CPU<br><strong>${item.cpu} vCPU</strong></span></div>
        <button class="card-open" data-open-workspace="${item.id}">Inspect workspace →</button>
      </article>`).join("") : `<div class="empty-state">No workspace matches your search.</div>`;
  }
  function renderStaticSections() {
    $("#overviewWorkspaceRows").innerHTML = workspaces.map(workspaceRow).join("");
    $("#overviewActivity").innerHTML = events.slice(0,3).map(activityMarkup).join("");
    $("#fullActivity").innerHTML = events.map(activityMarkup).join("");
    $("#templateGrid").innerHTML = templates.map(item => `<article class="template-card"><span class="template-icon">${escapeHTML(item.icon)}</span><h3>${escapeHTML(item.name)}</h3><p>${escapeHTML(item.desc)}</p><div class="template-meta"><span>${escapeHTML(item.runtime)}</span><span>${escapeHTML(item.cpu)}</span><span>${escapeHTML(item.memory)}</span></div></article>`).join("");
    $("#securityGrid").innerHTML = securityControls.map(([name,desc]) => `<article class="security-card"><span class="security-icon">⬡</span><div><h3>${escapeHTML(name)}</h3><p>${escapeHTML(desc)}</p><span class="unknown-pill">UNKNOWN · NO EVIDENCE</span></div></article>`).join("");
    $("#resourceRows").innerHTML = workspaces.map(item => `<tr><td>${escapeHTML(item.name)}</td><td>${item.cpu} vCPU</td><td>${item.memory} GiB</td><td>${item.consumed} GiB</td><td>${item.storage} GiB</td></tr>`).join("");
    $("#auditRows").innerHTML = events.map(item => `<tr><td>${escapeHTML(item.time)}</td><td>${escapeHTML(item.actor)}</td><td>${escapeHTML(item.action)}</td><td>${escapeHTML(item.resource)}</td><td>${escapeHTML(item.result)}</td></tr>`).join("");
  }
  function closeMobileNav() {
    $("#sidebar").classList.remove("open");
    $("#mobileScrim").classList.remove("show");
    $("#menuToggle").setAttribute("aria-expanded","false");
  }
  function runSimulatedCommand(command) {
    const output = $("#terminalOutput");
    const line = document.createElement("p");
    line.className = "command";
    line.textContent = `$ ${command}`;
    output.appendChild(line);
    const normalized = command.trim();
    const parts = normalized.split(/\s+/);
    const base = parts[0] || "";
    const responses = {
      help:"Allowed commands: help, ls, pwd, whoami, status, cat README.md",
      ls:"README.md  main.py  requirements.txt  result.json",
      pwd:"/workspace (simulated)",
      whoami:"zen-agent (simulated identity)",
      status:`Workspace: ${selectedWorkspace}\nStatus: preview only\nRuntime evidence: UNKNOWN`
    };
    let response = "";
    if (!normalized) return;
    if (base === "cat" && parts.length === 2 && parts[1] === "README.md") response = demoFiles["README.md"];
    else if (Object.prototype.hasOwnProperty.call(responses,base) && parts.length === 1) response = responses[base];
    else response = "BLOCKED: command is not in the local preview allowlist. No shell or code execution is available.";
    const result = document.createElement("p");
    result.className = response.startsWith("BLOCKED") ? "blocked" : "";
    result.textContent = response;
    output.appendChild(result);
    output.scrollTop = output.scrollHeight;
  }

  document.addEventListener("click", event => {
    const pageButton = event.target.closest("[data-page]");
    if (pageButton) { navigate(pageButton.dataset.page); return; }
    const goButton = event.target.closest("[data-go]");
    if (goButton) { navigate(goButton.dataset.go); return; }
    const openButton = event.target.closest("[data-open-workspace]");
    if (openButton) { openWorkspace(openButton.dataset.openWorkspace); return; }
    const fileButton = event.target.closest("[data-file]");
    if (fileButton) { selectedFile = fileButton.dataset.file; renderFiles(); return; }
    const tabButton = event.target.closest("[data-detail-tab]");
    if (tabButton) { renderDetailTab(tabButton.dataset.detailTab); }
  });
  $("#workspaceSearch").addEventListener("input",renderWorkspaces);
  $("#workspaceStatusFilter").addEventListener("change",renderWorkspaces);
  $("#menuToggle").addEventListener("click",() => {
    const open = $("#sidebar").classList.toggle("open");
    $("#mobileScrim").classList.toggle("show",open);
    $("#menuToggle").setAttribute("aria-expanded",String(open));
  });
  $("#mobileScrim").addEventListener("click",closeMobileNav);
  $("#terminalForm").addEventListener("submit",event => {
    event.preventDefault();
    const input = $("#terminalInput");
    runSimulatedCommand(input.value);
    input.value = "";
    input.focus();
  });
  $("#detailPauseBtn").addEventListener("click",() => showToast("Demo interaction only — workspace state is not changed."));
  $("#newWorkspaceBtn").addEventListener("click",() => showToast("Workspace creation is not connected in this frontend preview."));
  renderStaticSections();
  renderWorkspaces();
  renderFiles();
  renderDetailTab("output");
})();