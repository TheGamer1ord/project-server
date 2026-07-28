(() => {
  const state = {
    root: 0,
    path: "",
  };

  const fileBody = document.getElementById("fileBody");
  const crumbs = document.getElementById("crumbs");
  const tunnelHint = document.getElementById("tunnelHint");
  const uploadInput = document.getElementById("uploadInput");
  const mkdirBtn = document.getElementById("mkdirBtn");

  function esc(s) {
    return String(s)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  async function refreshStatus() {
    try {
      const res = await fetch("/api/status");
      const data = await res.json();
      const url = data.tunnel && data.tunnel.url;
      if (url) {
        tunnelHint.innerHTML = `Public: <a href="${esc(url)}" target="_blank" rel="noopener">${esc(url)}</a>`;
      } else {
        tunnelHint.textContent = `Local access on port ${data.port}`;
      }
    } catch {
      tunnelHint.textContent = "Status unavailable";
    }
  }

  function setActiveRoot() {
    document.querySelectorAll(".root-btn").forEach((btn) => {
      btn.classList.toggle("active", Number(btn.dataset.root) === state.root);
    });
  }

  async function loadList() {
    setActiveRoot();
    fileBody.innerHTML = `<tr><td colspan="4" class="muted">Loading…</td></tr>`;
    const qs = new URLSearchParams({ root: String(state.root), path: state.path });
    const res = await fetch(`/api/list?${qs}`);
    if (res.status === 401) {
      location.href = "/login";
      return;
    }
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      fileBody.innerHTML = `<tr><td colspan="4">${esc(err.detail || "Failed to list")}</td></tr>`;
      return;
    }
    const data = await res.json();
    renderCrumbs(data);
    if (!data.entries.length) {
      fileBody.innerHTML = `<tr><td colspan="4" class="muted">Empty folder</td></tr>`;
      return;
    }
    fileBody.innerHTML = data.entries
      .map((e) => {
        const open = e.is_dir
          ? `<button class="linkish" data-open="${esc(e.rel)}">${esc(e.name)}</button>`
          : `<span>${esc(e.name)}</span>`;
        const badge = e.is_dir ? `<span class="badge">DIR</span>` : "";
        const dl = e.is_dir
          ? ""
          : `<a class="icon-btn" href="/api/download?root=${state.root}&path=${encodeURIComponent(e.rel)}">Download</a>`;
        return `<tr>
          <td><div class="name-cell">${badge}${open}</div></td>
          <td class="muted">${esc(e.size_h || "—")}</td>
          <td class="muted">${esc(e.mtime)}</td>
          <td><div class="row-actions">${dl}
            <button class="icon-btn danger" data-del="${esc(e.rel)}">Delete</button>
          </div></td>
        </tr>`;
      })
      .join("");

    fileBody.querySelectorAll("[data-open]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.path = btn.getAttribute("data-open") || "";
        loadList();
      });
    });
    fileBody.querySelectorAll("[data-del]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const rel = btn.getAttribute("data-del");
        if (!rel || !confirm(`Delete "${rel}"?`)) return;
        const body = new FormData();
        body.set("root", String(state.root));
        body.set("path", rel);
        const r = await fetch("/api/delete", { method: "POST", body });
        if (!r.ok) {
          const err = await r.json().catch(() => ({}));
          alert(err.detail || "Delete failed");
          return;
        }
        loadList();
      });
    });
  }

  function renderCrumbs(data) {
    const bits = [
      `<button type="button" data-crumb="">Root</button>`,
    ];
    for (const c of data.crumbs || []) {
      bits.push(`<span>/</span>`);
      bits.push(`<button type="button" data-crumb="${esc(c.path)}">${esc(c.name)}</button>`);
    }
    crumbs.innerHTML = bits.join("");
    crumbs.querySelectorAll("[data-crumb]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.path = btn.getAttribute("data-crumb") || "";
        loadList();
      });
    });
  }

  document.querySelectorAll(".root-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.root = Number(btn.dataset.root);
      state.path = "";
      loadList();
    });
  });

  uploadInput.addEventListener("change", async () => {
    const file = uploadInput.files && uploadInput.files[0];
    if (!file) return;
    const body = new FormData();
    body.set("root", String(state.root));
    body.set("path", state.path);
    body.set("file", file);
    tunnelHint.textContent = `Uploading ${file.name}…`;
    const res = await fetch("/api/upload", { method: "POST", body });
    uploadInput.value = "";
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      alert(err.detail || "Upload failed");
    }
    await refreshStatus();
    loadList();
  });

  mkdirBtn.addEventListener("click", async () => {
    const name = prompt("Folder name");
    if (!name) return;
    const body = new FormData();
    body.set("root", String(state.root));
    body.set("path", state.path);
    body.set("name", name);
    const res = await fetch("/api/mkdir", { method: "POST", body });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      alert(err.detail || "Could not create folder");
      return;
    }
    loadList();
  });

  refreshStatus();
  loadList();
  setInterval(refreshStatus, 5000);
})();
