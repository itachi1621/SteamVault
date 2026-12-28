(() => {
  const STORAGE_KEY = "steamvault_android_machines_v1";
  const ACTIVE_KEY = "steamvault_android_active_v1";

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
    lbIndex: -1,
    pendingPinPeer: null,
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
    toastTimer = setTimeout(() => toastEl.classList.add("hidden"), 2400);
  }

  function setView(view) {
    state.view = view;
    viewMachines.classList.toggle("hidden", view !== "machines");
    viewGames.classList.toggle("hidden", view !== "games");
    viewMedia.classList.toggle("hidden", view !== "media");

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

  function renderSavedMachines() {
    if (state.machines.length === 0) {
      savedList.innerHTML = `<div class="empty-state">No saved machines yet. Tap <strong>Scan Local Network</strong> or <strong>Add IP / Tailscale</strong> above.</div>`;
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
              <button class="btn btn-primary" data-connect-url="${escapeAttr(m.url)}" type="button">Open</button>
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
            <button class="btn btn-primary" data-discovered-url="${escapeAttr(p.url)}" type="button">Connect</button>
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
        let coverUrl = "";
        if (g.has_local_header) {
          coverUrl = withPin(`${m.url}/api/games/${encodeURIComponent(g.game_id)}/header`, m.pin);
        } else if (g.cdn_header_url) {
          coverUrl = g.cdn_header_url;
        } else if (g.fallback_thumb_id) {
          coverUrl = withPin(`${m.url}/api/screenshots/${encodeURIComponent(g.fallback_thumb_id)}/thumb`, m.pin);
        }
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
            <div class="game-cover">
              ${coverUrl ? `<img src="${escapeAttr(coverUrl)}" alt="" loading="lazy" />` : ""}
            </div>
            <div class="game-body">
              <strong>${escapeHtml(g.name)}</strong>
              <span>${escapeHtml(summary || `${g.screenshot_count} items`)}</span>
            </div>
          </button>
        `;
      })
      .join("");
  }

  async function openGame(game) {
    state.activeGame = game;
    state.mediaFilter = "all";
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
        return `
          <button class="media-tile" type="button" data-media-idx="${idx}">
            <img src="${escapeAttr(thumbUrl)}" alt="" loading="lazy" />
            ${isVideo ? `<span class="video-badge">▶ ${escapeHtml(formatDuration(item.duration_seconds))}</span>` : ""}
          </button>
        `;
      })
      .join("");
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
      isVideo ? `Video • ${formatDuration(item.duration_seconds)}` : "Screenshot",
      formatSize(item.size_bytes),
    ]
      .filter(Boolean)
      .join(" • ");

    if (isVideo) {
      lbStage.innerHTML = `<video src="${escapeAttr(fullUrl)}" controls playsinline autoplay></video>`;
    } else {
      lbStage.innerHTML = `<img src="${escapeAttr(fullUrl)}" alt="" />`;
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
    if (state.view === "media") setView("games");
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

  mediaGrid.addEventListener("click", (e) => {
    const tile = e.target.closest("[data-media-idx]");
    if (!tile) return;
    openLightbox(Number(tile.dataset.mediaIdx));
  });

  document.getElementById("lbCloseBtn").addEventListener("click", closeLightbox);
  document.getElementById("lbPrevBtn").addEventListener("click", () => {
    if (state.lbIndex > 0) openLightbox(state.lbIndex - 1);
  });
  document.getElementById("lbNextBtn").addEventListener("click", () => {
    if (state.lbIndex < state.filteredMedia.length - 1) openLightbox(state.lbIndex + 1);
  });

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

  // Boot
  renderSavedMachines();
  updateMachinePill();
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
