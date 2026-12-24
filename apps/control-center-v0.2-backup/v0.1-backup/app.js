(() => {
  "use strict";

  const pages = [
    "overview", "workspaces", "activity", "templates",
    "security", "resources", "audit", "settings"
  ];

  const titles = {
    overview: "Overview",
    workspaces: "Workspaces",
    activity: "Execution activity",
    templates: "Templates",
    security: "Security center",
    resources: "Resource & cost",
    audit: "Audit trail",
    settings: "Settings"
  };

  const sidebar = document.getElementById("sidebar");
  const breadcrumb = document.getElementById("breadcrumb");
  const toast = document.getElementById("toast");

  function showToast(message) {
    toast.textContent = message;
    toast.classList.add("show");

    window.clearTimeout(showToast.timer);
    showToast.timer = window.setTimeout(() => {
      toast.classList.remove("show");
    }, 2500);
  }

  function navigate(page) {
    if (!pages.includes(page)) return;

    pages.forEach(name => {
      document.getElementById(name).classList.toggle(
        "hidden",
        name !== page
      );
    });

    document.querySelectorAll("[data-page]").forEach(button => {
      button.classList.toggle("active", button.dataset.page === page);
    });

    breadcrumb.textContent = titles[page];
    sidebar.classList.remove("open");
    window.scrollTo({ top: 0, behavior: "smooth" });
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
      showToast("Workspace creation is disabled in this offline preview.");
    });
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

  document.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      sidebar.classList.remove("open");
    }
  });
})();
