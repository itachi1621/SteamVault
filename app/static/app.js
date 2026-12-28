// client state and UI handlers for SteamVault

const state = {
  discovery: null,
  selectedGameId: null,
  screenshots: [],
  selectedIds: new Set(),
  lastClickedIndex: null,
  lightboxIndex: -1,
  driveStatus: null,
  activeJobId: null,
  jobTimer: null,
  authPollTimer: null,
  searchQuery: "",
  sortBy: "recent",
  accountFilter: "",
  mediaFilter: "all",
  machineFilter: "",
  exportPayload: null,
  lastExportDest: null,
  activePeerId: "", // "" = local, "__all__" = all machines, or peer id
  remoteStatus: null,
  ctxTarget: null, // { shot, index }
};

const $ = (id) => document.getElementById(id);

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let idx = 0;
  let val = bytes;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx++;
  }
  return `${val.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
}

function formatDuration(secs) {
  if (secs == null || isNaN(secs)) return "";
  const total = Math.round(secs);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function formatDate(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  return d.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

function formatDateTime(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  return d.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function initials(name) {
  return (name || "?")
    .split(/\s+/)
    .slice(0, 2)
    .map((w) => w[0] || "")
    .join("")
    .toUpperCase();
}

function toast(message, type = "info") {
  const container = $("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transform = "translateY(8px)";
    el.style.transition = "all 0.2s ease";
    setTimeout(() => el.remove(), 220);
  }, 3600);
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

function apiBase() {
  if (state.activePeerId === "__all__") return "/api/machines";
  return state.activePeerId ? `/api/remote/peers/${encodeURIComponent(state.activePeerId)}` : "/api";
}

function shotMediaBase(shot) {
  if (shot && shot.media_base) return shot.media_base;
  if (state.activePeerId && state.activePeerId !== "__all__") {
    return `/api/remote/peers/${encodeURIComponent(state.activePeerId)}`;
  }
  return "/api";
}

function shotIsLocal(shot) {
  if (!shot) return false;
  if (shot.machine_id) return shot.machine_id === "local";
  return !state.activePeerId;
}

function getGameFallbackThumbUrl(game) {
  if (!game || !game.fallback_thumb_id) return null;
  if (state.activePeerId === "__all__") {
    const src = game.primary_source_id;
    const base = src && src !== "local" ? `/api/remote/peers/${encodeURIComponent(src)}` : "/api";
    return `${base}/screenshots/${encodeURIComponent(game.fallback_thumb_id)}/thumb`;
  }
  return `${apiBase()}/screenshots/${encodeURIComponent(game.fallback_thumb_id)}/thumb`;
}

function getGameHeaderUrl(game) {
  if (game.has_local_header) {
    if (state.activePeerId === "__all__") {
      const src = game.primary_source_id;
      const base = src && src !== "local" ? `/api/remote/peers/${encodeURIComponent(src)}` : "/api";
      return `${base}/games/${encodeURIComponent(game.game_id)}/header`;
    }
    return `${apiBase()}/games/${encodeURIComponent(game.game_id)}/header`;
  }
  return game.cdn_header_url || getGameFallbackThumbUrl(game);
}

// discovery and game sidebar

async function loadDiscovery(refresh = false) {
  const btn = $("btn-refresh");
  btn.classList.add("spinning");
  try {
    const data = await api(`${apiBase()}/discovery${refresh ? "?refresh=true" : ""}`);
    state.discovery = data;

    $("stat-games").textContent = data.total_games;
    $("stat-shots").textContent = data.total_screenshots;
    $("stat-size").textContent = formatBytes(data.total_size_bytes);
    const activePeer = getActivePeer();
    $("hero-platform").textContent =
      state.activePeerId === "__all__"
        ? "All Machines"
        : activePeer
        ? `Remote: ${activePeer.name}`
        : (data.platform || "Local");

    updateRemoteModeControls();
    populateAccountFilter(data.accounts || []);
    populateMachineFilter(data.machines || []);
    renderGameList();

    const games = getFilteredGames();
    if (games.length > 0) {
      const stillExists = games.some((g) => g.game_id === state.selectedGameId);
      const targetId = stillExists ? state.selectedGameId : games[0].game_id;
      await selectGame(targetId);
    } else {
      state.selectedGameId = null;
      state.screenshots = [];
      renderEmptyState(
        data.steam_roots.length === 0
          ? "No Steam installation detected"
          : "No games with screenshots found",
        data.steam_roots.length === 0
          ? "Click Paths to add your Steam installation folder manually."
          : "Take some screenshots in Steam (F12) or add another Steam folder in Paths."
      );
    }
    if (refresh) toast("Steam libraries rescanned", "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.classList.remove("spinning");
  }
}

function populateAccountFilter(accounts) {
  const sel = $("account-filter");
  if (accounts.length <= 1) {
    sel.classList.add("hidden");
    state.accountFilter = "";
    return;
  }
  sel.classList.remove("hidden");
  sel.innerHTML = `<option value="">All Accounts (${accounts.length})</option>`;
  for (const acc of accounts) {
    const opt = document.createElement("option");
    opt.value = acc.account_id;
    opt.textContent = `${acc.persona_name} (${acc.screenshot_count})`;
    sel.appendChild(opt);
  }
  sel.value = state.accountFilter;
}

function populateMachineFilter(machines) {
  const sel = $("machine-filter");
  if (state.activePeerId !== "__all__" || !machines || machines.length <= 1) {
    sel.classList.add("hidden");
    state.machineFilter = "";
    return;
  }
  sel.classList.remove("hidden");
  sel.innerHTML = `<option value="">All Machines (${machines.length})</option>`;
  machines.forEach((m) => {
    const opt = document.createElement("option");
    opt.value = m.id;
    opt.textContent = m.online === false ? `${m.name} (offline)` : m.name;
    sel.appendChild(opt);
  });
  sel.value = machines.some((m) => m.id === state.machineFilter) ? state.machineFilter : "";
  if (sel.value !== state.machineFilter) state.machineFilter = "";
}

function getFilteredGames() {
  if (!state.discovery) return [];
  let games = [...state.discovery.games];
  if (state.accountFilter) {
    games = games.filter((g) => (g.account_ids || []).includes(state.accountFilter));
  }
  if (state.activePeerId === "__all__" && state.machineFilter) {
    games = games.filter((g) => (g.machine_ids || []).includes(state.machineFilter));
  }
  if (state.searchQuery) {
    const q = state.searchQuery.toLowerCase();
    games = games.filter(
      (g) => g.name.toLowerCase().includes(q) || g.game_id.toLowerCase().includes(q)
    );
  }
  if (state.sortBy === "count") {
    games.sort((a, b) => b.screenshot_count - a.screenshot_count);
  } else if (state.sortBy === "name") {
    games.sort((a, b) => a.name.localeCompare(b.name));
  } else if (state.sortBy === "size") {
    games.sort((a, b) => b.total_size_bytes - a.total_size_bytes);
  } else {
    games.sort((a, b) => b.latest_timestamp - a.latest_timestamp);
  }
  return games;
}

function renderGameList() {
  const list = $("game-list");
  const games = getFilteredGames();
  list.innerHTML = "";

  if (games.length === 0) {
    list.innerHTML = `<div class="loading-placeholder">No matching games</div>`;
    return;
  }

  for (const game of games) {
    const btn = document.createElement("button");
    btn.className = `game-item${game.game_id === state.selectedGameId ? " active" : ""}`;
    btn.dataset.gameId = game.game_id;

    const headerUrl = getGameHeaderUrl(game);
    const storeCoverUrl = game.is_shortcut ? null : `/api/games/${encodeURIComponent(game.game_id)}/cover`;
    const fallbackShotUrl = getGameFallbackThumbUrl(game);
    const thumbEl = document.createElement(headerUrl ? "img" : "div");
    if (headerUrl) {
      thumbEl.className = "game-thumb";
      thumbEl.src = headerUrl;
      thumbEl.alt = "";
      thumbEl.loading = "lazy";
      thumbEl.onerror = () => {
        // step 1: try local/Steam Store API cover resolver (handles newer hashed Steam CDN URLs & older remote peers)
        if (storeCoverUrl && thumbEl.dataset.triedStore !== "1") {
          thumbEl.dataset.triedStore = "1";
          thumbEl.src = storeCoverUrl;
          return;
        }
        // step 2: fall back to the game's latest screenshot thumbnail
        if (fallbackShotUrl && thumbEl.dataset.triedFallback !== "1") {
          thumbEl.dataset.triedFallback = "1";
          thumbEl.src = fallbackShotUrl;
          return;
        }
        const fb = document.createElement("div");
        fb.className = "game-thumb-fallback";
        fb.textContent = initials(game.name);
        thumbEl.replaceWith(fb);
      };
    } else {
      thumbEl.className = "game-thumb-fallback";
      thumbEl.textContent = initials(game.name);
    }

    const info = document.createElement("div");
    info.className = "game-item-info";
    info.innerHTML = `
      <div class="game-item-name"></div>
      <div class="game-item-sub"><span>${formatBytes(game.total_size_bytes)}</span><span>${formatDate(game.latest_timestamp)}</span></div>
    `;
    info.querySelector(".game-item-name").textContent = game.name;

    const badge = document.createElement("span");
    badge.className = "count-badge";
    badge.textContent = game.screenshot_count;

    btn.append(thumbEl, info, badge);
    btn.addEventListener("click", () => selectGame(game.game_id));
    list.appendChild(btn);
  }
}

// gallery grid and multi-select

async function selectGame(gameId) {
  state.selectedGameId = gameId;
  state.selectedIds.clear();
  state.lastClickedIndex = null;
  updateSelectionUI();

  document.querySelectorAll(".game-item").forEach((el) => {
    el.classList.toggle("active", el.dataset.gameId === gameId);
  });

  try {
    const qs = state.accountFilter ? `?account_id=${encodeURIComponent(state.accountFilter)}` : "";
    const data = await api(`${apiBase()}/games/${encodeURIComponent(gameId)}/screenshots${qs}`);
    state.screenshots = data.screenshots || [];
    renderHero(data.game);
    renderGallery();
  } catch (err) {
    toast(err.message, "error");
  }
}

function renderHero(game) {
  $("hero-title").textContent = game.name;
  $("hero-appid").textContent = game.is_shortcut ? "Non-Steam Shortcut" : `App ID ${game.game_id}`;
  const imgCount = game.image_count != null ? game.image_count : game.screenshot_count;
  const vidCount = game.video_count || 0;
  const parts = [];
  if (imgCount > 0) parts.push(`${imgCount} screenshot${imgCount === 1 ? "" : "s"}`);
  if (vidCount > 0) parts.push(`${vidCount} video${vidCount === 1 ? "" : "s"}`);
  $("hero-meta").textContent = `${parts.join(" · ") || "0 items"} · ${formatBytes(game.total_size_bytes)} · Latest ${formatDate(game.latest_timestamp)}`;

  const headerUrl = getGameHeaderUrl(game);
  $("hero-backdrop").style.backgroundImage = headerUrl ? `url("${headerUrl}")` : "none";

  const pathBtn = $("hero-path-btn");
  if (game.screenshot_dirs && game.screenshot_dirs.length > 0) {
    pathBtn.classList.remove("hidden");
    $("hero-path-text").textContent = game.screenshot_dirs[0];
  } else {
    pathBtn.classList.add("hidden");
  }

  $("btn-copy-game").disabled = game.screenshot_count === 0;
  $("btn-upload-game").disabled = game.screenshot_count === 0;
  $("btn-open-folder").disabled = !game.screenshot_dirs || game.screenshot_dirs.length === 0;
}

function renderEmptyState(title, desc) {
  $("gallery-grid").innerHTML = "";
  $("empty-title").textContent = title;
  $("empty-desc").textContent = desc;
  $("empty-state").classList.remove("hidden");
  $("btn-copy-game").disabled = true;
  $("btn-upload-game").disabled = true;
  $("btn-open-folder").disabled = true;
}

function getVisibleScreenshots() {
  let list = state.screenshots;
  if (state.mediaFilter !== "all") {
    list = list.filter((s) => (s.media_type || "image") === state.mediaFilter);
  }
  if (state.activePeerId === "__all__" && state.machineFilter) {
    list = list.filter((s) => s.machine_id === state.machineFilter);
  }
  return list;
}

function renderGallery() {
  const grid = $("gallery-grid");
  grid.innerHTML = "";
  const visible = getVisibleScreenshots();

  if (visible.length === 0) {
    renderEmptyState(
      state.mediaFilter === "video" ? "No Steam video clips for this game" : "No media in this view",
      state.mediaFilter === "video"
        ? "Switch back to All or Photos, or record clips with Steam Game Recording."
        : "Try clearing your filter or rescanning."
    );
    return;
  }

  $("empty-state").classList.add("hidden");

  visible.forEach((shot, index) => {
    const card = document.createElement("article");
    card.className = `shot-card${state.selectedIds.has(shot.id) ? " selected" : ""}`;
    card.dataset.id = shot.id;

    const isVideo = shot.media_type === "video";
    const resText = shot.width && shot.height ? `${shot.width}×${shot.height}` : "";
    const durText = isVideo && shot.duration_seconds ? formatDuration(shot.duration_seconds) : "";
    const showMachine = state.activePeerId === "__all__" && shot.machine_name;

    card.innerHTML = `
      <div class="shot-media">
        <div class="shot-check" title="Select item">✓</div>
        <img src="${shotMediaBase(shot)}/screenshots/${encodeURIComponent(shot.id)}/thumb" alt="${shot.filename}" loading="lazy" />
        ${isVideo ? `<div class="video-play-overlay"><div class="video-play-circle">▶</div></div>` : ""}
        ${isVideo ? `<span class="video-badge">VIDEO${durText ? ` · ${durText}` : ""}</span>` : ""}
        ${showMachine ? `<span class="machine-badge"></span>` : ""}
        ${resText ? `<span class="shot-res">${resText}</span>` : ""}
      </div>
      <div class="shot-footer">
        <span class="shot-date">${formatDateTime(shot.created_at)}</span>
        <span class="shot-size">${formatBytes(shot.size_bytes)}</span>
      </div>
    `;
    if (showMachine) {
      card.querySelector(".machine-badge").textContent = shot.machine_name;
    }

    const checkEl = card.querySelector(".shot-check");
    checkEl.addEventListener("click", (e) => {
      e.stopPropagation();
      toggleSelection(shot.id, index, e.shiftKey);
    });

    card.addEventListener("click", (e) => {
      if (e.ctrlKey || e.metaKey || e.shiftKey) {
        toggleSelection(shot.id, index, e.shiftKey);
      } else {
        openLightbox(index);
      }
    });

    card.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      openContextMenu(e.clientX, e.clientY, shot, index);
    });

    grid.appendChild(card);
  });
}

function toggleSelection(id, index, isShift) {
  const visible = getVisibleScreenshots();
  // shift-click selects the contiguous range from the last clicked card
  if (isShift && state.lastClickedIndex !== null) {
    const start = Math.min(state.lastClickedIndex, index);
    const end = Math.max(state.lastClickedIndex, index);
    for (let i = start; i <= end; i++) {
      if (visible[i]) state.selectedIds.add(visible[i].id);
    }
  } else {
    if (state.selectedIds.has(id)) {
      state.selectedIds.delete(id);
    } else {
      state.selectedIds.add(id);
    }
  }
  state.lastClickedIndex = index;
  syncSelectionDOM();
  updateSelectionUI();
}

function syncSelectionDOM() {
  document.querySelectorAll(".shot-card").forEach((el) => {
    el.classList.toggle("selected", state.selectedIds.has(el.dataset.id));
  });
}

function updateSelectionUI() {
  const count = state.selectedIds.size;
  const hasSel = count > 0;
  $("selection-actions").classList.toggle("hidden", !hasSel);
  $("btn-clear-selection").classList.toggle("hidden", !hasSel);
  $("selection-count").textContent = hasSel ? `${count} selected` : "";
}

// lightbox viewer (images + HTML5 video player)

function openLightbox(index) {
  const visible = getVisibleScreenshots();
  if (index < 0 || index >= visible.length) return;
  state.lightboxIndex = index;
  const shot = visible[index];
  const isVideo = shot.media_type === "video";
  const imgEl = $("lightbox-img");
  const vidEl = $("lightbox-video");

  if (isVideo) {
    imgEl.classList.add("hidden");
    imgEl.src = "";
    vidEl.classList.remove("hidden");
    vidEl.src = `${shotMediaBase(shot)}/screenshots/${encodeURIComponent(shot.id)}/video`;
    vidEl.play().catch(() => {});
  } else {
    vidEl.pause();
    vidEl.src = "";
    vidEl.classList.add("hidden");
    imgEl.classList.remove("hidden");
    imgEl.src = `${shotMediaBase(shot)}/screenshots/${encodeURIComponent(shot.id)}/image`;
  }

  const isLocal = shotIsLocal(shot);
  $("lightbox-reveal").classList.toggle("hidden", !isLocal);
  $("lightbox-upload").classList.toggle("hidden", !isLocal);
  $("lightbox-delete").classList.toggle("hidden", !isLocal);

  $("lightbox-filename").textContent = shot.filename;
  const res = shot.width && shot.height ? `${shot.width}×${shot.height} · ` : "";
  const dur = isVideo && shot.duration_seconds ? `${formatDuration(shot.duration_seconds)} · ` : "";
  $("lightbox-details").textContent = `${shot.game_name} · ${dur}${res}${formatBytes(shot.size_bytes)} · ${formatDateTime(shot.created_at)}`;
  $("lightbox-modal").classList.remove("hidden");
}

function closeLightbox() {
  const vidEl = $("lightbox-video");
  // clear src so audio stops and the browser drops the buffered video stream
  vidEl.pause();
  vidEl.src = "";
  $("lightbox-modal").classList.add("hidden");
  $("lightbox-img").src = "";
  state.lightboxIndex = -1;
}

function stepLightbox(delta) {
  const visible = getVisibleScreenshots();
  if (state.lightboxIndex < 0 || visible.length === 0) return;
  const next = (state.lightboxIndex + delta + visible.length) % visible.length;
  openLightbox(next);
}

// local file operations

async function revealFolder(payload) {
  try {
    await api("/api/screenshots/reveal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  } catch (err) {
    toast(err.message, "error");
  }
}

async function deleteScreenshots(ids) {
  if (!ids.length) return;
  const ok = confirm(
    `Permanently delete ${ids.length} screenshot${ids.length === 1 ? "" : "s"} from disk? This cannot be undone.`
  );
  if (!ok) return;

  try {
    const res = await api("/api/screenshots/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ screenshot_ids: ids }),
    });
    toast(`Deleted ${res.deleted} screenshot${res.deleted === 1 ? "" : "s"}`, "success");
    closeLightbox();
    await loadDiscovery(false);
  } catch (err) {
    toast(err.message, "error");
  }
}

// optional Google Drive API upload flow

async function refreshDriveStatus() {
  try {
    const st = await api("/api/drive/status");
    state.driveStatus = st;
    const dot = $("drive-status-dot");
    const modalDot = $("modal-drive-dot");
    dot.className = "status-dot";
    modalDot.className = "status-dot";

    $("drive-folder-input").value = st.drive_root_folder || "Steam Screenshots";

    if (st.authenticated) {
      dot.classList.add("connected");
      modalDot.classList.add("connected");
      $("drive-status-label").textContent = "Drive Connected";
      $("modal-drive-title").textContent = "Connected to Google Drive";
      $("modal-drive-desc").textContent = `Uploading to "${st.drive_root_folder}" in your Drive.`;
      $("btn-drive-connect").textContent = "Reconnect";
      $("btn-drive-disconnect").classList.remove("hidden");
    } else if (st.has_credentials) {
      dot.classList.add("ready");
      modalDot.classList.add("ready");
      $("drive-status-label").textContent = "Drive Ready";
      $("modal-drive-title").textContent = st.auth_in_progress
        ? "Waiting for browser authorization..."
        : "Credentials loaded — ready to connect";
      $("modal-drive-desc").textContent = st.auth_error
        ? `Last error: ${st.auth_error}`
        : "Click Connect Google Drive to authorize access.";
      $("btn-drive-connect").textContent = "Connect Google Drive";
      $("btn-drive-disconnect").classList.add("hidden");
    } else {
      $("drive-status-label").textContent = "Drive API";
      $("modal-drive-title").textContent = "Not configured";
      $("modal-drive-desc").textContent = "Optional: upload Google Cloud OAuth credentials.json for direct API uploads, or use Sync Folder for zero-setup backup.";
      $("btn-drive-connect").textContent = "Connect Google Drive";
      $("btn-drive-disconnect").classList.add("hidden");
    }

    if (st.has_credentials) {
      $("credentials-drop-label").innerHTML = "<strong>credentials.json</strong> loaded (click to replace)";
    }

    return st;
  } catch (err) {
    toast(err.message, "error");
    return null;
  }
}

async function triggerDriveUpload(payload) {
  const st = await refreshDriveStatus();
  if (!st || !st.authenticated) {
    openModal("drive-modal");
    toast("Connect Google Drive first to upload screenshots", "info");
    return;
  }

  try {
    const job = await api("/api/drive/upload", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...payload,
        root_folder: $("drive-folder-input").value.trim() || undefined,
        skip_duplicates: $("drive-skip-duplicates").checked,
      }),
    });
    startPollingJob(job);
  } catch (err) {
    toast(err.message, "error");
  }
}

function startPollingJob(job) {
  state.activeJobId = job.job_id;
  renderJobBanner(job);
  if (state.jobTimer) clearInterval(state.jobTimer);
  state.jobTimer = setInterval(async () => {
    try {
      const updated = await api(`/api/drive/jobs/${encodeURIComponent(state.activeJobId)}`);
      renderJobBanner(updated);
      if (updated.status === "completed" || updated.status === "failed") {
        clearInterval(state.jobTimer);
        state.jobTimer = null;
        if (updated.status === "completed") {
          toast(
            `Google Drive upload complete: ${updated.uploaded} uploaded, ${updated.skipped} skipped`,
            "success"
          );
        } else {
          toast(`Upload finished with errors (${updated.failed} failed)`, "error");
        }
      }
    } catch {
      clearInterval(state.jobTimer);
      state.jobTimer = null;
    }
  }, 800);
}

function renderJobBanner(job) {
  const banner = $("upload-banner");
  banner.classList.remove("hidden");
  $("upload-progress-fill").style.width = `${job.percent}%`;
  $("upload-banner-counts").textContent = `${job.completed} / ${job.total} (${job.percent}%)`;

  if (job.status === "completed") {
    $("upload-banner-title").textContent = `Upload complete — ${job.uploaded} uploaded, ${job.skipped} skipped`;
    $("upload-banner-file").textContent = job.failed ? `${job.failed} failed` : "All files synced to Google Drive";
  } else if (job.status === "failed") {
    $("upload-banner-title").textContent = "Upload failed";
    $("upload-banner-file").textContent = job.errors[0] || "Check Google Drive credentials";
  } else {
    $("upload-banner-title").textContent = "Uploading to Google Drive...";
    $("upload-banner-file").textContent = job.current_file || "Preparing folders...";
  }

  const link = $("upload-banner-link");
  $("upload-banner-open-local").classList.add("hidden");
  if (job.folder_url) {
    link.href = job.folder_url;
    link.classList.remove("hidden");
  } else {
    link.classList.add("hidden");
  }
}

// local / cloud-synced folder copy

async function openExportModal(payload = null, title = "Copy / Sync to Local or Cloud Folder") {
  state.exportPayload = payload;
  $("export-modal-title").textContent = title;
  $("btn-confirm-export").classList.toggle("hidden", !payload);

  try {
    const data = await api("/api/export/presets");
    $("export-dest-input").value = data.export_dir || "";
    $("export-organize-checkbox").checked = Boolean(data.export_organize_by_game);
    $("export-skip-duplicates").checked = Boolean(data.export_skip_duplicates);

    const list = $("export-presets-list");
    list.innerHTML = "";
    (data.presets || []).forEach((p) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `preset-btn${p.kind !== "local" ? " cloud" : ""}`;
      btn.innerHTML = `<strong></strong><span></span>`;
      btn.querySelector("strong").textContent = p.label;
      btn.querySelector("span").textContent = p.path;
      btn.addEventListener("click", () => {
        $("export-dest-input").value = p.path;
      });
      list.appendChild(btn);
    });
  } catch (err) {
    toast(err.message, "error");
  }

  openModal("export-modal");
}

async function runLocalExport(payload) {
  const dest = $("export-dest-input").value.trim();
  if (!dest) {
    toast("Choose a destination folder first", "error");
    return;
  }
  const organize = $("export-organize-checkbox").checked;
  const skipDups = $("export-skip-duplicates").checked;

  try {
    // Save as default destination for next time
    await api("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        export_dir: dest,
        export_organize_by_game: organize,
        export_skip_duplicates: skipDups,
      }),
    });

    let res;
    if (state.activePeerId === "__all__") {
      const items = payload.game_id
        ? getVisibleScreenshots()
        : state.screenshots.filter((s) => (payload.screenshot_ids || []).includes(s.id));
      res = await api("/api/machines/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          items,
          destination_dir: dest,
          organize_by_game: organize,
          skip_duplicates: skipDups,
          mode: "export",
        }),
      });
      res = { copied: res.saved, skipped: res.skipped || 0, total: items.length, destination: res.path || dest };
    } else if (state.activePeerId) {
      const items = payload.game_id
        ? state.screenshots
        : state.screenshots.filter((s) => (payload.screenshot_ids || []).includes(s.id));
      res = await api("/api/remote/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          peer_id: state.activePeerId,
          items,
          destination_dir: dest,
          organize_by_game: organize,
          mode: "export",
        }),
      });
      res = { copied: res.saved, skipped: 0, total: items.length, destination: res.path || dest };
    } else {
      res = await api("/api/screenshots/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...payload,
          destination_dir: dest,
          organize_by_game: organize,
          skip_duplicates: skipDups,
        }),
      });
    }
    closeModal("export-modal");
    state.lastExportDest = res.destination;

    const banner = $("upload-banner");
    banner.classList.remove("hidden");
    $("upload-progress-fill").style.width = "100%";
    $("upload-banner-title").textContent = `Copied ${res.copied} screenshot${res.copied === 1 ? "" : "s"}${res.skipped ? ` (${res.skipped} already existed)` : ""}`;
    $("upload-banner-counts").textContent = `${res.total} / ${res.total}`;
    $("upload-banner-file").textContent = res.destination;
    $("upload-banner-link").classList.add("hidden");
    $("upload-banner-open-local").classList.remove("hidden");

    toast(`Synced to ${res.destination}`, "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

// network sharing and remote devices

function getActivePeer() {
  if (!state.activePeerId || state.activePeerId === "__all__" || !state.remoteStatus) return null;
  return (state.remoteStatus.peers || []).find((p) => p.id === state.activePeerId) || null;
}

function updateRemoteModeControls() {
  const isRemoteOnly = Boolean(state.activePeerId && state.activePeerId !== "__all__");
  const isAll = state.activePeerId === "__all__";
  $("btn-open-folder").classList.toggle("hidden", isRemoteOnly || isAll);
  $("btn-upload-game").classList.toggle("hidden", isRemoteOnly || isAll);
  $("btn-upload-selected").classList.toggle("hidden", isRemoteOnly || isAll);
  $("btn-delete-selected").classList.toggle("hidden", isRemoteOnly || isAll);
}

function populateDeviceSwitcher(peers) {
  const sel = $("device-switcher");
  const current = state.activePeerId;
  sel.innerHTML = `<option value="">This Device (Local)</option>`;
  if (peers && peers.length > 0) {
    const allOpt = document.createElement("option");
    allOpt.value = "__all__";
    allOpt.textContent = `All Machines (${peers.length + 1})`;
    sel.appendChild(allOpt);
  }
  (peers || []).forEach((p) => {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = `Remote: ${p.name}`;
    sel.appendChild(opt);
  });
  const valid = current === "" || (current === "__all__" && peers && peers.length > 0) || (peers || []).some((p) => p.id === current);
  sel.value = valid ? current : "";
  if (!valid) state.activePeerId = "";
}

async function refreshRemoteStatus() {
  try {
    const st = await api("/api/remote/status");
    state.remoteStatus = st;
    populateDeviceSwitcher(st.peers || []);

    const dot = $("network-status-dot");
    dot.classList.toggle("online", Boolean(st.enabled));

    const mDot = $("modal-net-dot");
    mDot.className = "status-dot" + (st.enabled ? " connected" : "");
    $("net-enable-sharing").checked = Boolean(st.enabled);
    $("net-enable-os-service").checked = Boolean(st.os_service && st.os_service.active);
    $("net-os-service-row").classList.toggle("hidden", !(st.os_service && st.os_service.supported));
    $("net-require-pin").checked = Boolean(st.require_pin);
    $("net-pin-group").classList.toggle("hidden", !st.require_pin);

    $("net-device-name").value = st.device_name || "";
    $("net-port-input").value = st.port || 8766;
    $("net-pin-input").value = st.pin || "";

    if (st.os_service && st.os_service.active) {
      $("modal-net-title").textContent = "Background Service Active";
      $("modal-net-desc").textContent = st.require_pin
        ? "Always reachable on your LAN (PIN protected)."
        : "Always reachable on your LAN (1-click Quick Connect enabled).";
    } else if (st.enabled) {
      $("modal-net-title").textContent = "LAN Sharing Active (In-App)";
      $("modal-net-desc").textContent = st.require_pin
        ? "Reachable on your LAN while open (PIN protected)."
        : "Reachable on your LAN while open (1-click Quick Connect enabled).";
    } else {
      $("modal-net-title").textContent = "Remote Sharing Disabled";
      $("modal-net-desc").textContent = "Enable to browse and download screenshots/videos from another PC or Steam Deck on your network.";
    }

    const urlsEl = $("net-urls-list");
    urlsEl.innerHTML = "";
    if (st.urls && st.urls.length) {
      st.urls.forEach((u) => {
        const chip = document.createElement("div");
        chip.className = "info-chip";
        chip.textContent = st.require_pin ? `${u}  (PIN: ${st.pin})` : `${u}  (Quick Connect: no PIN)`;
        urlsEl.appendChild(chip);
      });
    } else {
      urlsEl.innerHTML = `<div class="info-chip">No LAN IP detected</div>`;
    }

    renderSavedPeers(st.peers || []);
    return st;
  } catch (err) {
    toast(err.message, "error");
    return null;
  }
}

async function quickConnectPeer(url, name, pin = "") {
  try {
    const res = await api("/api/remote/peers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, pin, name: name || null }),
    });
    await refreshRemoteStatus();
    state.activePeerId = res.peer.id;
    $("device-switcher").value = res.peer.id;
    closeModal("network-modal");
    await loadDiscovery(false);
    toast(`Connected to ${res.peer.name}`, "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function scanLanDevices() {
  const btn = $("btn-scan-lan");
  btn.disabled = true;
  btn.textContent = "Scanning…";
  try {
    const res = await api("/api/remote/scan");
    const list = $("lan-discovered-list");
    list.innerHTML = "";
    const found = res.discovered || [];
    if (!found.length) {
      list.innerHTML = `<div class="muted small">No other SteamVault hosts found on LAN. Make sure sharing is enabled on the other device, or enter its IP below.</div>`;
    } else {
      found.forEach((d) => {
        const row = document.createElement("div");
        row.className = "peer-row";
        row.innerHTML = `
          <div class="peer-row-info">
            <strong></strong>
            <span></span>
          </div>
          <div class="peer-row-actions">
            <button class="btn btn-primary btn-sm quick-connect-btn" type="button"></button>
          </div>
        `;
        row.querySelector("strong").textContent = d.name;
        row.querySelector("span").textContent = d.require_pin ? `${d.url} · PIN required` : `${d.url} · Open LAN`;
        const qbtn = row.querySelector(".quick-connect-btn");
        qbtn.textContent = d.require_pin ? "Enter PIN" : "Quick Connect";
        qbtn.addEventListener("click", async () => {
          if (d.require_pin) {
            $("peer-url-input").value = d.url;
            $("peer-name-input").value = d.name;
            $("peer-pin-input").focus();
          } else {
            qbtn.disabled = true;
            qbtn.textContent = "Connecting…";
            await quickConnectPeer(d.url, d.name, "");
            qbtn.disabled = false;
            qbtn.textContent = "Quick Connect";
          }
        });
        list.appendChild(row);
      });
    }
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Scan Local Network";
  }
}

// right-click context menu

function openContextMenu(x, y, shot, index) {
  state.ctxTarget = { shot, index };
  const menu = $("card-context-menu");
  const isLocal = shotIsLocal(shot);
  const isVideo = shot.media_type === "video";
  const multiSelected = state.selectedIds.size > 1 && state.selectedIds.has(shot.id);

  menu.querySelector('[data-action="preview"]').textContent = isVideo ? "Play Video" : "Open Preview";
  menu.querySelector('[data-action="copy-clipboard"]').classList.toggle("hidden", isVideo);
  menu.querySelector('[data-action="download"]').textContent = multiSelected
    ? `Download ${state.selectedIds.size} Selected…`
    : "Download / Save As…";
  menu.querySelector('[data-action="copy-folder"]').textContent = multiSelected
    ? `Copy ${state.selectedIds.size} Selected to Folder…`
    : "Copy to Folder…";

  $("ctx-local-sep").classList.toggle("hidden", !isLocal);
  menu.querySelectorAll(".ctx-local-only").forEach((el) => el.classList.toggle("hidden", !isLocal));

  menu.classList.remove("hidden");
  const rect = menu.getBoundingClientRect();
  const clampedX = Math.min(x, window.innerWidth - rect.width - 10);
  const clampedY = Math.min(y, window.innerHeight - rect.height - 10);
  menu.style.left = `${Math.max(8, clampedX)}px`;
  menu.style.top = `${Math.max(8, clampedY)}px`;
}

function closeContextMenu() {
  $("card-context-menu").classList.add("hidden");
  state.ctxTarget = null;
}

async function copyImageToClipboard(shot) {
  try {
    const peerId = shotIsLocal(shot) ? null : (shot.machine_id || state.activePeerId);
    await api("/api/screenshots/copy-clipboard", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ screenshot_id: shot.id, peer_id: peerId }),
    });
    toast("Image copied to clipboard", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function downloadItems(items) {
  if (!items || !items.length) return;
  try {
    let res;
    if (state.activePeerId === "__all__") {
      res = await api("/api/machines/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items, mode: "download" }),
      });
    } else if (state.activePeerId) {
      res = await api("/api/remote/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ peer_id: state.activePeerId, items, mode: "download" }),
      });
    } else {
      res = await api("/api/screenshots/download-selected", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ screenshot_ids: items.map((s) => s.id) }),
      });
    }
    if (!res.cancelled && res.saved > 0) {
      toast(
        res.saved === 1 ? `Saved to ${res.path}` : `Downloaded ${res.saved} items to ${res.path}`,
        "success"
      );
    } else if (res.errors && res.errors.length) {
      toast(res.errors[0], "error");
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

function renderSavedPeers(peers) {
  const list = $("saved-peers-list");
  list.innerHTML = "";
  if (!peers.length) {
    list.innerHTML = `<div class="muted small">No remote devices saved yet.</div>`;
    return;
  }
  peers.forEach((p) => {
    const row = document.createElement("div");
    row.className = "peer-row";
    row.innerHTML = `
      <div class="peer-row-info">
        <strong></strong>
        <span></span>
      </div>
      <div class="peer-row-actions">
        <button class="btn btn-secondary btn-sm peer-open" type="button">Browse</button>
        <button class="btn btn-danger btn-sm peer-del" type="button">Remove</button>
      </div>
    `;
    row.querySelector("strong").textContent = p.name;
    row.querySelector("span").textContent = p.url;
    row.querySelector(".peer-open").addEventListener("click", async () => {
      state.activePeerId = p.id;
      $("device-switcher").value = p.id;
      closeModal("network-modal");
      await loadDiscovery(false);
    });
    row.querySelector(".peer-del").addEventListener("click", async () => {
      try {
        await api(`/api/remote/peers/${encodeURIComponent(p.id)}`, { method: "DELETE" });
        if (state.activePeerId === p.id) {
          state.activePeerId = "";
          await loadDiscovery(false);
        }
        await refreshRemoteStatus();
        toast("Remote device removed", "info");
      } catch (err) {
        toast(err.message, "error");
      }
    });
    list.appendChild(row);
  });
}

// app update checks

async function checkUpdates(manual = false) {
  try {
    const info = await api("/api/update/check");
    const verText = $("settings-version-text");
    if (verText) {
      verText.textContent = info.update_available
        ? `Current: v${info.current_version} (v${info.latest_version} available)`
        : `Current: v${info.current_version} (up to date)`;
    }

    if (info.update_available) {
      $("update-banner-title").textContent = `SteamVault v${info.latest_version} is available`;
      $("update-banner-sub").textContent = `(currently on v${info.current_version})`;
      $("update-release-link").href = info.release_url || "https://github.com/itachi1621/SteamVault/releases";
      $("update-banner").classList.remove("hidden");
      if (manual) toast(`Update available: v${info.latest_version}`, "info");
    } else if (manual) {
      if (info.checked) {
        toast(`You're on the latest version (v${info.current_version})`, "success");
      } else {
        toast(`Could not check for updates: ${info.error || "offline"}`, "error");
      }
    }
  } catch (err) {
    if (manual) toast(err.message, "error");
  }
}

