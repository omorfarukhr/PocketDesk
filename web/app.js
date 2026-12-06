"use strict";

const QUALITY_PRESETS = {
  low: { label: "LOW", max_width: 960, quality: 50 },
  hd: { label: "HD", max_width: 1280, quality: 70 },
  fhd: { label: "FHD", max_width: 1920, quality: 84 },
  native: { label: "MAX", max_width: 0, quality: 92 },
};

const state = {
  token: sessionStorage.getItem("pd_token") || "",
  deviceId: localStorage.getItem("pd_device_id") || "",
  cursorSpeed: Number(localStorage.getItem("pd_cursor_speed")) || 2.5,
  controlWs: null,
  termWs: null,
  streaming: false,
  currentDir: "",
  parentDir: null,
  reconnectTimer: null,
  lastFrameUrl: null,
};

const el = (id) => document.getElementById(id);

function showAlert(message, variant = "danger") {
  const box = el("global-alert");
  box.className = `alert alert-${variant}`;
  box.textContent = message;
  box.classList.remove("d-none");
  window.setTimeout(() => box.classList.add("d-none"), 5000);
}

async function apiFetch(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (state.token) {
    headers.set("Authorization", `Bearer ${state.token}`);
  }
  const res = await fetch(path, {
    credentials: "same-origin",
    ...options,
    headers,
  });
  if (res.status === 401) {
    handleAuthLost();
    throw new Error("Session expired. Please sign in.");
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data && data.detail) detail = data.detail;
    } catch (_) {}
    throw new Error(detail);
  }
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res;
}

function handleAuthLost() {
  state.token = "";
  sessionStorage.removeItem("pd_token");
  if (state.controlWs) state.controlWs.close();
  if (state.termWs) state.termWs.close();
  el("auth-view").classList.remove("d-none");
  el("app-views").classList.add("d-none");
  el("bottom-nav").classList.add("d-none");
  el("logout-btn").hidden = true;
  el("sudo-badge-btn").hidden = true;
  el("conn-badge").className = "badge text-bg-secondary";
  el("conn-badge").textContent = "Offline";
}

function enterApp() {
  el("auth-view").classList.add("d-none");
  el("app-views").classList.remove("d-none");
  el("bottom-nav").classList.remove("d-none");
  el("logout-btn").hidden = false;
  el("sudo-badge-btn").hidden = false;
  connectControlWs();
  loadMonitors();
  refreshAuthStatus();
}

// --- PWA Install ---
function setupInstall() {
  const installBtn = el("install-app-btn");
  const supportsWebInstall = typeof Navigator.prototype.install === "function";
  let deferredPrompt = null;

  if (supportsWebInstall) installBtn.hidden = false;

  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredPrompt = event;
    if (!supportsWebInstall) installBtn.hidden = false;
  });

  installBtn.addEventListener("click", async () => {
    if (installBtn.getAttribute("aria-disabled") === "true") return;
    installBtn.setAttribute("aria-disabled", "true");
    try {
      if (supportsWebInstall) {
        await navigator.install();
        installBtn.hidden = true;
      } else if (deferredPrompt) {
        const promptEvent = deferredPrompt;
        deferredPrompt = null;
        await promptEvent.prompt();
        await promptEvent.userChoice;
        installBtn.hidden = true;
      }
    } catch (_) {
    } finally {
      installBtn.removeAttribute("aria-disabled");
    }
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
}

// --- Auth Forms ---
function setupAuth() {
  if (state.deviceId) {
    el("login-device-id").value = state.deviceId;
  }

  el("tab-pair-btn").addEventListener("click", () => {
    el("tab-pair-btn").classList.add("active");
    el("tab-login-btn").classList.remove("active");
    el("pair-form").classList.remove("d-none");
    el("login-form").classList.add("d-none");
  });

  el("tab-login-btn").addEventListener("click", () => {
    el("tab-login-btn").classList.add("active");
    el("tab-pair-btn").classList.remove("active");
    el("login-form").classList.remove("d-none");
    el("pair-form").classList.add("d-none");
  });

  el("pair-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const data = await apiFetch("/api/auth/pair", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          pairing_code: el("pair-code").value.trim(),
          device_name: el("pair-device-name").value.trim(),
          passphrase: el("pair-passphrase").value,
        }),
      });
      state.token = data.token;
      state.deviceId = data.device_id;
      sessionStorage.setItem("pd_token", data.token);
      localStorage.setItem("pd_device_id", data.device_id);
      el("login-device-id").value = data.device_id;
      enterApp();
    } catch (err) {
      showAlert(err.message);
    }
  });

  el("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const data = await apiFetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          device_id: el("login-device-id").value.trim(),
          passphrase: el("login-passphrase").value,
        }),
      });
      state.token = data.token;
      state.deviceId = data.device_id;
      sessionStorage.setItem("pd_token", data.token);
      localStorage.setItem("pd_device_id", data.device_id);
      enterApp();
    } catch (err) {
      showAlert(err.message);
    }
  });

  el("logout-btn").addEventListener("click", async () => {
    try {
      await apiFetch("/api/auth/logout", { method: "POST" });
    } catch (_) {}
    handleAuthLost();
  });
}

async function refreshAuthStatus() {
  try {
    const data = await apiFetch("/api/auth/status");
    const badge = el("sudo-badge-btn");
    const label = el("sudo-badge-text");
    if (data.sudo_active) {
      badge.className = "btn btn-sm btn-success";
      label.textContent = "Sudo On";
    } else {
      badge.className = "btn btn-sm btn-outline-warning";
      label.textContent = "Locked";
    }
    return data;
  } catch (_) {
    return null;
  }
}

// --- Navigation ---
function switchView(viewName) {
  document.querySelectorAll("#app-views > div").forEach((div) => div.classList.add("d-none"));
  el(`view-${viewName}`).classList.remove("d-none");
  document.querySelectorAll(".pd-nav-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewName);
  });

  if (viewName === "files" && !state.currentDir) loadRoots();
  if (viewName === "system") {
    loadStats();
    loadProcesses();
  }
  if (viewName === "security") loadSecurityView();
}

