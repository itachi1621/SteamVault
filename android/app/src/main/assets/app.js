(() => {
  const STORAGE_KEY = "steamvault_android_machines_v1";
  const ACTIVE_KEY = "steamvault_android_active_v1";
  const RELEASES_API = "https://api.github.com/repos/itachi1621/SteamVault/releases/latest";

  const bridge = window.SteamVaultAndroid || null;
  const pendingCallbacks = new Map();
  let cbSeq = 1;

  window.__svBridgeCallback = (id, payloadJson) => {
    const resolve = pendingCallbacks.get(id);
    if (!resolve) return;
    pendingCallbacks.delete(id);
    try {
      resolve(JSON.parse(payloadJson));
    } catch {
      resolve({ status: 0, error: "Invalid bridge response" });
    }
  };

  window.__svProgress = (action, done, total) => {
    if (action === "save") {
      batchSaveBtn.textContent = `Saving ${done}/${total}...`;
    } else if (action === "share") {
      batchShareBtn.textContent = `Preparing ${done}/${total}...`;
    }
  };

  function callBridge(method, ...args) {
    return new Promise((resolve) => {
      if (!bridge || typeof bridge[method] !== "function") {
        resolve({ status: 0, error: "Android bridge unavailable" });
        return;
      }
      const id = `cb_${cbSeq++}`;
      pendingCallbacks.set(id, resolve);
      bridge[method](id, ...args);
    });
  }

  function getAppVersion() {
    try {
      return (bridge && bridge.getAppVersion && bridge.getAppVersion()) || "1.3.4";
    } catch {
      return "1.3.4";
    }
  }

  function compareSemver(a, b) {
    const pa = String(a || "0").replace(/^v/i, "").split(".").map((n) => parseInt(n, 10) || 0);
    const pb = String(b || "0").replace(/^v/i, "").split(".").map((n) => parseInt(n, 10) || 0);
    for (let i = 0; i < 3; i++) {
      if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) - (pb[i] || 0);
    }
    return 0;
  }

  function normalizeBaseUrl(raw) {
    let val = (raw || "").trim().replace(/\/+$/, "");
    if (!val) return "";
    if (!/^https?:\/\//i.test(val)) {
      val = `http://${val}`;
    }
    try {
      const u = new URL(val);
      if (!u.port && u.protocol === "http:") {
        u.port = "8766";
      }
      return u.origin;
    } catch {
      return val;
    }
  }

  function withPin(url, pin) {
    if (!pin) return url;
    const sep = url.includes("?") ? "&" : "?";
    return `${url}${sep}pin=${encodeURIComponent(pin)}`;
  }

  function formatDuration(sec) {
    if (!sec || typeof sec !== "number") return "MP4";
    const s = Math.max(0, Math.round(sec));
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return `${m}:${String(rem).padStart(2, "0")}`;
  }

  function formatSize(bytes) {
    if (!bytes) return "";
    if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }

  function gameInitials(name) {
    const words = String(name || "SV").trim().split(/\s+/).filter(Boolean);
    if (words.length >= 2) return (words[0][0] + words[1][0]).toUpperCase();
    return String(name || "SV").slice(0, 2).toUpperCase();
  }

  // State
  const state = {
    view: "machines", // "machines" | "games" | "media"
    machines: loadMachines(),
    discovered: [],
    activeMachine: null,
    games: [],
    activeGame: null,
    media: [],
    filteredMedia: [],
    mediaFilter: "all",
    selectMode: false,
    selectedIds: new Set(),
    lbIndex: -1,
    pendingPinPeer: null,
    updateDownloadUrl: "",
    lastRevision: "",
  };

  function loadMachines() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function saveMachines() {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state.machines));
  }

  // DOM refs
  const backBtn = document.getElementById("backBtn");
  const brandLogo = document.getElementById("brandLogo");
  const topbarTitle = document.getElementById("topbarTitle");
  const topbarSub = document.getElementById("topbarSub");
  const statusDot = document.getElementById("statusDot");
  const activeMachineLabel = document.getElementById("activeMachineLabel");
  const machinesBtn = document.getElementById("machinesBtn");
  const refreshBtn = document.getElementById("refreshBtn");

  const updateBanner = document.getElementById("updateBanner");
  const updateBannerTitle = document.getElementById("updateBannerTitle");
  const updateBannerSub = document.getElementById("updateBannerSub");
  const updateDownloadBtn = document.getElementById("updateDownloadBtn");
  const appVersionLabel = document.getElementById("appVersionLabel");
  const updateStatusText = document.getElementById("updateStatusText");
  const checkUpdateBtn = document.getElementById("checkUpdateBtn");

  const viewMachines = document.getElementById("viewMachines");
  const viewGames = document.getElementById("viewGames");
  const viewMedia = document.getElementById("viewMedia");

  const scanLanBtn = document.getElementById("scanLanBtn");
  const scanStatus = document.getElementById("scanStatus");
  const discoveredSection = document.getElementById("discoveredSection");
  const discoveredList = document.getElementById("discoveredList");
  const savedList = document.getElementById("savedList");

  const gameSearch = document.getElementById("gameSearch");
  const gamesStatus = document.getElementById("gamesStatus");
  const gamesGrid = document.getElementById("gamesGrid");

  const normalFilterBar = document.getElementById("normalFilterBar");
  const selectBar = document.getElementById("selectBar");
  const selectedCountLabel = document.getElementById("selectedCountLabel");
  const enterSelectBtn = document.getElementById("enterSelectBtn");
  const selectAllBtn = document.getElementById("selectAllBtn");
  const cancelSelectBtn = document.getElementById("cancelSelectBtn");
  const batchActionBar = document.getElementById("batchActionBar");
  const batchSaveBtn = document.getElementById("batchSaveBtn");
  const batchShareBtn = document.getElementById("batchShareBtn");

  const mediaCount = document.getElementById("mediaCount");
  const mediaStatus = document.getElementById("mediaStatus");
  const mediaGrid = document.getElementById("mediaGrid");

  const addModal = document.getElementById("addModal");
  const addMachineForm = document.getElementById("addMachineForm");
  const inputName = document.getElementById("inputName");
  const inputHost = document.getElementById("inputHost");
  const inputPin = document.getElementById("inputPin");
  const addError = document.getElementById("addError");

  const pinModal = document.getElementById("pinModal");
  const pinForm = document.getElementById("pinForm");
  const pinPromptInput = document.getElementById("pinPromptInput");
  const pinError = document.getElementById("pinError");
  const pinModalDesc = document.getElementById("pinModalDesc");

  const lightbox = document.getElementById("lightbox");
  const lbTitle = document.getElementById("lbTitle");
  const lbSub = document.getElementById("lbSub");
  const lbStage = document.getElementById("lbStage");
  const lbSaveBtn = document.getElementById("lbSaveBtn");
  const lbShareBtn = document.getElementById("lbShareBtn");
  const toastEl = document.getElementById("toast");

  let toastTimer = null;
  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.add("hidden"), 2500);
  }

  function exitSelectMode() {
    state.selectMode = false;
    state.selectedIds.clear();
    updateSelectionUi();
    if (state.view === "media") renderMedia();
  }

  function updateSelectionUi() {
    const inSelect = state.selectMode && state.view === "media";
    normalFilterBar.classList.toggle("hidden", inSelect);
    selectBar.classList.toggle("hidden", !inSelect);

    const count = state.selectedIds.size;
    selectedCountLabel.textContent = `${count} selected`;

    const showBatch = inSelect && count > 0;
    batchActionBar.classList.toggle("hidden", !showBatch);
    document.body.classList.toggle("has-batch-bar", showBatch);

    batchSaveBtn.textContent = `Save (${count})`;
    batchShareBtn.textContent = `Share (${count})`;
    selectAllBtn.textContent =
      count > 0 && count === state.filteredMedia.length ? "Clear All" : "Select All";
  }

  function setView(view) {
    if (view !== "media" && state.selectMode) {
      state.selectMode = false;
      state.selectedIds.clear();
    }
    state.view = view;
    viewMachines.classList.toggle("hidden", view !== "machines");
    viewGames.classList.toggle("hidden", view !== "games");
    viewMedia.classList.toggle("hidden", view !== "media");
    updateSelectionUi();

    if (view === "machines") {
      backBtn.classList.add("hidden");
      brandLogo.classList.remove("hidden");
      topbarTitle.textContent = "SteamVault";
      topbarSub.textContent = "Local & Tailscale";
    } else if (view === "games") {
      backBtn.classList.add("hidden");
      brandLogo.classList.remove("hidden");
      topbarTitle.textContent = state.activeMachine ? state.activeMachine.name : "Library";
      topbarSub.textContent = state.activeMachine ? state.activeMachine.url.replace(/^https?:\/\//, "") : "";
    } else if (view === "media") {
      backBtn.classList.remove("hidden");
      brandLogo.classList.add("hidden");
      topbarTitle.textContent = state.activeGame ? state.activeGame.name : "Captures";
      topbarSub.textContent = state.activeMachine ? state.activeMachine.name : "";
    }
  }

  function updateMachinePill() {
    if (state.activeMachine) {
      statusDot.className = "status-dot online";
      activeMachineLabel.textContent = state.activeMachine.name;
    } else {
      statusDot.className = "status-dot offline";
      activeMachineLabel.textContent = "Machines";
    }
  }

  async function apiGet(machine, path) {
    const url = `${machine.url}${path}`;
    const res = await callBridge("httpGet", url, machine.pin || "");
    if (!res || res.status === 0) {
      throw new Error((res && res.error) || "Could not reach machine");
    }
    if (res.status === 401) {
      const err = new Error("PIN required or invalid");
      err.status = 401;
      throw err;
    }
    if (res.status < 200 || res.status >= 300) {
      throw new Error(`HTTP ${res.status}`);
    }
    return JSON.parse(res.body);
  }

  async function checkForUpdates(silent) {
    const current = getAppVersion();
    appVersionLabel.textContent = `SteamVault Android v${current}`;
    if (!silent) {
      checkUpdateBtn.disabled = true;
      updateStatusText.textContent = "Checking GitHub Releases...";
    }
    try {
      const res = await callBridge("httpGet", RELEASES_API, "");
      if (!res || res.status < 200 || res.status >= 300) {
        throw new Error("Could not reach GitHub");
      }
      const data = JSON.parse(res.body);
      const latestTag = data.tag_name || "";
      const assets = Array.isArray(data.assets) ? data.assets : [];
      const apk = assets.find((a) => /\.apk$/i.test(a.name));
      const dlUrl = (apk && apk.browser_download_url) || data.html_url || "";

      if (latestTag && compareSemver(latestTag, current) > 0) {
        state.updateDownloadUrl = dlUrl;
        updateBannerTitle.textContent = `SteamVault ${latestTag} available`;
        updateBannerSub.textContent = `You are on v${current}. Tap to download the new APK.`;
        updateBanner.classList.remove("hidden");
        updateStatusText.textContent = `Update available: ${latestTag}`;
        if (!silent) showToast(`Update ${latestTag} available!`);
      } else {
        updateBanner.classList.add("hidden");
        updateStatusText.textContent = `Up to date (latest: ${latestTag || `v${current}`})`;
        if (!silent) showToast("You're on the latest version!");
      }
    } catch (err) {
      if (!silent) {
        updateStatusText.textContent = `Update check failed: ${err.message}`;
        showToast("Could not check for updates");
      }
    } finally {
      if (!silent) checkUpdateBtn.disabled = false;
    }
  }

  function renderSavedMachines() {
    if (state.machines.length === 0) {
      savedList.innerHTML = `<div class="empty-state">No saved machines yet. Tap <strong>Scan Wi-Fi</strong> or <strong>Add IP / Tailscale</strong> above.</div>`;
      return;
    }
    savedList.innerHTML = state.machines
      .map((m) => {
        const isActive = state.activeMachine && state.activeMachine.url === m.url;
        return `
          <div class="machine-card ${isActive ? "active" : ""}">
            <div class="machine-info">
              <strong>
                <span class="status-dot ${m.online ? "online" : "offline"}"></span>
                ${escapeHtml(m.name)}
              </strong>
              <small>${escapeHtml(m.url)}${m.pin ? " • PIN saved" : ""}</small>
            </div>
            <div class="machine-actions">
              <button class="btn btn-primary btn-sm" data-connect-url="${escapeAttr(m.url)}" type="button">Open</button>
              <button class="btn btn-danger" data-delete-url="${escapeAttr(m.url)}" type="button" aria-label="Remove">&times;</button>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function renderDiscovered() {
    if (state.discovered.length === 0) {
      discoveredSection.classList.add("hidden");
      return;
    }
    discoveredSection.classList.remove("hidden");
    discoveredList.innerHTML = state.discovered
      .map(
        (p) => `
        <div class="machine-card">
          <div class="machine-info">
            <strong>
              <span class="status-dot online"></span>
              ${escapeHtml(p.name)}
            </strong>
            <small>${escapeHtml(p.url)}${p.require_pin ? " • PIN required" : ""}</small>
          </div>
          <div class="machine-actions">
            <button class="btn btn-primary btn-sm" data-discovered-url="${escapeAttr(p.url)}" type="button">Connect</button>
          </div>
        </div>
      `
      )
      .join("");
  }

  async function scanLan() {
    scanLanBtn.disabled = true;
    scanStatus.classList.remove("hidden");
    scanStatus.textContent = "Scanning Wi-Fi for SteamVault hosts...";
    const peers = await callBridge("scanLanPeers");
    scanLanBtn.disabled = false;
    state.discovered = Array.isArray(peers) ? peers : [];
    renderDiscovered();
    if (state.discovered.length === 0) {
      scanStatus.textContent = "No hosts replied on Wi-Fi. Make sure LAN Sharing is on, or add a Tailscale / LAN IP manually.";
    } else {
      scanStatus.textContent = `Found ${state.discovered.length} SteamVault ${state.discovered.length === 1 ? "host" : "hosts"} on your network.`;
    }
  }

  async function pingSavedMachines() {
    await Promise.all(
      state.machines.map(async (m) => {
        try {
          const info = await apiGet(m, "/api/share/ping");
          m.online = true;
          if (info && info.device_name && !m.customName) {
            m.name = info.device_name;
          }
        } catch (err) {
          m.online = err && err.status === 401;
        }
      })
    );
    renderSavedMachines();
  }

  function upsertMachine(entry) {
    const idx = state.machines.findIndex((m) => m.url === entry.url);
    if (idx >= 0) {
      state.machines[idx] = { ...state.machines[idx], ...entry };
    } else {
      state.machines.unshift(entry);
    }
    saveMachines();
    renderSavedMachines();
  }

  async function connectToMachine(machine) {
    try {
      const ping = await apiGet(machine, "/api/share/ping");
      machine.online = true;
      if (ping && ping.device_name && !machine.customName) {
        machine.name = ping.device_name;
      }
      upsertMachine(machine);
      state.activeMachine = machine;
      localStorage.setItem(ACTIVE_KEY, machine.url);
      updateMachinePill();
      await loadGames(false);
    } catch (err) {
      if (err && err.status === 401) {
        state.pendingPinPeer = machine;
        pinModalDesc.textContent = `${machine.name} (${machine.url}) requires a 6-digit PIN.`;
        pinPromptInput.value = machine.pin || "";
        pinError.classList.add("hidden");
        pinModal.classList.remove("hidden");
        return;
      }
      showToast(`Could not reach ${machine.name}: ${err.message}`);
    }
  }

  async function loadGames(forceRefresh) {
    if (!state.activeMachine) {
      setView("machines");
      return;
    }
    setView("games");
    gamesGrid.innerHTML = "";
    gamesStatus.classList.remove("hidden");
    gamesStatus.textContent = "Loading Steam library...";
    try {
      const data = await apiGet(
        state.activeMachine,
        `/api/discovery${forceRefresh ? "?refresh=true" : ""}`
      );
      state.games = Array.isArray(data.games) ? data.games : [];
      if (data.revision) state.lastRevision = data.revision;
      renderGames();
    } catch (err) {
      gamesStatus.textContent = `Failed to load library: ${err.message}`;
    }
  }

  function renderGames() {
    const q = (gameSearch.value || "").trim().toLowerCase();
    const list = state.games.filter((g) => !q || (g.name || "").toLowerCase().includes(q));
    if (list.length === 0) {
      gamesGrid.innerHTML = "";
      gamesStatus.classList.remove("hidden");
      gamesStatus.textContent = q ? "No matching games." : "No games with screenshots or clips found on this host.";
      return;
    }
    gamesStatus.classList.add("hidden");
    const m = state.activeMachine;
    gamesGrid.innerHTML = list
      .map((g) => {
        const candidates = [];
        if (g.has_local_header) {
          candidates.push(withPin(`${m.url}/api/games/${encodeURIComponent(g.game_id)}/header`, m.pin));
        }
        if (g.cdn_header_url) {
          candidates.push(g.cdn_header_url);
        }
        if (g.fallback_thumb_id) {
          candidates.push(withPin(`${m.url}/api/screenshots/${encodeURIComponent(g.fallback_thumb_id)}/thumb`, m.pin));
        }
        const primaryUrl = candidates[0] || "";
        const fallbackUrl = candidates[1] || "";
        const initials = gameInitials(g.name);

        const photoCount = g.image_count ?? Math.max(0, (g.screenshot_count || 0) - (g.video_count || 0));
        const videoCount = g.video_count || 0;
        const summary = [
          photoCount ? `${photoCount} photo${photoCount === 1 ? "" : "s"}` : "",
          videoCount ? `${videoCount} clip${videoCount === 1 ? "" : "s"}` : "",
        ]
          .filter(Boolean)
          .join(" • ");

        return `
          <button class="game-card" type="button" data-game-id="${escapeAttr(g.game_id)}">
            <div class="game-cover" data-initials="${escapeAttr(initials)}">
              ${
                primaryUrl
                  ? `<img src="${escapeAttr(primaryUrl)}" data-fallback="${escapeAttr(fallbackUrl)}" alt="" loading="lazy" />`
                  : `<span class="game-cover-fallback">${escapeHtml(initials)}</span>`
              }
            </div>
            <div class="game-body">
              <strong>${escapeHtml(g.name)}</strong>
              <span>${escapeHtml(summary || `${g.screenshot_count} items`)}</span>
            </div>
          </button>
        `;
      })
      .join("");

    // Cleanly replace any broken cover image with fallback URL or monogram
    gamesGrid.querySelectorAll(".game-cover img").forEach((img) => {
      img.addEventListener("error", () => {
        const fb = img.dataset.fallback;
        if (fb && img.src !== fb) {
          img.dataset.fallback = "";
          img.src = fb;
        } else {
          const parent = img.parentElement;
          if (parent) {
            parent.innerHTML = `<span class="game-cover-fallback">${escapeHtml(parent.dataset.initials || "SV")}</span>`;
          }
        }
      });
    });
  }

  async function openGame(game) {
    state.activeGame = game;
    state.mediaFilter = "all";
    state.selectMode = false;
    state.selectedIds.clear();
    document.querySelectorAll(".seg-tab").forEach((t) => {
      t.classList.toggle("active", t.dataset.filter === "all");
    });
    setView("media");
    mediaGrid.innerHTML = "";
    mediaStatus.classList.remove("hidden");
    mediaStatus.textContent = "Loading captures...";
    try {
      const data = await apiGet(
        state.activeMachine,
        `/api/games/${encodeURIComponent(game.game_id)}/screenshots`
      );
      state.media = Array.isArray(data.screenshots) ? data.screenshots : [];
      renderMedia();
    } catch (err) {
      mediaStatus.textContent = `Failed to load captures: ${err.message}`;
    }
  }

  function renderMedia() {
    const filtered = state.media.filter((item) => {
      if (state.mediaFilter === "all") return true;
      return item.media_type === state.mediaFilter;
    });
    state.filteredMedia = filtered;
    mediaCount.textContent = `${filtered.length} ${filtered.length === 1 ? "item" : "items"}`;
    updateSelectionUi();

    if (filtered.length === 0) {
      mediaGrid.innerHTML = "";
      mediaStatus.classList.remove("hidden");
      mediaStatus.textContent = "No captures match this filter.";
      return;
    }

    mediaStatus.classList.add("hidden");
    const m = state.activeMachine;
    mediaGrid.innerHTML = filtered
      .map((item, idx) => {
        const thumbUrl = withPin(`${m.url}/api/screenshots/${encodeURIComponent(item.id)}/thumb`, m.pin);
        const isVideo = item.media_type === "video";
        const isSelected = state.selectedIds.has(item.id);
        return `
          <button class="media-tile ${isSelected ? "selected" : ""}" type="button" data-media-idx="${idx}" data-media-id="${escapeAttr(item.id)}">
            <img src="${escapeAttr(thumbUrl)}" alt="" loading="lazy" />
            ${
              state.selectMode
                ? `<span class="select-check">${isSelected ? "✓" : ""}</span>`
                : ""
            }
            ${isVideo ? `<span class="video-badge">▶ ${escapeHtml(formatDuration(item.duration_seconds))}</span>` : ""}
          </button>
        `;
      })
      .join("");
  }

  function toggleItemSelection(id) {
    if (state.selectedIds.has(id)) {
      state.selectedIds.delete(id);
    } else {
      state.selectedIds.add(id);
    }
    const tile = mediaGrid.querySelector(`.media-tile[data-media-id="${CSS.escape(id)}"]`);
    if (tile) {
      const selected = state.selectedIds.has(id);
      tile.classList.toggle("selected", selected);
      const check = tile.querySelector(".select-check");
      if (check) check.textContent = selected ? "✓" : "";
    }
    updateSelectionUi();
  }

  function buildSelectedPayload() {
    const m = state.activeMachine;
    return state.filteredMedia
      .filter((item) => state.selectedIds.has(item.id))
      .map((item) => {
        const isVideo = item.media_type === "video";
        return {
          url: `${m.url}/api/screenshots/${encodeURIComponent(item.id)}/${isVideo ? "video" : "image"}`,
          filename: item.filename || (isVideo ? `${item.id}.mp4` : `${item.id}.jpg`),
          mimeType: guessMime(item),
        };
      });
  }

  function openLightbox(idx) {
    if (idx < 0 || idx >= state.filteredMedia.length) return;
    state.lbIndex = idx;
    const item = state.filteredMedia[idx];
    const m = state.activeMachine;
    const isVideo = item.media_type === "video";
    const fullUrl = withPin(
      `${m.url}/api/screenshots/${encodeURIComponent(item.id)}/${isVideo ? "video" : "image"}`,
      m.pin
    );

    lbTitle.textContent = item.filename || item.game_name || "Capture";
    lbSub.textContent = [
      `${idx + 1} / ${state.filteredMedia.length}`,
      isVideo ? `Video • ${formatDuration(item.duration_seconds)}` : "Screenshot",
      formatSize(item.size_bytes),
    ]
      .filter(Boolean)
      .join(" • ");

    const prevBtn = document.getElementById("lbPrevBtn");
    const nextBtn = document.getElementById("lbNextBtn");
    if (prevBtn) prevBtn.disabled = idx <= 0;
    if (nextBtn) nextBtn.disabled = idx >= state.filteredMedia.length - 1;

    if (isVideo) {
      lbStage.innerHTML = `<video src="${escapeAttr(fullUrl)}" controls playsinline autoplay></video>`;
    } else {
      lbStage.innerHTML = `<img src="${escapeAttr(fullUrl)}" alt="" draggable="false" />`;
    }

    lightbox.classList.remove("hidden");
  }

  function closeLightbox() {
    lbStage.innerHTML = "";
    lightbox.classList.add("hidden");
    state.lbIndex = -1;
  }

  function getActiveLightboxItem() {
    if (state.lbIndex < 0 || state.lbIndex >= state.filteredMedia.length) return null;
    return state.filteredMedia[state.lbIndex];
  }

  function guessMime(item) {
    if (item.media_type === "video") return "video/mp4";
    const name = (item.filename || "").toLowerCase();
    if (name.endsWith(".png")) return "image/png";
    if (name.endsWith(".webp")) return "image/webp";
    return "image/jpeg";
  }

  // Hardware back handler
  window.__svHandleBack = () => {
    if (!lightbox.classList.contains("hidden")) {
      closeLightbox();
      return true;
    }
    if (!addModal.classList.contains("hidden")) {
      addModal.classList.add("hidden");
      return true;
    }
    if (!pinModal.classList.contains("hidden")) {
      pinModal.classList.add("hidden");
      return true;
    }
    if (state.selectMode) {
      exitSelectMode();
      return true;
    }
    if (state.view === "media") {
      setView("games");
      return true;
    }
    if (state.view === "games" && state.machines.length > 0) {
      setView("machines");
      return true;
    }
    return false;
  };

  // Event wiring
  backBtn.addEventListener("click", () => {
    if (state.selectMode) {
      exitSelectMode();
    } else if (state.view === "media") {
      setView("games");
    }
  });

  machinesBtn.addEventListener("click", () => {
    if (state.view === "machines" && state.activeMachine) {
      setView("games");
    } else {
      setView("machines");
      pingSavedMachines();
    }
  });

  refreshBtn.addEventListener("click", () => {
    if (state.view === "machines") {
      scanLan();
      pingSavedMachines();
    } else if (state.view === "games") {
      loadGames(true);
    } else if (state.view === "media" && state.activeGame) {
      openGame(state.activeGame);
    }
  });

  checkUpdateBtn.addEventListener("click", () => checkForUpdates(false));
  updateDownloadBtn.addEventListener("click", () => {
    if (state.updateDownloadUrl && bridge && bridge.openExternalUrl) {
      bridge.openExternalUrl(state.updateDownloadUrl);
    }
  });

  scanLanBtn.addEventListener("click", scanLan);

  document.getElementById("openAddModalBtn").addEventListener("click", () => {
    addError.classList.add("hidden");
    addMachineForm.reset();
    addModal.classList.remove("hidden");
  });

  document.getElementById("closeAddModalBtn").addEventListener("click", () => addModal.classList.add("hidden"));
  document.getElementById("addModalBackdrop").addEventListener("click", () => addModal.classList.add("hidden"));

  addMachineForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const url = normalizeBaseUrl(inputHost.value);
    const customName = inputName.value.trim();
    const pin = inputPin.value.trim();
    if (!url) return;

    addError.classList.add("hidden");
    const entry = {
      name: customName || url.replace(/^https?:\/\//, ""),
      customName: Boolean(customName),
      url,
      pin,
      online: false,
    };

    try {
      const ping = await apiGet(entry, "/api/share/ping");
      entry.online = true;
      if (ping && ping.device_name && !entry.customName) {
        entry.name = ping.device_name;
      }
      addModal.classList.add("hidden");
      upsertMachine(entry);
      state.activeMachine = entry;
      localStorage.setItem(ACTIVE_KEY, entry.url);
      updateMachinePill();
      await loadGames(false);
    } catch (err) {
      addError.textContent = err.message || "Could not connect to that host";
      addError.classList.remove("hidden");
    }
  });

  document.getElementById("closePinModalBtn").addEventListener("click", () => pinModal.classList.add("hidden"));
  document.getElementById("pinModalBackdrop").addEventListener("click", () => pinModal.classList.add("hidden"));

  pinForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.pendingPinPeer) return;
    const candidate = { ...state.pendingPinPeer, pin: pinPromptInput.value.trim() };
    try {
      const ping = await apiGet(candidate, "/api/share/ping");
      candidate.online = true;
      if (ping && ping.device_name && !candidate.customName) {
        candidate.name = ping.device_name;
      }
      pinModal.classList.add("hidden");
      state.pendingPinPeer = null;
      upsertMachine(candidate);
      state.activeMachine = candidate;
      localStorage.setItem(ACTIVE_KEY, candidate.url);
      updateMachinePill();
      await loadGames(false);
    } catch (err) {
      pinError.textContent = err.message || "Invalid PIN";
      pinError.classList.remove("hidden");
    }
  });

  discoveredList.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-discovered-url]");
    if (!btn) return;
    const peer = state.discovered.find((p) => p.url === btn.dataset.discoveredUrl);
    if (!peer) return;
    connectToMachine({
      name: peer.name,
      customName: false,
      url: peer.url,
      pin: "",
      online: true,
    });
  });

  savedList.addEventListener("click", (e) => {
    const delBtn = e.target.closest("[data-delete-url]");
    if (delBtn) {
      const url = delBtn.dataset.deleteUrl;
      state.machines = state.machines.filter((m) => m.url !== url);
      if (state.activeMachine && state.activeMachine.url === url) {
        state.activeMachine = null;
        localStorage.removeItem(ACTIVE_KEY);
        updateMachinePill();
      }
      saveMachines();
      renderSavedMachines();
      return;
    }
    const connBtn = e.target.closest("[data-connect-url]");
    if (connBtn) {
      const m = state.machines.find((x) => x.url === connBtn.dataset.connectUrl);
      if (m) connectToMachine(m);
    }
  });

  gameSearch.addEventListener("input", renderGames);

  gamesGrid.addEventListener("click", (e) => {
    const card = e.target.closest("[data-game-id]");
    if (!card) return;
    const g = state.games.find((x) => String(x.game_id) === card.dataset.gameId);
    if (g) openGame(g);
  });

  document.querySelectorAll(".seg-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".seg-tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      state.mediaFilter = tab.dataset.filter || "all";
      renderMedia();
    });
  });

  enterSelectBtn.addEventListener("click", () => {
    state.selectMode = true;
    state.selectedIds.clear();
    renderMedia();
  });

  cancelSelectBtn.addEventListener("click", exitSelectMode);

  selectAllBtn.addEventListener("click", () => {
    if (state.selectedIds.size === state.filteredMedia.length) {
      state.selectedIds.clear();
    } else {
      state.filteredMedia.forEach((item) => state.selectedIds.add(item.id));
    }
    renderMedia();
  });

  // Long-press on a media tile enters multi-select mode (tolerates minor thumb jitter < 14px)
  let longPressTimer = null;
  let longPressFired = false;
  let pressStartX = 0;
  let pressStartY = 0;

  mediaGrid.addEventListener("contextmenu", (e) => {
    if (e.target.closest(".media-tile")) {
      e.preventDefault();
    }
  });

  mediaGrid.addEventListener("pointerdown", (e) => {
    const tile = e.target.closest(".media-tile");
    if (!tile || state.selectMode) return;
    longPressFired = false;
    pressStartX = e.clientX;
    pressStartY = e.clientY;
    clearTimeout(longPressTimer);
    longPressTimer = setTimeout(() => {
      longPressFired = true;
      state.selectMode = true;
      state.selectedIds.add(tile.dataset.mediaId);
      if (navigator.vibrate) navigator.vibrate(25);
      renderMedia();
    }, 360);
  });

  mediaGrid.addEventListener("pointermove", (e) => {
    if (!longPressTimer) return;
    const dx = Math.abs(e.clientX - pressStartX);
    const dy = Math.abs(e.clientY - pressStartY);
    if (dx > 14 || dy > 14) {
      clearTimeout(longPressTimer);
      longPressTimer = null;
    }
  });

  const cancelLongPress = () => {
    clearTimeout(longPressTimer);
    longPressTimer = null;
  };
  mediaGrid.addEventListener("pointerup", cancelLongPress);
  mediaGrid.addEventListener("pointercancel", cancelLongPress);

  mediaGrid.addEventListener("click", (e) => {
    const tile = e.target.closest("[data-media-idx]");
    if (!tile) return;
    if (longPressFired) {
      longPressFired = false;
      return;
    }
    if (state.selectMode) {
      toggleItemSelection(tile.dataset.mediaId);
    } else {
      openLightbox(Number(tile.dataset.mediaIdx));
    }
  });

  batchSaveBtn.addEventListener("click", async () => {
    const payload = buildSelectedPayload();
    if (payload.length === 0 || !state.activeMachine) return;
    batchSaveBtn.disabled = true;
    batchShareBtn.disabled = true;
    batchSaveBtn.textContent = `Saving 0/${payload.length}...`;
    const res = await callBridge("saveMultipleMedia", JSON.stringify(payload), state.activeMachine.pin || "");
    batchSaveBtn.disabled = false;
    batchShareBtn.disabled = false;
    if (res && res.ok) {
      exitSelectMode();
    } else {
      updateSelectionUi();
    }
  });

  batchShareBtn.addEventListener("click", async () => {
    const payload = buildSelectedPayload();
    if (payload.length === 0 || !state.activeMachine) return;
    batchSaveBtn.disabled = true;
    batchShareBtn.disabled = true;
    batchShareBtn.textContent = `Preparing 0/${payload.length}...`;
    await callBridge("shareMultipleMedia", JSON.stringify(payload), state.activeMachine.pin || "");
    batchSaveBtn.disabled = false;
    batchShareBtn.disabled = false;
    updateSelectionUi();
  });

  document.getElementById("lbCloseBtn").addEventListener("click", closeLightbox);
  document.getElementById("lbPrevBtn").addEventListener("click", () => {
    if (state.lbIndex > 0) openLightbox(state.lbIndex - 1);
  });
  document.getElementById("lbNextBtn").addEventListener("click", () => {
    if (state.lbIndex < state.filteredMedia.length - 1) openLightbox(state.lbIndex + 1);
  });

  // Swipe left/right on lightbox stage to navigate to next/previous capture
  let lbTouchStartX = 0;
  let lbTouchStartY = 0;
  let lbSwipeDx = 0;
  let lbSwipeActive = false;
  let lbSwipeAxis = null; // "x" | "y" | null

  function getLbMediaEl() {
    return lbStage.querySelector("img, video");
  }

  lbStage.addEventListener(
    "touchstart",
    (e) => {
      if (e.touches.length !== 1 || lightbox.classList.contains("hidden")) return;
      lbTouchStartX = e.touches[0].clientX;
      lbTouchStartY = e.touches[0].clientY;
      lbSwipeDx = 0;
      lbSwipeActive = true;
      lbSwipeAxis = null;
    },
    { passive: true }
  );

  lbStage.addEventListener(
    "touchmove",
    (e) => {
      if (!lbSwipeActive || e.touches.length !== 1) return;
      const dx = e.touches[0].clientX - lbTouchStartX;
      const dy = e.touches[0].clientY - lbTouchStartY;

      if (!lbSwipeAxis) {
        if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return;
        lbSwipeAxis = Math.abs(dx) >= Math.abs(dy) ? "x" : "y";
      }
      if (lbSwipeAxis !== "x") return;

      const canPrev = state.lbIndex > 0;
      const canNext = state.lbIndex < state.filteredMedia.length - 1;
      const atEdge = (dx > 0 && !canPrev) || (dx < 0 && !canNext);
      lbSwipeDx = atEdge ? dx * 0.25 : dx;

      const mediaEl = getLbMediaEl();
      if (mediaEl) {
        lbStage.classList.add("swiping");
        mediaEl.style.transform = `translateX(${lbSwipeDx.toFixed(1)}px)`;
        mediaEl.style.opacity = String(Math.max(0.45, 1 - Math.abs(lbSwipeDx) / 420));
      }
    },
    { passive: true }
  );

  function finishLbSwipe() {
    if (!lbSwipeActive) return;
    lbSwipeActive = false;
    lbStage.classList.remove("swiping");
    const mediaEl = getLbMediaEl();
    const threshold = 55;

    if (lbSwipeAxis === "x" && lbSwipeDx <= -threshold && state.lbIndex < state.filteredMedia.length - 1) {
      openLightbox(state.lbIndex + 1);
    } else if (lbSwipeAxis === "x" && lbSwipeDx >= threshold && state.lbIndex > 0) {
      openLightbox(state.lbIndex - 1);
    } else if (mediaEl) {
      mediaEl.style.transform = "";
      mediaEl.style.opacity = "";
    }
    lbSwipeDx = 0;
    lbSwipeAxis = null;
  }

  lbStage.addEventListener("touchend", finishLbSwipe);
  lbStage.addEventListener("touchcancel", finishLbSwipe);

  lbSaveBtn.addEventListener("click", async () => {
    const item = getActiveLightboxItem();
    if (!item || !state.activeMachine) return;
    const isVideo = item.media_type === "video";
    const url = `${state.activeMachine.url}/api/screenshots/${encodeURIComponent(item.id)}/${isVideo ? "video" : "image"}`;
    lbSaveBtn.disabled = true;
    lbSaveBtn.textContent = "Saving...";
    const res = await callBridge(
      "saveMedia",
      url,
      item.filename || (isVideo ? "clip.mp4" : "screenshot.jpg"),
      guessMime(item),
      state.activeMachine.pin || ""
    );
    lbSaveBtn.disabled = false;
    lbSaveBtn.textContent = "Save to Phone";
    if (res && res.ok) showToast(res.message || "Saved to gallery");
  });

  lbShareBtn.addEventListener("click", async () => {
    const item = getActiveLightboxItem();
    if (!item || !state.activeMachine) return;
    const isVideo = item.media_type === "video";
    const url = `${state.activeMachine.url}/api/screenshots/${encodeURIComponent(item.id)}/${isVideo ? "video" : "image"}`;
    lbShareBtn.disabled = true;
    lbShareBtn.textContent = "Preparing...";
    await callBridge(
      "shareMedia",
      url,
      item.filename || (isVideo ? "clip.mp4" : "screenshot.jpg"),
      guessMime(item),
      state.activeMachine.pin || ""
    );
    lbShareBtn.disabled = false;
    lbShareBtn.textContent = "Share";
  });

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function escapeAttr(str) {
    return escapeHtml(str).replace(/'/g, "&#39;");
  }

  // Fast background change check (polls /api/changes every 15s + on app resume)
  let changePollBusy = false;
  async function checkRemoteChanges() {
    if (
      changePollBusy ||
      !state.activeMachine ||
      state.view === "machines" ||
      state.selectMode ||
      !lightbox.classList.contains("hidden") ||
      document.visibilityState !== "visible"
    ) {
      return;
    }
    changePollBusy = true;
    try {
      const q = state.lastRevision ? `?since=${encodeURIComponent(state.lastRevision)}` : "";
      const res = await apiGet(state.activeMachine, `/api/changes${q}`);
      if (res && res.revision) {
        const changed = Boolean(state.lastRevision && res.changed);
        state.lastRevision = res.revision;
        if (changed) {
          if (state.view === "games") {
            const disc = await apiGet(state.activeMachine, "/api/discovery");
            state.games = Array.isArray(disc.games) ? disc.games : [];
            renderGames();
            showToast("Library updated - new captures found");
          } else if (state.view === "media" && state.activeGame) {
            const data = await apiGet(
              state.activeMachine,
              `/api/games/${encodeURIComponent(state.activeGame.game_id)}/screenshots`
            );
            state.media = Array.isArray(data.screenshots) ? data.screenshots : [];
            renderMedia();
            showToast("New captures added");
          }
        }
      }
    } catch {
      // Older v1.2/v1.3.0 hosts without /api/changes simply skip polling
    } finally {
      changePollBusy = false;
    }
  }

  // Pull-to-refresh gesture (works at top of Games, Media, and Machines views)
  const ptrIndicator = document.getElementById("ptrIndicator");
  const ptrIcon = document.getElementById("ptrIcon");
  const PTR_THRESHOLD = 72;
  const PTR_MAX_PULL = 128;
  let ptrStartY = 0;
  let ptrPullDist = 0;
  let ptrTracking = false;
  let ptrRefreshing = false;
  let ptrHapticFired = false;

  function canPullToRefresh() {
    if (ptrRefreshing) return false;
    if (window.scrollY > 2) return false;
    if (!lightbox.classList.contains("hidden")) return false;
    if (!addModal.classList.contains("hidden")) return false;
    if (!pinModal.classList.contains("hidden")) return false;
    return true;
  }

  function resetPtr() {
    ptrIndicator.classList.remove("pulling", "ready", "refreshing");
    ptrIndicator.style.transform = "";
    ptrIndicator.style.opacity = "";
    ptrIcon.style.transform = "";
  }

  async function runPullRefresh() {
    ptrRefreshing = true;
    ptrIndicator.classList.remove("pulling", "ready");
    ptrIndicator.classList.add("refreshing");
    ptrIndicator.style.transform = "translate(-50%, 16px) scale(1)";
    ptrIndicator.style.opacity = "1";
    ptrIcon.style.transform = "";

    try {
      if (state.view === "machines") {
        await Promise.all([scanLan(), pingSavedMachines()]);
      } else if (state.activeMachine) {
        const prevRev = state.lastRevision;
        let changed = true;
        try {
          const q = prevRev ? `?since=${encodeURIComponent(prevRev)}` : "";
          const chk = await apiGet(state.activeMachine, `/api/changes${q}`);
          if (chk && chk.revision) {
            changed = !prevRev || Boolean(chk.changed);
            state.lastRevision = chk.revision;
          }
        } catch {
          changed = true;
        }

        if (state.view === "games") {
          const disc = await apiGet(
            state.activeMachine,
            `/api/discovery${changed ? "?refresh=true" : ""}`
          );
          state.games = Array.isArray(disc.games) ? disc.games : [];
          if (disc.revision) state.lastRevision = disc.revision;
          renderGames();
          showToast(changed ? "Library updated" : "Library is up to date");
        } else if (state.view === "media" && state.activeGame) {
          const prevCount = state.media.length;
          if (changed) {
            await apiGet(state.activeMachine, "/api/discovery?refresh=true").catch(() => {});
          }
          const data = await apiGet(
            state.activeMachine,
            `/api/games/${encodeURIComponent(state.activeGame.game_id)}/screenshots`
          );
          state.media = Array.isArray(data.screenshots) ? data.screenshots : [];
          renderMedia();
          const diff = state.media.length - prevCount;
          if (diff > 0) {
            showToast(`Found ${diff} new ${diff === 1 ? "capture" : "captures"}`);
          } else {
            showToast(changed ? "Captures refreshed" : "No new captures yet");
          }
        }
      }
    } catch (err) {
      showToast(`Refresh failed: ${err.message || "error"}`);
    } finally {
      ptrRefreshing = false;
      resetPtr();
    }
  }

  document.addEventListener(
    "touchstart",
    (e) => {
      if (e.touches.length !== 1 || !canPullToRefresh()) return;
      ptrStartY = e.touches[0].clientY;
      ptrPullDist = 0;
      ptrTracking = true;
      ptrHapticFired = false;
    },
    { passive: true }
  );

  document.addEventListener(
    "touchmove",
    (e) => {
      if (!ptrTracking || e.touches.length !== 1) return;
      if (window.scrollY > 2) {
        ptrTracking = false;
        resetPtr();
        return;
      }
      const dy = e.touches[0].clientY - ptrStartY;
      if (dy <= 6) {
        ptrPullDist = 0;
        resetPtr();
        return;
      }

      // Rubber-band resistance curve
      ptrPullDist = Math.min(PTR_MAX_PULL, dy * 0.55);
      const progress = Math.min(1, ptrPullDist / PTR_THRESHOLD);
      const translateY = -44 + ptrPullDist * 0.85;
      const scale = 0.65 + progress * 0.35;
      const deg = progress * 240;

      ptrIndicator.classList.add("pulling");
      ptrIndicator.style.opacity = String(Math.min(1, progress * 1.15));
      ptrIndicator.style.transform = `translate(-50%, ${translateY.toFixed(1)}px) scale(${scale.toFixed(2)})`;
      ptrIcon.style.transform = `rotate(${deg.toFixed(0)}deg)`;

      const isReady = ptrPullDist >= PTR_THRESHOLD;
      ptrIndicator.classList.toggle("ready", isReady);
      if (isReady && !ptrHapticFired) {
        ptrHapticFired = true;
        if (navigator.vibrate) navigator.vibrate(15);
      } else if (!isReady) {
        ptrHapticFired = false;
      }
    },
    { passive: true }
  );

  document.addEventListener("touchend", () => {
    if (!ptrTracking) return;
    ptrTracking = false;
    if (ptrPullDist >= PTR_THRESHOLD) {
      runPullRefresh();
    } else {
      resetPtr();
    }
    ptrPullDist = 0;
  });

  document.addEventListener("touchcancel", () => {
    if (!ptrTracking) return;
    ptrTracking = false;
    ptrPullDist = 0;
    resetPtr();
  });

  // Boot
  renderSavedMachines();
  updateMachinePill();
  checkForUpdates(true);
  setInterval(checkRemoteChanges, 15000);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") checkRemoteChanges();
  });

  const lastUrl = localStorage.getItem(ACTIVE_KEY);
  const lastMachine = state.machines.find((m) => m.url === lastUrl);
  if (lastMachine) {
    connectToMachine(lastMachine);
  } else {
    setView("machines");
    scanLan();
    pingSavedMachines();
  }
})();