// modals and settings

function openModal(id) {
  $(id).classList.remove("hidden");
}

function closeModal(id) {
  $(id).classList.add("hidden");
}

async function openSettingsModal() {
  try {
    const cfg = await api("/api/settings");
    $("custom-paths-input").value = (cfg.custom_steam_paths || []).join("\n");
    $("resolve-online-checkbox").checked = Boolean(cfg.resolve_online_names);

    const rootsEl = $("detected-roots-list");
    rootsEl.innerHTML = "";
    const roots = (state.discovery && state.discovery.steam_roots) || [];
    if (roots.length === 0) {
      rootsEl.innerHTML = `<div class="info-chip">No Steam directories detected automatically</div>`;
    } else {
      roots.forEach((r) => {
        const div = document.createElement("div");
        div.className = "info-chip";
        div.textContent = r;
        rootsEl.appendChild(div);
      });
    }

    const accEl = $("detected-accounts-list");
    accEl.innerHTML = "";
    const accounts = (state.discovery && state.discovery.accounts) || [];
    if (accounts.length === 0) {
      accEl.innerHTML = `<div class="info-chip">No Steam userdata accounts found</div>`;
    } else {
      accounts.forEach((a) => {
        const div = document.createElement("div");
        div.className = "info-chip";
        div.textContent = `${a.persona_name} (ID: ${a.account_id}) — ${a.screenshot_count} screenshots`;
        accEl.appendChild(div);
      });
    }

    openModal("settings-modal");
  } catch (err) {
    toast(err.message, "error");
  }
}