function setupNav() {
  document.querySelectorAll(".pd-nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
  el("sudo-badge-btn").addEventListener("click", () => switchView("security"));
}

// --- WebSocket Control & Screen ---
function wsUrl(path) {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${path}`;
}

function sendControl(payload) {
  if (state.controlWs && state.controlWs.readyState === WebSocket.OPEN) {
    state.controlWs.send(JSON.stringify(payload));
  }
}

function connectControlWs() {
  if (!state.token) return;
  if (state.controlWs && state.controlWs.readyState <= 1) return;

  const badge = el("conn-badge");
  badge.className = "badge text-bg-warning";
  badge.textContent = "Connecting";

  const ws = new WebSocket(wsUrl("/ws/control"));
  ws.binaryType = "blob";
  state.controlWs = ws;

  ws.addEventListener("open", () => {
    ws.send(JSON.stringify({ type: "auth", token: state.token }));
  });

  ws.addEventListener("message", (event) => {
    if (event.data instanceof Blob) {
      if (state.lastFrameUrl) URL.revokeObjectURL(state.lastFrameUrl);
      state.lastFrameUrl = URL.createObjectURL(event.data);
      el("screen-img").src = state.lastFrameUrl;
      return;
    }
    try {
      const msg = JSON.parse(event.data);
      if (msg.type === "auth_ok") {
        badge.className = "badge text-bg-success";
        badge.textContent = "Connected";
        if (state.streaming) startScreenStream();
      } else if (msg.type === "ping") {
        ws.send(JSON.stringify({ type: "pong" }));
      }
    } catch (_) {}
  });

  ws.addEventListener("close", () => {
    badge.className = "badge text-bg-secondary";
    badge.textContent = "Reconnecting";
    if (state.token) {
      window.clearTimeout(state.reconnectTimer);
      state.reconnectTimer = window.setTimeout(connectControlWs, 2500);
    }
  });
}

async function loadMonitors() {
  try {
    const data = await apiFetch("/api/monitors");
    const sel = el("monitor-select");
    sel.replaceChildren();
    data.monitors.forEach((m) => {
      const opt = document.createElement("option");
      opt.value = String(m.index);
      opt.textContent = `Display ${m.index} (${m.width}x${m.height})`;
      sel.appendChild(opt);
    });
  } catch (_) {}
}

function getStreamSettings() {
  const key = el("quality-select").value || "fhd";
  const preset = QUALITY_PRESETS[key] || QUALITY_PRESETS.fhd;
  return {
    key,
    label: preset.label,
    monitor: Number(el("monitor-select").value || 1),
    fps: Number(el("fps-select").value || 10),
    quality: preset.quality,
    max_width: preset.max_width,
  };
}

function startScreenStream() {
  state.streaming = true;
  const cfg = getStreamSettings();
  sendControl({
    type: "screen_start",
    monitor: cfg.monitor,
    quality: cfg.quality,
    fps: cfg.fps,
    max_width: cfg.max_width,
  });
  const btn = el("stream-toggle-btn");
  btn.className = "btn btn-sm btn-outline-danger";
  btn.replaceChildren();
  const icon = document.createElement("i");
  icon.className = "bi bi-stop-fill me-1";
  icon.setAttribute("aria-hidden", "true");
  btn.append(icon, document.createTextNode("Stop Screen"));
}

function stopScreenStream() {
  state.streaming = false;
  sendControl({ type: "screen_stop" });
  const btn = el("stream-toggle-btn");
  btn.className = "btn btn-sm btn-info";
  btn.replaceChildren();
  const icon = document.createElement("i");
  icon.className = "bi bi-play-fill me-1";
  icon.setAttribute("aria-hidden", "true");
  btn.append(icon, document.createTextNode("Start Screen"));
}

function setupControls() {
  el("stream-toggle-btn").addEventListener("click", () => {
    if (state.streaming) stopScreenStream();
    else startScreenStream();
  });

  function pushStreamConfig() {
    const cfg = getStreamSettings();
    el("fs-quality-btn").textContent = cfg.label;
    if (state.streaming) {
      sendControl({
        type: "screen_config",
        monitor: cfg.monitor,
        quality: cfg.quality,
        fps: cfg.fps,
        max_width: cfg.max_width,
      });
    }
  }

  ["monitor-select", "quality-select", "fps-select"].forEach((id) => {
    el(id).addEventListener("change", pushStreamConfig);
  });

  // Screen zoom, pan, tap, and fullscreen controls
  const screenView = {
    scale: 1,
    panX: 0,
    panY: 0,
    clickButton: "left",
    fullscreen: false,
  };

  const stage = el("screen-stage");
  const img = el("screen-img");
  const card = el("screen-card");
  const normalBar = el("screen-normal-bar");
  const toolsBar = el("screen-tools-bar");
  const fsHud = el("fs-hud");
  const fsDock = el("fs-floating-dock");
  const fsDockBody = el("fs-dock-body");
  const fsDockHandle = el("fs-dock-drag-handle");
  const fsDockCollapse = el("fs-dock-collapse-btn");
  const fsDockResize = el("fs-dock-resize-handle");
  const fsKeysDrawer = el("fs-keys-drawer");
  const fsDragLockBtn = el("fs-drag-lock-btn");
  const speedSlider = el("cursor-speed-slider");
  const speedLabel = el("cursor-speed-label");
  const fsSpeedBtn = el("fs-speed-cycle-btn");
  let manualDragLocked = false;
  let landscapeLocked = true;

  function setCursorSpeed(nextSpeed) {
    const val = Math.max(1, Math.min(5, Number(nextSpeed) || 2.5));
    state.cursorSpeed = val;
    localStorage.setItem("pd_cursor_speed", String(val));
    speedSlider.value = String(val);
    const txt = `${val.toFixed(1)}x`;
    speedLabel.textContent = txt;
    fsSpeedBtn.textContent = txt;
  }

  setCursorSpeed(state.cursorSpeed);
  speedSlider.addEventListener("input", (e) => setCursorSpeed(e.target.value));
  fsSpeedBtn.addEventListener("click", () => {
    const steps = [1.5, 2.5, 3.5, 5.0];
    const next = steps.find((s) => s > state.cursorSpeed + 0.1) ?? steps[0];
    setCursorSpeed(next);
  });

  el("fs-quality-btn").addEventListener("click", () => {
    const order = ["low", "hd", "fhd", "native"];
    const cur = el("quality-select").value || "fhd";
    const next = order[(order.indexOf(cur) + 1) % order.length];
    el("quality-select").value = next;
    pushStreamConfig();
  });

  function moveFloatingDock(left, top) {
    const maxLeft = Math.max(0, window.innerWidth - fsDock.offsetWidth);
    const maxTop = Math.max(0, window.innerHeight - fsDock.offsetHeight);
    fsDock.style.left = `${Math.max(0, Math.min(left, maxLeft))}px`;
    fsDock.style.top = `${Math.max(0, Math.min(top, maxTop))}px`;
    fsDock.style.bottom = "auto";
  }

  function clampFloatingDock() {
    if (fsDock.classList.contains("d-none")) return;
    const rect = fsDock.getBoundingClientRect();
    moveFloatingDock(rect.left, rect.top);
  }

  function setDockSizePreset(size) {
    fsDock.classList.remove("pd-dock-sm", "pd-dock-md", "pd-dock-lg");
    fsDock.style.width = "";
    fsDockBody.style.height = "";
    fsDock.classList.add(`pd-dock-${size}`);
    document.querySelectorAll(".dock-size-btn").forEach((btn) => {
      const active = btn.dataset.size === size;
      btn.classList.toggle("active", active);
      btn.classList.toggle("btn-info", active);
      btn.classList.toggle("btn-outline-secondary", !active);
    });
    clampFloatingDock();
  }

  async function tryOrientationLock(mode) {
    if (window.screen && window.screen.orientation && window.screen.orientation.lock) {
      try {
        await window.screen.orientation.lock(mode);
      } catch (_) {}
    }
  }

  function tryOrientationUnlock() {
    if (window.screen && window.screen.orientation && window.screen.orientation.unlock) {
      try {
        window.screen.orientation.unlock();
      } catch (_) {}
    }
  }

  function syncFullscreenUi(active) {
    screenView.fullscreen = active;
    card.classList.toggle("pd-screen-card-fs", active);
    normalBar.classList.toggle("d-none", active);
    toolsBar.classList.toggle("d-none", active);
    fsHud.classList.toggle("d-none", !active);
    fsHud.classList.toggle("d-flex", active);
    fsDock.classList.toggle("d-none", !active);
    if (!active) {
      fsKeysDrawer.classList.add("d-none");
      if (manualDragLocked) {
        manualDragLocked = false;
        sendControl({ type: "mouse_btn", button: "left", down: false });
        fsDragLockBtn.className = "btn btn-sm btn-outline-secondary pd-dock-btn flex-shrink-0";
        el("fs-touchpad").classList.remove("pd-drag-active");
      }
      tryOrientationUnlock();
    } else {
      window.setTimeout(() => {
        fsDock.style.left = "12px";
        fsDock.style.top = `${Math.max(56, window.innerHeight - fsDock.offsetHeight - 12)}px`;
        fsDock.style.bottom = "auto";
      }, 60);
    }
    setZoom(1);
  }

  async function enterFullscreen() {
    syncFullscreenUi(true);
    if (card.requestFullscreen) {
      try {
        await card.requestFullscreen();
      } catch (_) {}
    }
    if (landscapeLocked) {
      await tryOrientationLock("landscape");
    }
  }

  async function exitFullscreen() {
    if (document.fullscreenElement && document.exitFullscreen) {
      try {
        await document.exitFullscreen();
      } catch (_) {}
    }
    syncFullscreenUi(false);
  }

  document.addEventListener("fullscreenchange", () => {
    if (!document.fullscreenElement && screenView.fullscreen) {
      syncFullscreenUi(false);
    }
    clampFloatingDock();
  });

  window.addEventListener("resize", clampFloatingDock);

  // Draggable handle for fullscreen floating dock
  let dockOffsetX = 0;
  let dockOffsetY = 0;
  fsDockHandle.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    const rect = fsDock.getBoundingClientRect();
    dockOffsetX = event.clientX - rect.left;
    dockOffsetY = event.clientY - rect.top;
    fsDockHandle.setPointerCapture(event.pointerId);
  });

  fsDockHandle.addEventListener("pointermove", (event) => {
    if (!fsDockHandle.hasPointerCapture(event.pointerId)) return;
    fsDockHandle.classList.add("dragging");
    moveFloatingDock(event.clientX - dockOffsetX, event.clientY - dockOffsetY);
  });

  fsDockHandle.addEventListener("lostpointercapture", () => {
    fsDockHandle.classList.remove("dragging");
  });

  fsDockHandle.addEventListener("keydown", (event) => {
    const step = 18;
    const rect = fsDock.getBoundingClientRect();
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      moveFloatingDock(rect.left - step, rect.top);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      moveFloatingDock(rect.left + step, rect.top);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      moveFloatingDock(rect.left, rect.top - step);
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      moveFloatingDock(rect.left, rect.top + step);
    }
  });

  // Corner resize grip for custom touchpad dimensions
  let resizeStartX = 0;
  let resizeStartY = 0;
  let resizeStartW = 0;
  let resizeStartH = 0;
  fsDockResize.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    event.stopPropagation();
    resizeStartX = event.clientX;
    resizeStartY = event.clientY;
    resizeStartW = fsDock.offsetWidth;
    resizeStartH = fsDockBody.offsetHeight;
    fsDockResize.setPointerCapture(event.pointerId);
  });

  fsDockResize.addEventListener("pointermove", (event) => {
    if (!fsDockResize.hasPointerCapture(event.pointerId)) return;
    const nextW = Math.max(280, Math.min(window.innerWidth - 16, resizeStartW + (event.clientX - resizeStartX)));
    const nextH = Math.max(120, Math.min(window.innerHeight - 80, resizeStartH + (event.clientY - resizeStartY)));
    fsDock.classList.remove("pd-dock-sm", "pd-dock-md", "pd-dock-lg");
    document.querySelectorAll(".dock-size-btn").forEach((b) => {
      b.classList.remove("active", "btn-info");
      b.classList.add("btn-outline-secondary");
    });
    fsDock.style.width = `${nextW}px`;
    fsDockBody.style.height = `${nextH}px`;
    clampFloatingDock();
  });

  document.querySelectorAll(".dock-size-btn").forEach((btn) => {
    btn.addEventListener("click", () => setDockSizePreset(btn.dataset.size));
  });

  fsDockCollapse.addEventListener("click", () => {
    const collapsed = fsDockBody.classList.toggle("d-none");
    fsDockCollapse.replaceChildren();
    const icon = document.createElement("i");
    icon.className = collapsed ? "bi bi-chevron-up" : "bi bi-chevron-down";
    icon.setAttribute("aria-hidden", "true");
    fsDockCollapse.appendChild(icon);
    clampFloatingDock();
  });

  el("fs-dock-toggle-btn").addEventListener("click", () => {
    const hidden = fsDock.classList.toggle("d-none");
    el("fs-dock-toggle-btn").className = hidden
      ? "btn btn-sm btn-outline-info pd-hud-btn"
      : "btn btn-sm btn-info pd-hud-btn";
    if (!hidden) clampFloatingDock();
  });

  el("fs-keys-toggle-btn").addEventListener("click", () => {
    const hidden = fsKeysDrawer.classList.toggle("d-none");
    el("fs-keys-toggle-btn").className = hidden
      ? "btn btn-sm btn-outline-info pd-hud-btn"
      : "btn btn-sm btn-info pd-hud-btn";
  });

  el("fs-rotate-btn").addEventListener("click", async () => {
    landscapeLocked = !landscapeLocked;
    await tryOrientationLock(landscapeLocked ? "landscape" : "portrait");
    window.setTimeout(clampFloatingDock, 150);
  });

  fsDragLockBtn.addEventListener("click", () => {
    manualDragLocked = !manualDragLocked;
    sendControl({ type: "mouse_btn", button: "left", down: manualDragLocked });
    fsDragLockBtn.className = manualDragLocked
      ? "btn btn-sm btn-warning pd-dock-btn flex-shrink-0"
      : "btn btn-sm btn-outline-secondary pd-dock-btn flex-shrink-0";
    el("fs-touchpad").classList.toggle("pd-drag-active", manualDragLocked);
  });

  el("zoom-in-btn").addEventListener("click", () => setZoom(screenView.scale + 0.5));
  el("zoom-out-btn").addEventListener("click", () => setZoom(screenView.scale - 0.5));
  el("zoom-reset-btn").addEventListener("click", () => setZoom(1));
  el("fs-zoom-in-btn").addEventListener("click", () => setZoom(screenView.scale + 0.5));
  el("fs-zoom-out-btn").addEventListener("click", () => setZoom(screenView.scale - 0.5));
  el("fs-zoom-reset-btn").addEventListener("click", () => setZoom(1));
  el("tap-mode-btn").addEventListener("click", toggleTapMode);
  el("fs-tap-mode-btn").addEventListener("click", toggleTapMode);
  el("screen-fullscreen-btn").addEventListener("click", () => {
    if (screenView.fullscreen) exitFullscreen();
    else enterFullscreen();
  });
  el("fs-exit-btn").addEventListener("click", exitFullscreen);

  el("fs-left-btn").addEventListener("click", () => sendControl({ type: "mouse_click", button: "left" }));
  el("fs-right-btn").addEventListener("click", () => sendControl({ type: "mouse_click", button: "right" }));
  el("fs-enter-btn").addEventListener("click", () => sendControl({ type: "hotkey", keys: ["ENTER"] }));
  el("fs-type-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const val = el("fs-type-input").value;
    if (val) {
      sendControl({ type: "type_text", text: val });
      el("fs-type-input").value = "";
    }
  });

  function applyScreenTransform() {
    const maxPanX = ((screenView.scale - 1) * stage.clientWidth) / 2;
    const maxPanY = ((screenView.scale - 1) * stage.clientHeight) / 2;
    screenView.panX = Math.max(-maxPanX, Math.min(maxPanX, screenView.panX));
    screenView.panY = Math.max(-maxPanY, Math.min(maxPanY, screenView.panY));
    img.style.transform = `translate(${screenView.panX}px, ${screenView.panY}px) scale(${screenView.scale})`;
    const label = `${screenView.scale.toFixed(1)}x`;
    el("zoom-reset-btn").textContent = label;
    el("fs-zoom-reset-btn").textContent = label;
  }

  function setZoom(nextScale) {
    screenView.scale = Math.max(1, Math.min(4, Math.round(nextScale * 20) / 20));
    if (screenView.scale <= 1.01) {
      screenView.scale = 1;
      screenView.panX = 0;
      screenView.panY = 0;
    }
    applyScreenTransform();
  }

  function toggleTapMode() {
    screenView.clickButton = screenView.clickButton === "left" ? "right" : "left";
    const isRight = screenView.clickButton === "right";
    el("tap-mode-text").textContent = isRight ? "Tap: Right" : "Tap: Left";
    el("tap-mode-btn").className = isRight ? "btn btn-sm btn-warning" : "btn btn-sm btn-outline-secondary";
    el("fs-tap-mode-btn").textContent = isRight ? "R" : "L";
    el("fs-tap-mode-btn").className = isRight
      ? "btn btn-sm btn-warning pd-hud-btn"
      : "btn btn-sm btn-outline-secondary pd-hud-btn";
  }

  function getRenderedImageRect() {
    const rect = img.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    const natW = img.naturalWidth || rect.width;
    const natH = img.naturalHeight || rect.height;
    const boxRatio = rect.width / rect.height;
    const imgRatio = natW / natH;

    let drawW = rect.width;
    let drawH = rect.height;
    let drawLeft = rect.left;
    let drawTop = rect.top;

    if (imgRatio > boxRatio) {
      drawH = rect.width / imgRatio;
      drawTop = rect.top + (rect.height - drawH) / 2;
    } else {
      drawW = rect.height * imgRatio;
      drawLeft = rect.left + (rect.width - drawW) / 2;
    }
    return { left: drawLeft, top: drawTop, width: drawW, height: drawH };
  }

  function clickAtClientPoint(clientX, clientY) {
    const rect = getRenderedImageRect();
    if (!rect || !rect.width || !rect.height) return;
    if (clientX < rect.left || clientX > rect.left + rect.width || clientY < rect.top || clientY > rect.top + rect.height) {
      return;
    }
    const nx = (clientX - rect.left) / rect.width;
    const ny = (clientY - rect.top) / rect.height;
    sendControl({ type: "mouse_abs", nx, ny });
    sendControl({ type: "mouse_click", button: screenView.clickButton });
  }

  // Touch pinch-to-zoom, zoomed pan, and accurate tap
  let sTouchMode = "none";
  let sStartX = 0;
  let sStartY = 0;
  let sLastX = 0;
  let sLastY = 0;
  let sMoved = false;
  let sPinchDist = 0;
  let sPinchScale = 1;
  let sPinchMidX = 0;
  let sPinchMidY = 0;
  let sLastTouchEnd = 0;

  function touchDist(t1, t2) {
    return Math.hypot(t2.clientX - t1.clientX, t2.clientY - t1.clientY);
  }

  stage.addEventListener("touchstart", (e) => {
    if (e.target.closest("#fs-hud, #fs-floating-dock, #fs-keys-drawer")) return;
    e.preventDefault();
    if (e.touches.length === 1) {
      sTouchMode = "one";
      sStartX = e.touches[0].clientX;
      sStartY = e.touches[0].clientY;
      sLastX = sStartX;
      sLastY = sStartY;
      sMoved = false;
    } else if (e.touches.length === 2) {
      sTouchMode = "pinch";
      sMoved = true;
      sPinchDist = Math.max(1, touchDist(e.touches[0], e.touches[1]));
      sPinchScale = screenView.scale;
      sPinchMidX = (e.touches[0].clientX + e.touches[1].clientX) / 2;
      sPinchMidY = (e.touches[0].clientY + e.touches[1].clientY) / 2;
    }
  });

  stage.addEventListener("touchmove", (e) => {
    if (e.target.closest("#fs-hud, #fs-floating-dock, #fs-keys-drawer")) return;
    e.preventDefault();
    if (sTouchMode === "one" && e.touches.length === 1) {
      const cx = e.touches[0].clientX;
      const cy = e.touches[0].clientY;
      if (Math.hypot(cx - sStartX, cy - sStartY) > 8) {
        sMoved = true;
      }
      if (screenView.scale > 1 && sMoved) {
        screenView.panX += cx - sLastX;
        screenView.panY += cy - sLastY;
        applyScreenTransform();
      }
      sLastX = cx;
      sLastY = cy;
    } else if (e.touches.length === 2) {
      sTouchMode = "pinch";
      sMoved = true;
      const dist = touchDist(e.touches[0], e.touches[1]);
      const midX = (e.touches[0].clientX + e.touches[1].clientX) / 2;
      const midY = (e.touches[0].clientY + e.touches[1].clientY) / 2;
      screenView.panX += midX - sPinchMidX;
      screenView.panY += midY - sPinchMidY;
      sPinchMidX = midX;
      sPinchMidY = midY;
      setZoom(sPinchScale * (dist / sPinchDist));
    }
  });

  stage.addEventListener("touchend", (e) => {
    if (e.target.closest("#fs-hud, #fs-floating-dock, #fs-keys-drawer")) return;
    e.preventDefault();
    sLastTouchEnd = Date.now();
    if (sTouchMode === "one" && !sMoved && e.changedTouches.length === 1) {
      clickAtClientPoint(e.changedTouches[0].clientX, e.changedTouches[0].clientY);
    }
    if (e.touches.length === 0) {
      sTouchMode = "none";
    }
  });

  // Mouse support on desktop browsers
  stage.addEventListener("click", (e) => {
    if (e.target.closest("#fs-hud, #fs-floating-dock, #fs-keys-drawer") || Date.now() - sLastTouchEnd < 450) return;
    clickAtClientPoint(e.clientX, e.clientY);
  });

  stage.addEventListener("wheel", (e) => {
    e.preventDefault();
    setZoom(screenView.scale + (e.deltaY < 0 ? 0.25 : -0.25));
  }, { passive: false });

  // Precision laptop-style touchpad gestures:
  // 1-finger move (accelerated), 1-finger tap = click, rapid double-tap = double-click,
  // hold + drag = mouse drag-and-drop, 2-finger swipe = smooth scroll, 2-finger tap = right-click
  function bindTouchpad(pad) {
    let lastX = 0;
    let lastY = 0;
    let remX = 0;
    let remY = 0;
    let moved = false;
    let maxTouches = 0;
    let lastTwoMidY = 0;
    let scrollAccum = 0;
    let holdTimer = null;
    let holdDragging = false;
    let lastTapTs = 0;

    function clearHoldTimer() {
      if (holdTimer) {
        window.clearTimeout(holdTimer);
        holdTimer = null;
      }
    }

    pad.addEventListener("touchstart", (e) => {
      e.preventDefault();
      clearHoldTimer();
      maxTouches = Math.max(maxTouches, e.touches.length);
      if (e.touches.length === 1) {
        lastX = e.touches[0].clientX;
        lastY = e.touches[0].clientY;
        remX = 0;
        remY = 0;
        moved = false;
        holdDragging = false;
        holdTimer = window.setTimeout(() => {
          if (!moved && maxTouches === 1) {
            holdDragging = true;
            sendControl({ type: "mouse_btn", button: "left", down: true });
            pad.classList.add("pd-drag-active");
            if (navigator.vibrate) navigator.vibrate(15);
          }
        }, 320);
      } else if (e.touches.length === 2) {
        lastTwoMidY = (e.touches[0].clientY + e.touches[1].clientY) / 2;
        scrollAccum = 0;
      }
    });

    pad.addEventListener("touchmove", (e) => {
      e.preventDefault();
      if (e.touches.length === 1 && maxTouches === 1) {
        const rawDx = e.touches[0].clientX - lastX;
        const rawDy = e.touches[0].clientY - lastY;
        lastX = e.touches[0].clientX;
        lastY = e.touches[0].clientY;

        const dist = Math.hypot(rawDx, rawDy);
        if (dist > 1.5) {
          moved = true;
          clearHoldTimer();
        }
        const gain = state.cursorSpeed * (1 + Math.min(1.6, dist * 0.06));
        remX += rawDx * gain;
        remY += rawDy * gain;
        const dx = Math.trunc(remX);
        const dy = Math.trunc(remY);
        remX -= dx;
        remY -= dy;
        if (dx !== 0 || dy !== 0) {
          sendControl({ type: "mouse_move", dx, dy });
        }
      } else if (e.touches.length === 2) {
        clearHoldTimer();
        const midY = (e.touches[0].clientY + e.touches[1].clientY) / 2;
        const dy = midY - lastTwoMidY;
        lastTwoMidY = midY;
        if (Math.abs(dy) > 1.5) moved = true;
        scrollAccum += dy;
        if (Math.abs(scrollAccum) >= 18) {
          const steps = Math.trunc(scrollAccum / 18);
          scrollAccum -= steps * 18;
          sendControl({ type: "mouse_scroll", delta: steps });
        }
      }
    });

    pad.addEventListener("touchend", (e) => {
      e.preventDefault();
      clearHoldTimer();
      if (e.touches.length === 0) {
        if (holdDragging) {
          sendControl({ type: "mouse_btn", button: "left", down: false });
          pad.classList.remove("pd-drag-active");
          holdDragging = false;
        } else if (!moved) {
          if (maxTouches >= 2) {
            sendControl({ type: "mouse_click", button: "right" });
          } else {
            const now = Date.now();
            if (now - lastTapTs < 280) {
              sendControl({ type: "mouse_click", button: "left", double: true });
              lastTapTs = 0;
            } else {
              sendControl({ type: "mouse_click", button: "left" });
              lastTapTs = now;
            }
          }
        }
        maxTouches = 0;
      }
    });
  }

  bindTouchpad(el("touchpad-area"));
  bindTouchpad(el("fs-touchpad"));

  el("mouse-left-btn").addEventListener("click", () => sendControl({ type: "mouse_click", button: "left" }));
  el("mouse-dbl-btn").addEventListener("click", () => sendControl({ type: "mouse_click", button: "left", double: true }));
  el("mouse-right-btn").addEventListener("click", () => sendControl({ type: "mouse_click", button: "right" }));
  el("scroll-up-btn").addEventListener("click", () => sendControl({ type: "mouse_scroll", delta: 3 }));
  el("scroll-down-btn").addEventListener("click", () => sendControl({ type: "mouse_scroll", delta: -3 }));

  el("type-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const val = el("type-input").value;
    if (val) {
      sendControl({ type: "type_text", text: val });
      el("type-input").value = "";
    }
  });
  el("enter-key-btn").addEventListener("click", () => sendControl({ type: "hotkey", keys: ["ENTER"] }));
  document.querySelectorAll(".hotkey-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      sendControl({ type: "hotkey", keys: btn.dataset.keys.split(",") });
    });
  });
}

// --- File Manager & Chunked Upload ---
async function loadRoots() {
  try {
    const data = await apiFetch("/api/files/roots");
    state.currentDir = "";
    state.parentDir = null;
    el("files-current-path").textContent = "Drives and Shortcuts";
    const list = el("files-list");
    list.replaceChildren();

    data.roots.forEach((r) => {
      const row = document.createElement("div");
      row.className = "pd-file-row d-flex align-items-center justify-content-between p-2";
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-link text-start text-decoration-none text-light flex-grow-1";
      const icon = document.createElement("i");
      icon.className = r.type === "drive" ? "bi bi-hdd me-2 text-info" : "bi bi-folder me-2 text-warning";
      btn.append(icon, document.createTextNode(r.name));
      btn.addEventListener("click", () => loadDir(r.path));
      row.appendChild(btn);
      list.appendChild(row);
    });
  } catch (err) {
    showAlert(err.message);
  }
}

async function loadDir(path) {
  try {
    const data = await apiFetch(`/api/files/list?path=${encodeURIComponent(path)}`);
    state.currentDir = data.path;
    state.parentDir = data.parent;
    el("files-current-path").textContent = data.path;
    const list = el("files-list");
    list.replaceChildren();

    if (data.entries.length === 0) {
      const empty = document.createElement("div");
      empty.className = "p-3 text-secondary small text-center";
      empty.textContent = "Folder is empty.";
      list.appendChild(empty);
      return;
    }

    data.entries.forEach((entry) => {
      const row = document.createElement("div");
      row.className = "pd-file-row d-flex align-items-center justify-content-between gap-2 p-2";

      const left = document.createElement("button");
      left.type = "button";
      left.className = "btn btn-link text-start text-decoration-none text-light flex-grow-1 text-truncate";
      const icon = document.createElement("i");
      icon.className = entry.is_dir ? "bi bi-folder-fill me-2 text-warning" : "bi bi-file-earmark me-2 text-info";
      left.append(icon, document.createTextNode(entry.name));
      if (entry.is_dir) {
        left.addEventListener("click", () => loadDir(entry.path));
      } else {
        const sizeBadge = document.createElement("span");
        sizeBadge.className = "small text-secondary ms-2";
        sizeBadge.textContent = formatBytes(entry.size);
        left.appendChild(sizeBadge);
      }

      const actions = document.createElement("div");
      actions.className = "d-flex gap-1";

      const dlBtn = document.createElement("a");
      dlBtn.className = "btn btn-sm btn-outline-info";
      dlBtn.href = entry.is_dir
        ? `/api/files/download-zip?path=${encodeURIComponent(entry.path)}`
        : `/api/files/download?path=${encodeURIComponent(entry.path)}`;
      dlBtn.setAttribute("aria-label", `Download ${entry.name}`);
      const dlIcon = document.createElement("i");
      dlIcon.className = "bi bi-download";
      dlBtn.appendChild(dlIcon);

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn btn-sm btn-outline-danger";
      delBtn.setAttribute("aria-label", `Delete ${entry.name}`);
      const delIcon = document.createElement("i");
      delIcon.className = "bi bi-trash";
      delBtn.appendChild(delIcon);
      delBtn.addEventListener("click", async () => {
        if (!window.confirm(`Delete ${entry.name}?`)) return;
        try {
          await apiFetch("/api/files/delete", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ path: entry.path }),
          });
          loadDir(state.currentDir);
        } catch (err) {
          showAlert(err.message);
        }
      });

      actions.append(dlBtn, delBtn);
      row.append(left, actions);
      list.appendChild(row);
    });
  } catch (err) {
    showAlert(err.message);
  }
}

function formatBytes(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let idx = 0;
  let val = bytes;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
}

async function computeSha256(file) {
  if (!window.crypto || !window.crypto.subtle) return null;
  const buf = await file.arrayBuffer();
  const hashBuf = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(hashBuf))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

async function uploadFileChunked(file) {
  if (!state.currentDir) {
    showAlert("Open a destination folder first before uploading.", "warning");
    return;
  }
  const wrap = el("upload-progress-wrap");
  const bar = el("upload-progress-bar");
  const label = el("upload-progress-label");
  wrap.classList.remove("d-none");

  const chunkSize = 1024 * 1024; // 1 MB chunks
  const uploadId = Array.from(crypto.getRandomValues(new Uint8Array(12)))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");

  const totalChunks = Math.max(1, Math.ceil(file.size / chunkSize));
  const sha256 = await computeSha256(file);

  for (let i = 0; i < totalChunks; i += 1) {
    const slice = file.slice(i * chunkSize, (i + 1) * chunkSize);
    const fd = new FormData();
    fd.append("upload_id", uploadId);
    fd.append("chunk_index", String(i));
    fd.append("chunk", slice, file.name);
    await apiFetch("/api/files/upload/chunk", { method: "POST", body: fd });
    const pct = Math.round(((i + 1) / totalChunks) * 100);
    bar.style.width = `${pct}%`;
    label.textContent = `Uploading ${file.name}: ${pct}%`;
  }

  await apiFetch("/api/files/upload/complete", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      upload_id: uploadId,
      dest_dir: state.currentDir,
      filename: file.name,
      expected_sha256: sha256,
    }),
  });
  wrap.classList.add("d-none");
  loadDir(state.currentDir);
}

function setupFiles() {
  el("files-roots-btn").addEventListener("click", loadRoots);
  el("files-up-btn").addEventListener("click", () => {
    if (state.parentDir) loadDir(state.parentDir);
    else loadRoots();
  });
  el("files-refresh-btn").addEventListener("click", () => {
    if (state.currentDir) loadDir(state.currentDir);
    else loadRoots();
  });
  el("files-mkdir-btn").addEventListener("click", async () => {
    if (!state.currentDir) {
      showAlert("Open a folder first.", "warning");
      return;
    }
    const name = window.prompt("New folder name:");
    if (!name) return;
    try {
      await apiFetch("/api/files/mkdir", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ parent_path: state.currentDir, folder_name: name }),
      });
      loadDir(state.currentDir);
    } catch (err) {
      showAlert(err.message);
    }
  });
  el("file-upload-input").addEventListener("change", async (e) => {
    for (const file of e.target.files) {
      try {
        await uploadFileChunked(file);
      } catch (err) {
        showAlert(err.message);
        break;
      }
    }
    e.target.value = "";
  });
}

// --- Terminal ---
function setupTerminal() {
  const out = el("terminal-output");

  el("term-connect-btn").addEventListener("click", () => {
    if (state.termWs && state.termWs.readyState <= 1) return;
    const ws = new WebSocket(wsUrl("/ws/terminal"));
    state.termWs = ws;

    ws.addEventListener("open", () => {
      ws.send(JSON.stringify({ type: "auth", token: state.token }));
    });
    ws.addEventListener("message", (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "output") {
          out.textContent += msg.data;
          out.scrollTop = out.scrollHeight;
        } else if (msg.type === "error") {
          showAlert(msg.detail || "Terminal requires Sudo Mode.", "warning");
        }
      } catch (_) {}
    });
    ws.addEventListener("close", (ev) => {
      if (ev.code === 4403) {
        showAlert("Unlock Sudo Mode in the Security tab before opening Terminal.", "warning");
      }
    });
  });

  el("term-clear-btn").addEventListener("click", () => {
    out.textContent = "";
  });

  el("terminal-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const cmd = el("terminal-input").value;
    if (state.termWs && state.termWs.readyState === WebSocket.OPEN) {
      state.termWs.send(JSON.stringify({ type: "input", data: `${cmd}\r\n` }));
      el("terminal-input").value = "";
    } else {
      showAlert("Connect shell first.", "warning");
    }
  });

  el("term-ctrlc-btn").addEventListener("click", () => {
    if (state.termWs && state.termWs.readyState === WebSocket.OPEN) {
      state.termWs.send(JSON.stringify({ type: "input", data: "\x03" }));
    }
  });
}

// --- System & Security ---
async function loadStats() {
  try {
    const s = await apiFetch("/api/system/stats");
    const grid = el("stats-grid");
    grid.replaceChildren();
    const items = [
      ["CPU", `${s.cpu_percent}% (${s.cpu_cores} cores)`],
      ["RAM", `${s.memory_used_gb} / ${s.memory_total_gb} GB (${s.memory_percent}%)`],
      ["Battery", s.battery ? `${s.battery.percent}% (${s.battery.plugged ? "AC" : "Bat"})` : "Desktop / N/A"],
    ];
    s.disks.forEach((d) => items.push([`Disk ${d.mount}`, `${d.used_gb} / ${d.total_gb} GB (${d.percent}%)`]));

    items.forEach(([title, value]) => {
      const col = document.createElement("div");
      col.className = "col-6";
      const box = document.createElement("div");
      box.className = "p-2 rounded bg-dark border border-secondary-subtle";
      const t = document.createElement("div");
      t.className = "small text-secondary";
      t.textContent = title;
      const v = document.createElement("div");
      v.className = "fw-semibold small pd-mono";
      v.textContent = value;
      box.append(t, v);
      col.appendChild(box);
      grid.appendChild(col);
    });

    if (s.volume && s.volume.level !== null) {
      el("volume-slider").value = s.volume.level;
      el("volume-label").textContent = s.volume.muted ? "Muted" : `${s.volume.level}%`;
    }
  } catch (err) {
    showAlert(err.message);
  }
}

async function loadProcesses() {
  try {
    const data = await apiFetch("/api/system/processes");
    const list = el("processes-list");
    list.replaceChildren();
    data.processes.slice(0, 20).forEach((p) => {
      const row = document.createElement("div");
      row.className = "d-flex align-items-center justify-content-between py-1 border-bottom border-secondary-subtle";
      const info = document.createElement("span");
      info.className = "small pd-mono text-truncate";
      info.textContent = `${p.name} (PID ${p.pid}) - ${p.mem_mb} MB`;

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-sm btn-outline-danger";
      btn.setAttribute("aria-label", `Terminate ${p.name}`);
      const icon = document.createElement("i");
      icon.className = "bi bi-x-lg";
      btn.appendChild(icon);
      btn.addEventListener("click", async () => {
        if (!window.confirm(`Terminate ${p.name} (PID ${p.pid})?`)) return;
        try {
          await apiFetch(`/api/system/processes/${p.pid}/kill`, { method: "POST" });
          loadProcesses();
        } catch (err) {
          showAlert(err.message);
        }
      });
      row.append(info, btn);
      list.appendChild(row);
    });
  } catch (_) {}
}

function setupSystem() {
  el("sys-refresh-btn").addEventListener("click", loadStats);
  el("proc-refresh-btn").addEventListener("click", loadProcesses);

  el("volume-slider").addEventListener("change", async (e) => {
    try {
      const res = await apiFetch("/api/system/volume", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ level: Number(e.target.value) }),
      });
      el("volume-label").textContent = `${res.level}%`;
    } catch (err) {
      showAlert(err.message);
    }
  });

  el("mute-btn").addEventListener("click", async () => {
    try {
      const cur = await apiFetch("/api/system/stats");
      const muted = !(cur.volume && cur.volume.muted);
      const res = await apiFetch("/api/system/volume", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ muted }),
      });
      el("volume-label").textContent = res.muted ? "Muted" : `${res.level}%`;
    } catch (err) {
      showAlert(err.message);
    }
  });

  document.querySelectorAll(".media-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await apiFetch("/api/system/media", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action: btn.dataset.action }),
        });
      } catch (err) {
        showAlert(err.message);
      }
    });
  });

  el("clip-pull-btn").addEventListener("click", async () => {
    try {
      const data = await apiFetch("/api/system/clipboard");
      el("clipboard-text").value = data.text;
    } catch (err) {
      showAlert(err.message);
    }
  });

  el("clip-push-btn").addEventListener("click", async () => {
    try {
      await apiFetch("/api/system/clipboard", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: el("clipboard-text").value }),
      });
      showAlert("Clipboard sent to PC.", "success");
    } catch (err) {
      showAlert(err.message);
    }
  });

  document.querySelectorAll(".power-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const action = btn.dataset.action;
      if (!window.confirm(`Confirm PC power action: ${action}?`)) return;
      try {
        const res = await apiFetch("/api/system/power", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action }),
        });
        showAlert(res.message, "success");
      } catch (err) {
        showAlert(err.message);
      }
    });
  });

  el("launch-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/system/launch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command: el("launch-cmd").value }),
      });
      el("launch-cmd").value = "";
      showAlert("Launch command sent.", "success");
    } catch (err) {
      showAlert(err.message);
    }
  });
}

async function loadSecurityView() {
  try {
    await refreshAuthStatus();
    const devData = await apiFetch("/api/auth/devices");
    const list = el("devices-list");
    list.replaceChildren();
    devData.devices.forEach((d) => {
      const row = document.createElement("div");
      row.className = "d-flex align-items-center justify-content-between p-2 rounded bg-dark border border-secondary-subtle";
      const meta = document.createElement("div");
      meta.className = "small";
      const title = document.createElement("div");
      title.className = "fw-semibold";
      title.textContent = `${d.name}${d.device_id === devData.current_device_id ? " (This Device)" : ""}`;
      const sub = document.createElement("div");
      sub.className = "text-secondary pd-mono";
      sub.textContent = d.revoked ? "REVOKED" : d.device_id;
      meta.append(title, sub);

      row.appendChild(meta);
      if (!d.revoked) {
        const revBtn = document.createElement("button");
        revBtn.type = "button";
        revBtn.className = "btn btn-sm btn-outline-danger";
        revBtn.textContent = "Revoke";
        revBtn.addEventListener("click", async () => {
          try {
            await apiFetch(`/api/auth/devices/${encodeURIComponent(d.device_id)}/revoke`, { method: "POST" });
            loadSecurityView();
          } catch (err) {
            showAlert(err.message);
          }
        });
        row.appendChild(revBtn);
      }
      list.appendChild(row);
    });

    const auditData = await apiFetch("/api/audit");
    const auditBox = el("audit-list");
    auditBox.replaceChildren();
    auditData.events.slice(0, 20).forEach((ev) => {
      const line = document.createElement("div");
      line.className = "border-bottom border-secondary-subtle py-1";
      line.textContent = `[${ev.ts}] ${ev.event} (${ev.device_id.slice(0, 8)})`;
      auditBox.appendChild(line);
    });
  } catch (err) {
    showAlert(err.message);
  }
}

function setupSecurity() {
  el("sec-refresh-btn").addEventListener("click", loadSecurityView);
  el("sudo-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await apiFetch("/api/auth/sudo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ passphrase: el("sudo-passphrase").value }),
      });
      el("sudo-passphrase").value = "";
      showAlert(`Sudo Mode unlocked for ${Math.round(res.ttl_sec / 60)} minutes.`, "success");
      refreshAuthStatus();
    } catch (err) {
      showAlert(err.message);
    }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  setupInstall();
  setupAuth();
  setupNav();
  setupControls();
  setupFiles();
  setupTerminal();
  setupSystem();
  setupSecurity();

  const hashMatch = window.location.hash.match(/pair=(\d{6})/);
  if (hashMatch) {
    el("pair-code").value = hashMatch[1];
    el("tab-pair-btn").click();
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
  }

  if (state.token) {
    enterApp();
  }
});
