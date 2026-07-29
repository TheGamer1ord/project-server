(() => {
  const state = {
    root: 0,
    path: "",
    entries: [],
    nameMode: "file",
    renamePath: "",
    editorPath: "",
    editorDirty: false,
    locations: [{ root: 0, path: "" }],
    locationIndex: 0,
    imageItems: [],
    imageIndex: -1,
    archivePath: "",
    archiveEntries: [],
  };

  const $ = (id) => document.getElementById(id);
  const fileBody = $("fileBody");
  const crumbs = $("crumbs");
  const tunnelHint = $("tunnelHint");
  const uploadInput = $("uploadInput");
  const searchInput = $("searchInput");
  const folderSummary = $("folderSummary");
  const dropZone = $("dropZone");
  const dropOverlay = $("dropOverlay");

  function esc(value) {
    return String(value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  async function api(url, options) {
    const response = await fetch(url, options);
    if (response.status === 401) {
      location.href = "/login";
      throw new Error("Your session expired");
    }
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || `Request failed (${response.status})`);
    }
    const type = response.headers.get("content-type") || "";
    return type.includes("application/json") ? response.json() : response;
  }

  function toast(message, kind = "success") {
    const item = document.createElement("div");
    item.className = `toast ${kind}`;
    item.textContent = message;
    $("toastStack").appendChild(item);
    requestAnimationFrame(() => item.classList.add("show"));
    setTimeout(() => {
      item.classList.remove("show");
      setTimeout(() => item.remove(), 250);
    }, 3200);
  }

  async function refreshStatus() {
    try {
      const data = await api("/api/status");
      const url = data.tunnel && data.tunnel.url;
      if (url) {
        tunnelHint.innerHTML = `<span class="status-dot online"></span> Public link active · <a href="${esc(url)}" target="_blank" rel="noopener">open</a>`;
      } else {
        tunnelHint.innerHTML = `<span class="status-dot"></span> Local access · port ${esc(data.port)}`;
      }
    } catch {
      tunnelHint.textContent = "Status unavailable";
    }
  }

  function setActiveRoot() {
    document.querySelectorAll(".root-btn").forEach((button) => {
      button.classList.toggle("active", Number(button.dataset.root) === state.root);
    });
  }

  function updateHistoryButtons() {
    $("previousBtn").disabled = state.locationIndex <= 0;
    $("nextBtn").disabled = state.locationIndex >= state.locations.length - 1;
  }

  function navigate(root, path, addToHistory = true) {
    const destination = { root: Number(root), path: path || "" };
    const current = state.locations[state.locationIndex];
    if (
      addToHistory &&
      (!current || current.root !== destination.root || current.path !== destination.path)
    ) {
      state.locations = state.locations.slice(0, state.locationIndex + 1);
      state.locations.push(destination);
      state.locationIndex = state.locations.length - 1;
    }
    state.root = destination.root;
    state.path = destination.path;
    searchInput.value = "";
    updateHistoryButtons();
    loadList();
  }

  function moveInHistory(direction) {
    const nextIndex = state.locationIndex + direction;
    if (nextIndex < 0 || nextIndex >= state.locations.length) return;
    state.locationIndex = nextIndex;
    const destination = state.locations[state.locationIndex];
    state.root = destination.root;
    state.path = destination.path;
    searchInput.value = "";
    updateHistoryButtons();
    loadList();
  }

  function fileIcon(entry) {
    if (entry.is_dir) return '<span class="file-icon folder">▰</span>';
    if (entry.is_archive) return '<span class="file-icon archive">ZIP</span>';
    if ((entry.mime || "").startsWith("image/")) return '<span class="file-icon image">▧</span>';
    if (entry.editable) return '<span class="file-icon text">≡</span>';
    return '<span class="file-icon">◇</span>';
  }

  function renderEntries() {
    const query = searchInput.value.trim().toLowerCase();
    const entries = state.entries.filter((entry) =>
      entry.name.toLowerCase().includes(query),
    );
    folderSummary.textContent = query
      ? `${entries.length} of ${state.entries.length} items`
      : `${state.entries.length} ${state.entries.length === 1 ? "item" : "items"}`;

    if (!entries.length) {
      fileBody.innerHTML = `<tr><td colspan="4"><div class="empty-state">
        <span>${query ? "⌕" : "◇"}</span>
        <strong>${query ? "No matching files" : "This folder is empty"}</strong>
        <small>${query ? "Try a different search" : "Upload a file or create something new"}</small>
      </div></td></tr>`;
      return;
    }

    fileBody.innerHTML = entries.map((entry) => {
      const openLabel = entry.is_dir
        ? "Open folder"
        : entry.is_archive
          ? "Browse compressed files"
          : entry.editable
            ? "Open editor"
            : "Open file";
      const download = entry.is_dir
        ? `<a class="action-btn download-btn" title="Download folder as ZIP" aria-label="Download ${esc(entry.name)} as ZIP"
          href="/api/download-folder?root=${state.root}&path=${encodeURIComponent(entry.rel)}">↓ <span>ZIP</span></a>`
        : `<a class="action-btn download-btn" title="Download" aria-label="Download ${esc(entry.name)}"
          href="/api/download?root=${state.root}&path=${encodeURIComponent(entry.rel)}">↓ <span>Download</span></a>`;
      return `<tr>
        <td>
          <button class="file-name" data-open="${esc(entry.rel)}" title="${openLabel}">
            ${fileIcon(entry)}
            <span><strong>${esc(entry.name)}</strong><small>${esc(entry.mime || "Folder")}</small></span>
          </button>
        </td>
        <td class="muted">${esc(entry.size_h || "—")}</td>
        <td class="muted">${esc(entry.mtime)}</td>
        <td>
          <div class="row-actions">
            ${download}
            <button class="action-btn" data-rename="${esc(entry.rel)}" data-name="${esc(entry.name)}" title="Rename" aria-label="Rename ${esc(entry.name)}">✎</button>
            <button class="action-btn danger" data-delete="${esc(entry.rel)}" data-name="${esc(entry.name)}" title="Delete" aria-label="Delete ${esc(entry.name)}">×</button>
          </div>
        </td>
      </tr>`;
    }).join("");
  }

  async function loadList() {
    setActiveRoot();
    fileBody.innerHTML = '<tr><td colspan="4"><div class="empty-state"><span class="spinner"></span><strong>Loading files…</strong></div></td></tr>';
    try {
      const qs = new URLSearchParams({ root: String(state.root), path: state.path });
      const data = await api(`/api/list?${qs}`);
      state.path = data.path;
      state.locations[state.locationIndex] = {
        root: state.root,
        path: data.path,
      };
      state.entries = data.entries;
      updateHistoryButtons();
      renderCrumbs(data);
      renderEntries();
    } catch (error) {
      fileBody.innerHTML = `<tr><td colspan="4"><div class="empty-state error-state"><strong>Could not load this folder</strong><small>${esc(error.message)}</small></div></td></tr>`;
    }
  }

  function renderCrumbs(data) {
    const rootName = (window.__ROOTS__[state.root] || {}).name || "Root";
    const parts = [`<button type="button" data-crumb="">${esc(rootName)}</button>`];
    for (const crumb of data.crumbs || []) {
      parts.push("<span>›</span>");
      parts.push(`<button type="button" data-crumb="${esc(crumb.path)}">${esc(crumb.name)}</button>`);
    }
    crumbs.innerHTML = parts.join("");
  }

  async function openEntry(rel) {
    const entry = state.entries.find((item) => item.rel === rel);
    if (!entry) return;
    if (entry.is_dir) {
      navigate(state.root, rel);
      closeSidebarOnMobile();
      return;
    }
    if (entry.is_archive) {
      await openArchive(entry);
      return;
    }
    if ((entry.mime || "").startsWith("image/")) {
      openImageViewer(rel);
      return;
    }
    if (entry.editable) {
      await openEditor(entry);
      return;
    }
    location.href = `/api/download?root=${state.root}&path=${encodeURIComponent(rel)}`;
  }

  function folderImages() {
    return state.entries
      .filter((item) => !item.is_dir && (item.mime || "").startsWith("image/"))
      .map((item) => ({
        key: item.rel,
        name: item.name,
        src: `/api/preview?root=${state.root}&path=${encodeURIComponent(item.rel)}`,
      }));
  }

  function openImageViewer(rel) {
    const images = folderImages();
    const index = images.findIndex((item) => item.key === rel);
    if (index < 0) return;
    state.imageItems = images;
    showImageAt(index);
    openModal("imageModal");
  }

  function showImageAt(index) {
    if (index < 0 || index >= state.imageItems.length) return;
    const item = state.imageItems[index];
    state.imageIndex = index;
    $("imageTitle").textContent = item.name;
    $("imageCounter").textContent = `${index + 1} of ${state.imageItems.length}`;
    $("imagePreview").src = item.src;
    $("imagePreview").alt = item.name;
    $("imagePrevBtn").disabled = state.imageItems.length < 2;
    $("imageNextBtn").disabled = state.imageItems.length < 2;
  }

  function stepImage(direction) {
    if ($("imageModal").hidden || state.imageItems.length < 2) return;
    const next = (state.imageIndex + direction + state.imageItems.length) % state.imageItems.length;
    showImageAt(next);
  }

  async function openArchive(entry) {
    state.archivePath = entry.rel;
    state.archiveEntries = [];
    $("archiveTitle").textContent = entry.name;
    $("archiveSummary").textContent = "Reading compressed files…";
    $("archiveSearchInput").value = "";
    $("archiveList").innerHTML = '<div class="empty-state"><span class="spinner"></span><strong>Opening ZIP…</strong></div>';
    const downloadQuery = new URLSearchParams({
      root: String(state.root),
      path: entry.rel,
    });
    $("archiveDownloadBtn").href = `/api/download?${downloadQuery}`;
    openModal("archiveModal");
    try {
      const query = new URLSearchParams({
        root: String(state.root),
        path: entry.rel,
      });
      const data = await api(`/api/archive/list?${query}`);
      state.archiveEntries = data.entries;
      $("archiveSummary").textContent = `${data.count} files · ${data.image_count} viewable images`;
      renderArchiveEntries();
    } catch (error) {
      $("archiveSummary").textContent = "Could not open archive";
      $("archiveList").innerHTML = `<div class="empty-state error-state"><strong>Could not open this ZIP</strong><small>${esc(error.message)}</small></div>`;
    }
  }

  function archiveMemberUrl(member, download = false) {
    const query = new URLSearchParams({
      root: String(state.root),
      path: state.archivePath,
      member,
    });
    if (download) query.set("download", "true");
    return `/api/archive/file?${query}`;
  }

  function renderArchiveEntries() {
    const search = $("archiveSearchInput").value.trim().toLowerCase();
    const entries = state.archiveEntries.filter((item) =>
      item.path.toLowerCase().includes(search),
    );
    if (!entries.length) {
      $("archiveList").innerHTML = `<div class="empty-state"><span>⌕</span><strong>${search ? "No matching files" : "This ZIP is empty"}</strong></div>`;
      return;
    }
    $("archiveList").innerHTML = entries.map((item) => {
      const icon = item.is_image
        ? '<span class="file-icon image">▧</span>'
        : '<span class="file-icon">◇</span>';
      const name = item.viewable
        ? `<button type="button" class="archive-file-name" data-archive-image="${esc(item.member)}">${icon}<span><strong>${esc(item.name)}</strong><small>${esc(item.path)}</small></span></button>`
        : `<div class="archive-file-name static">${icon}<span><strong>${esc(item.name)}</strong><small>${esc(item.path)}</small></span></div>`;
      const download = item.downloadable
        ? `<a class="action-btn download-btn" href="${archiveMemberUrl(item.member, true)}" title="Download this file">↓ <span>Download</span></a>`
        : '<span class="archive-unavailable">Unavailable</span>';
      return `<div class="archive-row">
        ${name}
        <span class="muted archive-size">${esc(item.size_h)}</span>
        ${download}
      </div>`;
    }).join("");
  }

  function openArchiveImage(member) {
    const images = state.archiveEntries
      .filter((item) => item.viewable)
      .map((item) => ({
        key: item.member,
        name: item.name,
        src: archiveMemberUrl(item.member),
      }));
    const index = images.findIndex((item) => item.key === member);
    if (index < 0) return;
    state.imageItems = images;
    showImageAt(index);
    openModal("imageModal");
  }

  async function openEditor(entry) {
    try {
      const qs = new URLSearchParams({ root: String(state.root), path: entry.rel });
      const data = await api(`/api/file?${qs}`);
      state.editorPath = entry.rel;
      state.editorDirty = false;
      $("editorTitle").textContent = entry.name;
      $("editorPath").textContent = entry.rel;
      $("editorContent").value = data.content;
      $("saveStatus").textContent = `${data.size.toLocaleString()} bytes`;
      openModal("editorModal");
      $("editorContent").focus();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function saveEditor() {
    if (!state.editorPath) return;
    $("saveFileBtn").disabled = true;
    $("saveStatus").textContent = "Saving…";
    try {
      const form = new FormData();
      form.set("root", String(state.root));
      form.set("path", state.editorPath);
      form.set("content", $("editorContent").value);
      const result = await api("/api/file", { method: "POST", body: form });
      state.editorDirty = false;
      $("saveStatus").textContent = `Saved · ${result.size.toLocaleString()} bytes`;
      toast("File saved");
      await loadList();
    } catch (error) {
      $("saveStatus").textContent = "Save failed";
      toast(error.message, "error");
    } finally {
      $("saveFileBtn").disabled = false;
    }
  }

  function showNameModal(mode, rel = "", currentName = "") {
    state.nameMode = mode;
    state.renamePath = rel;
    const config = {
      file: ["Create", "New file", "File name", "Include an extension, for example notes.txt", "Create file"],
      folder: ["Create", "New folder", "Folder name", "Choose a short, clear folder name", "Create folder"],
      rename: ["Rename", "Rename item", "New name", "Enter a new name for this item", "Rename"],
    }[mode];
    $("nameModalEyebrow").textContent = config[0];
    $("nameModalTitle").textContent = config[1];
    $("nameLabel").textContent = config[2];
    $("nameHint").textContent = config[3];
    $("nameSubmit").textContent = config[4];
    $("nameInput").value = currentName;
    openModal("nameModal");
    $("nameInput").focus();
    $("nameInput").select();
  }

  async function submitName(event) {
    event.preventDefault();
    const name = $("nameInput").value.trim();
    if (!name) return;
    const form = new FormData();
    form.set("root", String(state.root));
    form.set("name", name);
    let endpoint;
    if (state.nameMode === "rename") {
      endpoint = "/api/rename";
      form.set("path", state.renamePath);
    } else {
      endpoint = state.nameMode === "folder" ? "/api/mkdir" : "/api/touch";
      form.set("path", state.path);
    }
    $("nameSubmit").disabled = true;
    try {
      await api(endpoint, { method: "POST", body: form });
      closeModal("nameModal");
      toast(state.nameMode === "rename" ? "Item renamed" : `${state.nameMode === "folder" ? "Folder" : "File"} created`);
      await loadList();
      if (state.nameMode === "file") {
        const entry = state.entries.find((item) => item.name === name);
        if (entry) await openEditor(entry);
      }
    } catch (error) {
      toast(error.message, "error");
    } finally {
      $("nameSubmit").disabled = false;
    }
  }

  async function deleteEntry(rel, name) {
    if (!confirm(`Delete "${name}"?\n\nThis cannot be undone.`)) return;
    const form = new FormData();
    form.set("root", String(state.root));
    form.set("path", rel);
    try {
      await api("/api/delete", { method: "POST", body: form });
      toast(`Deleted ${name}`);
      await loadList();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function uploadFiles(files) {
    const list = Array.from(files || []);
    if (!list.length) return;
    let completed = 0;
    for (const file of list) {
      folderSummary.textContent = `Uploading ${completed + 1} of ${list.length}: ${file.name}`;
      const form = new FormData();
      form.set("root", String(state.root));
      form.set("path", state.path);
      form.set("file", file);
      try {
        await api("/api/upload", { method: "POST", body: form });
        completed += 1;
      } catch (error) {
        toast(`${file.name}: ${error.message}`, "error");
      }
    }
    uploadInput.value = "";
    if (completed) toast(`${completed} ${completed === 1 ? "file" : "files"} uploaded`);
    await loadList();
  }

  function openModal(id) {
    $(id).hidden = false;
    document.body.classList.add("modal-open");
  }

  function closeModal(id) {
    if (id === "editorModal" && state.editorDirty &&
        !confirm("Close without saving your changes?")) return;
    $(id).hidden = true;
    if (id === "imageModal") {
      $("imagePreview").src = "";
      $("imageCounter").textContent = "";
      state.imageItems = [];
      state.imageIndex = -1;
    }
    if (id === "archiveModal") {
      state.archivePath = "";
      state.archiveEntries = [];
      $("archiveSearchInput").value = "";
    }
    if (id === "editorModal") {
      state.editorPath = "";
      state.editorDirty = false;
    }
    if (!document.querySelector(".modal-backdrop:not([hidden])")) {
      document.body.classList.remove("modal-open");
    }
  }

  function closeSidebarOnMobile() {
    if (window.innerWidth <= 860) $("sidebar").classList.remove("open");
  }

  document.addEventListener("click", (event) => {
    const open = event.target.closest("[data-open]");
    const crumb = event.target.closest("[data-crumb]");
    const rename = event.target.closest("[data-rename]");
    const remove = event.target.closest("[data-delete]");
    const archiveImage = event.target.closest("[data-archive-image]");
    const close = event.target.closest("[data-close]");
    if (open) openEntry(open.dataset.open);
    if (crumb) {
      navigate(state.root, crumb.dataset.crumb || "");
    }
    if (rename) showNameModal("rename", rename.dataset.rename, rename.dataset.name);
    if (remove) deleteEntry(remove.dataset.delete, remove.dataset.name);
    if (archiveImage) openArchiveImage(archiveImage.dataset.archiveImage);
    if (close) closeModal(close.dataset.close);
  });

  document.querySelectorAll(".root-btn").forEach((button) => {
    button.addEventListener("click", () => {
      navigate(Number(button.dataset.root), "");
      closeSidebarOnMobile();
    });
  });

  $("previousBtn").addEventListener("click", () => moveInHistory(-1));
  $("nextBtn").addEventListener("click", () => moveInHistory(1));
  $("imagePrevBtn").addEventListener("click", (event) => {
    event.stopPropagation();
    stepImage(-1);
  });
  $("imageNextBtn").addEventListener("click", (event) => {
    event.stopPropagation();
    stepImage(1);
  });
  $("menuBtn").addEventListener("click", () => $("sidebar").classList.toggle("open"));
  $("refreshBtn").addEventListener("click", loadList);
  $("downloadFolderBtn").addEventListener("click", () => {
    const query = new URLSearchParams({
      root: String(state.root),
      path: state.path,
    });
    location.href = `/api/download-folder?${query}`;
  });
  $("newFileBtn").addEventListener("click", () => showNameModal("file"));
  $("mkdirBtn").addEventListener("click", () => showNameModal("folder"));
  $("nameForm").addEventListener("submit", submitName);
  $("saveFileBtn").addEventListener("click", saveEditor);
  $("editorContent").addEventListener("input", () => {
    state.editorDirty = true;
    $("saveStatus").textContent = "Unsaved changes";
  });
  searchInput.addEventListener("input", renderEntries);
  $("archiveSearchInput").addEventListener("input", renderArchiveEntries);
  uploadInput.addEventListener("change", () => uploadFiles(uploadInput.files));

  let dragDepth = 0;
  dropZone.addEventListener("dragenter", (event) => {
    event.preventDefault();
    dragDepth += 1;
    dropOverlay.classList.add("visible");
  });
  dropZone.addEventListener("dragover", (event) => event.preventDefault());
  dropZone.addEventListener("dragleave", () => {
    dragDepth -= 1;
    if (dragDepth <= 0) {
      dragDepth = 0;
      dropOverlay.classList.remove("visible");
    }
  });
  dropZone.addEventListener("drop", (event) => {
    event.preventDefault();
    dragDepth = 0;
    dropOverlay.classList.remove("visible");
    uploadFiles(event.dataTransfer.files);
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      const active = document.querySelectorAll(".modal-backdrop:not([hidden])");
      if (active.length) closeModal(active[active.length - 1].id);
    }
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s" &&
        !$("editorModal").hidden) {
      event.preventDefault();
      saveEditor();
    }
    if (!$("imageModal").hidden && (event.key === "ArrowLeft" || event.key === "ArrowRight")) {
      event.preventDefault();
      stepImage(event.key === "ArrowLeft" ? -1 : 1);
      return;
    }
    if (event.altKey && event.key === "ArrowLeft") {
      event.preventDefault();
      moveInHistory(-1);
    }
    if (event.altKey && event.key === "ArrowRight") {
      event.preventDefault();
      moveInHistory(1);
    }
  });

  refreshStatus();
  updateHistoryButtons();
  loadList();
  setInterval(refreshStatus, 10000);
})();