// wire up DOM events

function bindEvents() {
  $("btn-refresh").addEventListener("click", () => loadDiscovery(true));

  $("game-search").addEventListener("input", (e) => {
    state.searchQuery = e.target.value.trim();
    renderGameList();
  });

  $("game-sort").addEventListener("change", (e) => {
    state.sortBy = e.target.value;
    renderGameList();
  });

  $("account-filter").addEventListener("change", async (e) => {
    state.accountFilter = e.target.value;
    renderGameList();
    if (state.selectedGameId) await selectGame(state.selectedGameId);
  });

  $("machine-filter").addEventListener("change", () => {
    state.machineFilter = $("machine-filter").value;
    renderGameList();
    renderGallery();
  });

  // Media filter (All / Photos / Videos)
  document.querySelectorAll("#media-filter .density-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#media-filter .density-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.mediaFilter = btn.dataset.media;
      renderGallery();
    });
  });

  // Grid density
  document.querySelectorAll(".density-btn[data-size]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".density-btn[data-size]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const grid = $("gallery-grid");
      grid.classList.remove("size-sm", "size-md", "size-lg");
      grid.classList.add(`size-${btn.dataset.size}`);
    });
  });

  // Selection toolbar
  $("btn-select-all").addEventListener("click", () => {
    getVisibleScreenshots().forEach((s) => state.selectedIds.add(s.id));
    syncSelectionDOM();
    updateSelectionUI();
  });

  $("btn-clear-selection").addEventListener("click", () => {
    state.selectedIds.clear();
    syncSelectionDOM();
    updateSelectionUI();
  });

  $("btn-copy-game").addEventListener("click", () => {
    if (state.selectedGameId) {
      openExportModal({ game_id: state.selectedGameId }, "Copy Game Screenshots to Folder");
    }
  });

  $("btn-upload-game").addEventListener("click", () => {
    if (state.selectedGameId) triggerDriveUpload({ game_id: state.selectedGameId });
  });

  $("btn-upload-selected").addEventListener("click", () => {
    const ids = [...state.selectedIds];
    if (ids.length) triggerDriveUpload({ screenshot_ids: ids });
  });

  $("btn-delete-selected").addEventListener("click", () => {
    deleteScreenshots([...state.selectedIds]);
  });

  $("btn-download-selected").addEventListener("click", async () => {
    const ids = [...state.selectedIds];
    if (!ids.length) return;
    const btn = $("btn-download-selected");
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = ids.length === 1 ? "Saving…" : `Saving ${ids.length}…`;
    try {
      const items = state.screenshots.filter((s) => ids.includes(s.id));
      await downloadItems(items);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  $("btn-export-selected").addEventListener("click", () => {
    const ids = [...state.selectedIds];
    if (ids.length) {
      openExportModal(
        { screenshot_ids: ids },
        `Copy ${ids.length} Selected Screenshot${ids.length === 1 ? "" : "s"}`
      );
    }
  });

  $("btn-open-export-settings").addEventListener("click", () => {
    openExportModal(null, "Default Copy / Sync Folder");
  });

  $("btn-browse-export").addEventListener("click", async () => {
    const btn = $("btn-browse-export");
    btn.disabled = true;
    btn.textContent = "Opening…";
    try {
      const res = await api("/api/system/pick-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ initial_dir: $("export-dest-input").value.trim() || null }),
      });
      if (res.path) {
        $("export-dest-input").value = res.path;
      }
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Browse…";
    }
  });

  $("btn-save-export-default").addEventListener("click", async () => {
    const dest = $("export-dest-input").value.trim();
    if (!dest) {
      toast("Enter or browse for a folder first", "error");
      return;
    }
    try {
      await api("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          export_dir: dest,
          export_organize_by_game: $("export-organize-checkbox").checked,
          export_skip_duplicates: $("export-skip-duplicates").checked,
        }),
      });
      toast("Default sync folder saved", "success");
      if (!state.exportPayload) closeModal("export-modal");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("btn-confirm-export").addEventListener("click", () => {
    if (state.exportPayload) runLocalExport(state.exportPayload);
  });

  $("upload-banner-open-local").addEventListener("click", () => {
    if (state.lastExportDest) revealFolder({ folder_path: state.lastExportDest });
  });

  $("btn-open-folder").addEventListener("click", () => {
    if (state.selectedGameId) revealFolder({ game_id: state.selectedGameId });
  });
  $("hero-path-btn").addEventListener("click", () => {
    if (state.selectedGameId) revealFolder({ game_id: state.selectedGameId });
  });

  // Lightbox
  $("lightbox-close").addEventListener("click", closeLightbox);
  $("lightbox-prev").addEventListener("click", () => stepLightbox(-1));
  $("lightbox-next").addEventListener("click", () => stepLightbox(1));
  $("lightbox-modal").addEventListener("click", (e) => {
    if (e.target === $("lightbox-modal")) closeLightbox();
  });
  $("lightbox-reveal").addEventListener("click", () => {
    const shot = getVisibleScreenshots()[state.lightboxIndex];
    if (shot) revealFolder({ screenshot_id: shot.id });
  });
  $("lightbox-copy").addEventListener("click", () => {
    const shot = getVisibleScreenshots()[state.lightboxIndex];
    if (shot) openExportModal({ screenshot_ids: [shot.id] }, `Copy "${shot.filename}" to Folder`);
  });
  $("lightbox-upload").addEventListener("click", () => {
    const shot = getVisibleScreenshots()[state.lightboxIndex];
    if (shot) triggerDriveUpload({ screenshot_ids: [shot.id] });
  });
  $("lightbox-download").addEventListener("click", async () => {
    const shot = getVisibleScreenshots()[state.lightboxIndex];
    if (!shot) return;
    const btn = $("lightbox-download");
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Saving…";
    try {
      await downloadItems([shot]);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });
  $("lightbox-delete").addEventListener("click", () => {
    const shot = getVisibleScreenshots()[state.lightboxIndex];
    if (shot) deleteScreenshots([shot.id]);
  });

  document.addEventListener("click", () => closeContextMenu());
  window.addEventListener("blur", () => closeContextMenu());
  $("card-context-menu").addEventListener("click", async (e) => {
    e.stopPropagation();
    const btn = e.target.closest(".ctx-item");
    if (!btn || !state.ctxTarget) return;
    const { shot, index } = state.ctxTarget;
    const action = btn.dataset.action;
    const multi = state.selectedIds.size > 1 && state.selectedIds.has(shot.id);
    const targetItems = multi
      ? state.screenshots.filter((s) => state.selectedIds.has(s.id))
      : [shot];
    closeContextMenu();

    if (action === "preview") {
      openLightbox(index);
    } else if (action === "copy-clipboard") {
      await copyImageToClipboard(shot);
    } else if (action === "download") {
      await downloadItems(targetItems);
    } else if (action === "copy-folder") {
      openExportModal(
        { screenshot_ids: targetItems.map((s) => s.id) },
        targetItems.length === 1 ? `Copy "${shot.filename}" to Folder` : `Copy ${targetItems.length} Items to Folder`
      );
    } else if (action === "copy-path") {
      try {
        await navigator.clipboard.writeText(shot.path);
        toast("File path copied", "success");
      } catch {
        toast(shot.path, "info");
      }
    } else if (action === "reveal") {
      revealFolder({ screenshot_id: shot.id });
    } else if (action === "drive") {
      triggerDriveUpload({ screenshot_ids: targetItems.map((s) => s.id) });
    } else if (action === "delete") {
      deleteScreenshots(targetItems.map((s) => s.id));
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeContextMenu();
    if (state.lightboxIndex >= 0) {
      if (e.key === "Escape") closeLightbox();
      else if (e.key === "ArrowLeft") stepLightbox(-1);
      else if (e.key === "ArrowRight") stepLightbox(1);
    } else if (e.key === "Escape") {
      ["drive-modal", "settings-modal", "export-modal", "network-modal"].forEach(closeModal);
    }
  });

  // Modals close buttons
  document.querySelectorAll(".modal-close").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.dataset.close));
  });
  ["drive-modal", "settings-modal", "export-modal", "network-modal"].forEach((id) => {
    $(id).addEventListener("click", (e) => {
      if (e.target === $(id)) closeModal(id);
    });
  });

  // Device switcher & Network modal
  $("device-switcher").addEventListener("change", async (e) => {
    state.activePeerId = e.target.value;
    state.selectedGameId = null;
    await loadDiscovery(false);
  });

  $("btn-open-network").addEventListener("click", async () => {
    await refreshRemoteStatus();
    openModal("network-modal");
    scanLanDevices();
  });

  $("net-require-pin").addEventListener("change", async (e) => {
    const reqPin = e.target.checked;
    try {
      await api("/api/remote/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ require_pin: reqPin }),
      });
      await refreshRemoteStatus();
      toast(reqPin ? "PIN protection enabled" : "Quick Connect enabled (no PIN required)", "success");
    } catch (err) {
      toast(err.message, "error");
      await refreshRemoteStatus();
    }
  });

  $("net-enable-sharing").addEventListener("change", async (e) => {
    const enabled = e.target.checked;
    try {
      await api("/api/remote/toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled }),
      });
      await refreshRemoteStatus();
      toast(enabled ? "LAN sharing enabled" : "LAN sharing disabled", "success");
    } catch (err) {
      toast(err.message, "error");
      await refreshRemoteStatus();
    }
  });

  $("net-enable-os-service").addEventListener("change", async (e) => {
    const wantSvc = e.target.checked;
    try {
      await api("/api/remote/toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: true, os_service: wantSvc }),
      });
      await refreshRemoteStatus();
      toast(
        wantSvc ? "Background sharing service installed and started" : "Background sharing service disabled",
        "success"
      );
    } catch (err) {
      toast(err.message, "error");
      await refreshRemoteStatus();
    }
  });

  $("btn-regen-pin").addEventListener("click", async () => {
    try {
      await api("/api/remote/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ regenerate_pin: true }),
      });
      await refreshRemoteStatus();
      toast("Generated new access PIN", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("btn-save-net-config").addEventListener("click", async () => {
    try {
      await api("/api/remote/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          device_name: $("net-device-name").value.trim(),
          remote_port: parseInt($("net-port-input").value, 10) || 8766,
          require_pin: $("net-require-pin").checked,
          remote_pin: $("net-pin-input").value.trim(),
        }),
      });
      await refreshRemoteStatus();
      toast("Network settings saved", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("btn-scan-lan").addEventListener("click", scanLanDevices);

  $("btn-add-peer").addEventListener("click", async () => {
    const url = $("peer-url-input").value.trim();
    const pin = $("peer-pin-input").value.trim();
    const name = $("peer-name-input").value.trim();
    if (!url) {
      toast("Enter the device address (e.g. http://192.168.1.50:8766)", "error");
      return;
    }
    const btn = $("btn-add-peer");
    btn.disabled = true;
    btn.textContent = "Connecting…";
    try {
      await quickConnectPeer(url, name, pin);
      $("peer-url-input").value = "";
      $("peer-pin-input").value = "";
      $("peer-name-input").value = "";
    } finally {
      btn.disabled = false;
      btn.textContent = "Connect & Save";
    }
  });

  // Drive modal
  $("btn-open-drive").addEventListener("click", async () => {
    await refreshDriveStatus();
    openModal("drive-modal");
  });

  $("credentials-file-input").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    try {
      await api("/api/drive/credentials", { method: "POST", body: form });
      toast("credentials.json saved", "success");
      await refreshDriveStatus();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      e.target.value = "";
    }
  });

  $("btn-drive-save-folder").addEventListener("click", async () => {
    const folder = $("drive-folder-input").value.trim() || "Steam Screenshots";
    try {
      await api("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ drive_root_folder: folder }),
      });
      toast(`Drive folder set to "${folder}"`, "success");
      await refreshDriveStatus();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("btn-drive-connect").addEventListener("click", async () => {
    try {
      const res = await api("/api/drive/auth", { method: "POST" });
      toast(res.message || "Browser opened for Google sign-in", "info");
      await refreshDriveStatus();

      if (state.authPollTimer) clearInterval(state.authPollTimer);
      state.authPollTimer = setInterval(async () => {
        const st = await refreshDriveStatus();
        if (st && (st.authenticated || !st.auth_in_progress)) {
          clearInterval(state.authPollTimer);
          state.authPollTimer = null;
          if (st.authenticated) toast("Google Drive connected!", "success");
          else if (st.auth_error) toast(st.auth_error, "error");
        }
      }, 1500);
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("btn-drive-disconnect").addEventListener("click", async () => {
    try {
      await api("/api/drive/disconnect", { method: "POST" });
      toast("Disconnected from Google Drive", "info");
      await refreshDriveStatus();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("btn-check-updates").addEventListener("click", async () => {
    const btn = $("btn-check-updates");
    btn.disabled = true;
    btn.textContent = "Checking…";
    try {
      await checkUpdates(true);
    } finally {
      btn.disabled = false;
      btn.textContent = "Check for Updates";
    }
  });

  $("btn-dismiss-update").addEventListener("click", () => {
    $("update-banner").classList.add("hidden");
  });

  $("btn-apply-update").addEventListener("click", async () => {
    const btn = $("btn-apply-update");
    btn.disabled = true;
    btn.textContent = "Updating…";
    try {
      const res = await api("/api/update/apply", { method: "POST" });
      toast(res.message || "Update complete! Restart SteamVault to apply.", "success");
      if (res.updated) {
        $("update-banner-title").textContent = res.message || "Update installed. Restart SteamVault to apply.";
        $("update-banner-sub").textContent = "";
        btn.classList.add("hidden");
      } else {
        btn.disabled = false;
        btn.textContent = "Update Now";
      }
    } catch (err) {
      toast(err.message, "error");
      btn.disabled = false;
      btn.textContent = "Update Now";
    }
  });

  // Settings modal
  $("btn-open-settings").addEventListener("click", openSettingsModal);
  $("btn-empty-settings").addEventListener("click", openSettingsModal);
  $("btn-save-settings").addEventListener("click", async () => {
    const lines = $("custom-paths-input")
      .value.split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);
    try {
      await api("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          custom_steam_paths: lines,
          resolve_online_names: $("resolve-online-checkbox").checked,
        }),
      });
      closeModal("settings-modal");
      await loadDiscovery(true);
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

// Lightweight background change polling (checks fast directory fingerprint every 15s + on focus)
let _lastLibraryRevision = "";
let _changeCheckInFlight = false;

async function checkLibraryChanges() {
  if (_changeCheckInFlight || document.visibilityState !== "visible") return;
  _changeCheckInFlight = true;
  try {
    const q = _lastLibraryRevision ? `?since=${encodeURIComponent(_lastLibraryRevision)}` : "";
    const res = await api(`/api/changes${q}`);
    if (res && res.revision) {
      const changed = Boolean(_lastLibraryRevision && res.changed);
      _lastLibraryRevision = res.revision;
      if (changed) {
        await loadDiscovery(false);
        toast("New captures detected - library updated", "info");
      }
    }
  } catch {
    // ignore transient poll errors
  } finally {
    _changeCheckInFlight = false;
  }
}

// initial load

document.addEventListener("DOMContentLoaded", async () => {
  bindEvents();
  await Promise.all([refreshRemoteStatus(), loadDiscovery(false), refreshDriveStatus()]);
  checkUpdates(false);
  checkLibraryChanges();
  setInterval(checkLibraryChanges, 15000);
  window.addEventListener("focus", checkLibraryChanges);
});
