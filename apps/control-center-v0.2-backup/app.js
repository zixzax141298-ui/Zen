(() => {
  "use strict";

  const pages = [
    "overview", "workspaces", "activity", "templates",
    "security", "resources", "audit", "settings",
    "workspace-detail", "agent-control", "planner"
  ];

  const titles = {
    overview: "Overview",
    workspaces: "Workspaces",
    activity: "Execution activity",
    templates: "Templates",
    security: "Security center",
    resources: "Resource & cost",
    audit: "Audit trail",
    settings: "Settings",
    "workspace-detail": "Live Workspace",
    "agent-control": "Agent Control",
    planner: "Adaptive Planner"
  };

  const workspaces = {
    "agent-analysis-01": {
      id: "ws_demo_8f21", runtime: "Python 3.12",
      status: "Running", cpu: "2 vCPU", memory: "4 GiB"
    },
    "code-interpreter": {
      id: "ws_demo_4a92", runtime: "Node.js 22",
      status: "Paused", cpu: "2 vCPU", memory: "2 GiB"
    },
    "build-worker-03": {
      id: "ws_demo_1c73", runtime: "Rust stable",
      status: "Stopped", cpu: "2.5 vCPU", memory: "4 GiB"
    }
  };

  const files = {
    "README.md": "# Demo workspace\n\nThis is illustrative content.\n\nNo real workspace filesystem is connected.",
    "main.py": 'def main():\n    print("ZEN demo workspace")\n\nif __name__ == "__main__":\n    main()\n',
    "requirements.txt": "# Illustrative dependencies\n# No packages are installed by this preview.",
    "output/result.json": '{\n  "status": "DEMO",\n  "execution_verified": false,\n  "source": "local-preview"\n}'
  };

  const sidebar = document.getElementById("sidebar");
  const breadcrumb = document.getElementById("breadcrumb");
  const toast = document.getElementById("toast");
  const terminalOutput = document.getElementById("terminal-output");

  let currentWorkspace = "agent-analysis-01";
  let toastTimer;

  function showToast(message) {
    toast.textContent = message;
    toast.classList.add("show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toast.classList.remove("show"), 2800);
  }

  function navigate(page) {
    if (!pages.includes(page)) return;

    pages.forEach(name => {
      document.getElementById(name).classList.toggle("hidden", name !== page);
    });

    document.querySelectorAll("[data-page]").forEach(button => {
      button.classList.toggle("active", button.dataset.page === page);
    });

    breadcrumb.textContent = titles[page];
    sidebar.classList.remove("open");

    const hash = page === "overview" ? "" : `#${page}`;
    if (window.location.hash !== hash) {
      window.history.replaceState(null, "", hash || window.location.pathname);
    }

    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function openWorkspace(name) {
    const item = workspaces[name];
    if (!item) return;

    currentWorkspace = name;
    document.getElementById("workspace-title").textContent = name;
    document.getElementById("workspace-subtitle").textContent =
      `${item.id} · ${item.runtime}`;
    document.getElementById("detail-status").textContent = item.status;
    document.getElementById("detail-cpu").textContent = item.cpu;
    document.getElementById("detail-memory").textContent = item.memory;
    document.getElementById("detail-runtime").textContent =
      item.runtime.split(" ")[0];

    navigate("workspace-detail");
    showFile("README.md");
    switchTab("terminal");
  }

  function switchTab(name) {
    document.querySelectorAll("[data-tab]").forEach(button => {
      button.classList.toggle("active", button.dataset.tab === name);
    });

    document.querySelectorAll(".live-view").forEach(view => {
      view.classList.toggle("hidden", view.id !== `tab-${name}`);
    });
  }

  function showFile(name) {
    if (!Object.hasOwn(files, name)) return;

    document.getElementById("file-title").textContent = name;
    document.getElementById("file-body").textContent = files[name];

    document.querySelectorAll("[data-file]").forEach(button => {
      button.classList.toggle("active", button.dataset.file === name);
    });
  }

  function terminalLine(text, className = "") {
    const line = document.createElement("p");
    line.textContent = text;
    if (className) line.className = className;
    terminalOutput.appendChild(line);
    terminalOutput.scrollTop = terminalOutput.scrollHeight;
  }

  function runDemoCommand(command) {
    const normalized = command.trim().toLowerCase();
    if (!normalized) return;

    terminalLine(`demo@zen:~$ ${command}`, "command");

    const responses = {
      help: [
        "Available preview commands:",
        "help | pwd | ls | whoami | runtime | status | clear",
        "All commands are simulated. Arbitrary execution is disabled."
      ],
      pwd: ["/workspace/demo"],
      ls: ["README.md  main.py  requirements.txt  output/"],
      whoami: ["demo-agent (illustrative identity)"],
      runtime: [workspaces[currentWorkspace].runtime],
      status: [
        `Workspace: ${currentWorkspace}`,
        `Lifecycle: ${workspaces[currentWorkspace].status}`,
        "Actual runtime connection: NOT CONNECTED"
      ]
    };

    if (normalized === "clear") {
      terminalOutput.replaceChildren();
      return;
    }

    if (Object.hasOwn(responses, normalized)) {
      responses[normalized].forEach(line => terminalLine(line, "success"));
    } else {
      terminalLine(
        "BLOCKED: command is not in the local preview allowlist.",
        "error"
      );
    }
  }

  function updatePlanner(type) {
    const profiles = {
      general: {
        runtime: "Python 3.12", cpu: "2 vCPU", memory: "4 GiB",
        network: "Restricted",
        reason: "Balanced profile for ordinary coding and testing."
      },
      data: {
        runtime: "Python 3.12", cpu: "4 vCPU", memory: "8 GiB",
        network: "Restricted",
        reason: "Illustrative memory-oriented profile for data processing."
      },
      build: {
        runtime: "Rust stable", cpu: "4 vCPU", memory: "8 GiB",
        network: "Dependency allowlist",
        reason: "Illustrative CPU-oriented build profile."
      },
      agent: {
        runtime: "ZEN Native (planned)", cpu: "2 vCPU", memory: "4 GiB",
        network: "Policy controlled",
        reason: "Illustrative profile for multi-step agent workflows."
      }
    };

    const profile = profiles[type] || profiles.general;
    document.getElementById("plan-runtime").textContent = profile.runtime;
    document.getElementById("plan-cpu").textContent = profile.cpu;
    document.getElementById("plan-memory").textContent = profile.memory;
    document.getElementById("plan-network").textContent = profile.network;
    document.getElementById("plan-reason").textContent = profile.reason;
  }

  document.querySelectorAll("[data-page]").forEach(button => {
    button.addEventListener("click", () => navigate(button.dataset.page));
  });

  document.querySelectorAll("[data-goto]").forEach(button => {
    button.addEventListener("click", () => navigate(button.dataset.goto));
  });

  document.getElementById("menu").addEventListener("click", () => {
    sidebar.classList.toggle("open");
  });

  document.querySelectorAll("[data-demo]").forEach(button => {
    button.addEventListener("click", () => {
      showToast("Workspace creation is not connected in this preview.");
    });
  });

  document.querySelectorAll("[data-demo-action]").forEach(button => {
    button.addEventListener("click", () => {
      showToast("Approval workflow preview only. No permission was granted.");
    });
  });

  document.querySelectorAll("#overview tbody tr, #workspaceRows tr").forEach(row => {
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    row.setAttribute("aria-label", "Open workspace details");

    const name = row.querySelector("td b")?.textContent.trim();
    row.addEventListener("click", () => openWorkspace(name));
    row.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openWorkspace(name);
      }
    });
  });

  document.querySelectorAll("[data-tab]").forEach(button => {
    button.addEventListener("click", () => switchTab(button.dataset.tab));
  });

  document.querySelectorAll("[data-file]").forEach(button => {
    button.addEventListener("click", () => showFile(button.dataset.file));
  });

  document.getElementById("terminal-form").addEventListener("submit", event => {
    event.preventDefault();
    const input = document.getElementById("terminal-command");
    runDemoCommand(input.value);
    input.value = "";
    input.focus();
  });

  document.getElementById("search").addEventListener("input", event => {
    const query = event.target.value.toLowerCase();

    document.querySelectorAll("#workspaceRows tr").forEach(row => {
      row.classList.toggle(
        "hidden",
        !row.textContent.toLowerCase().includes(query)
      );
    });
  });

  document.getElementById("task-type").addEventListener("change", event => {
    updatePlanner(event.target.value);
  });

  document.addEventListener("keydown", event => {
    if (event.key === "Escape") sidebar.classList.remove("open");
  });

  window.addEventListener("hashchange", () => {
    const page = window.location.hash.slice(1);
    if (pages.includes(page)) navigate(page);
  });

  const initialPage = window.location.hash.slice(1);
  if (pages.includes(initialPage)) navigate(initialPage);
  updatePlanner("general");
  showFile("README.md");
})();
