// J.A.R.V.I.S. v2.0.0 — Electron main process (ClickLytics)
// Spawns the Python backend on a free localhost port with a random token,
// health-checks it, and hands {port, token} to the renderer via preload IPC.
const { app, BrowserWindow, Tray, Menu, ipcMain, globalShortcut, nativeImage, shell, powerMonitor, session } = require('electron');
const { spawn } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const http = require('http');
const net = require('net');
const path = require('path');

const isDev = !app.isPackaged;
let mainWindow = null;
let miniWindow = null;
let miniMode = true;
let miniAutoShow = true;
let miniState = 'idle';
let miniTheme = 'jarvis';
let tray = null;
let backend = null;
let backendInfo = { port: 8765, token: '' };
let quitting = false;
let minimizeToTray = true;
let closeToTray = true;
let backendRestarts = 0;
let backendRestartTimer = null;
let backendWatchdog = null;
let backendHealthySince = 0;

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    // Single instance: a second launch just brings JARVIS to front.
    if (!mainWindow) { createWindow(); return; }
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  });
}

// Always-available defaults: NEW installs (no config file yet) start with
// Windows + tray behaviour ON. Existing installs keep explicit choices;
// a missing autostart key in an old config means it was off — respect that.
function readGeneralSettings() {
  const defaults = { autostart: true, minimize_to_tray: true, close_to_tray: true, mini_mode: true, mini_auto_show: true };
  try {
    const cfgPath = path.join(app.getPath('userData'), 'data', 'config.json');
    if (!fs.existsSync(cfgPath)) return defaults;
    const raw = JSON.parse(fs.readFileSync(cfgPath, 'utf-8'));
    const g = (raw && typeof raw.general === 'object' && raw.general) || {};
    return {
      autostart: 'autostart' in g ? !!g.autostart : false,
      minimize_to_tray: 'minimize_to_tray' in g ? !!g.minimize_to_tray : true,
      close_to_tray: 'close_to_tray' in g ? !!g.close_to_tray : true,
      mini_mode: 'mini_mode' in g ? !!g.mini_mode : true,
      mini_auto_show: 'mini_auto_show' in g ? !!g.mini_auto_show : true,
    };
  } catch { return defaults; }
}
function applyGeneralSettings() {
  const g = readGeneralSettings();
  minimizeToTray = g.minimize_to_tray;
  closeToTray = g.close_to_tray;
  miniMode = g.mini_mode;
  miniAutoShow = g.mini_auto_show;
  try { app.setLoginItemSettings({ openAtLogin: g.autostart }); } catch { /* unsupported platform */ }
  return g;
}

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
    srv.on('error', reject);
  });
}

function healthCheck(port, token) {
  return new Promise((resolve) => {
    const req = http.get(
      { host: '127.0.0.1', port, path: '/health', timeout: 1500, headers: { 'X-Jarvis-Token': token } },
      (res) => { res.resume(); resolve(res.statusCode >= 200 && res.statusCode < 300); },
    );
    req.on('error', () => resolve(false));
    req.on('timeout', () => { req.destroy(); resolve(false); });
  });
}

async function waitForBackend(port, token, timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (backend && backend.exitCode !== null) return false; // died early
    if (await healthCheck(port, token)) return true;
    await new Promise((r) => setTimeout(r, 400));
  }
  return false;
}

async function startBackend(reuse = false) {
  // On crash-restart reuse the same port/token so the renderer (which
  // already holds them) reconnects by itself — no UI reload needed.
  const port = reuse && backendInfo.port ? backendInfo.port : await freePort();
  const token = reuse && backendInfo.token ? backendInfo.token : crypto.randomBytes(24).toString('hex');
  backendInfo = { port, token };
  const dataDir = path.join(app.getPath('userData'), 'data');
  fs.mkdirSync(dataDir, { recursive: true });
  const args = ['--port', String(port), '--token', token, '--data-dir', dataDir];

  let cmd; let cmdArgs; let cwd;
  if (app.isPackaged) {
    // PyInstaller onedir output is backend-dist/JARVIS-Backend/JARVIS-Backend.exe,
    // copied by electron-builder to resources/backend/JARVIS-Backend/... .
    // Check the nested path first, then a flat layout as fallback.
    const candidates = [
      path.join(process.resourcesPath, 'backend', 'JARVIS-Backend', 'JARVIS-Backend.exe'),
      path.join(process.resourcesPath, 'backend', 'JARVIS-Backend.exe'),
    ];
    cmd = candidates.find((p) => fs.existsSync(p)) || candidates[0];
    cmdArgs = args;
    cwd = path.dirname(cmd);
  } else {
    cmd = process.env.JARVIS_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
    const backendMain = path.join(__dirname, '..', 'backend', 'main.py');
    cmdArgs = [backendMain, ...args];
    cwd = path.join(__dirname, '..');
    if (!fs.existsSync(backendMain)) {
      console.warn(`[jarvis] backend not found at ${backendMain} — UI will show offline state and retry.`);
    }
  }
  try {
    backend = spawn(cmd, cmdArgs, {
      cwd,
      windowsHide: true, // no console window on Windows
      stdio: ['ignore', 'pipe', 'pipe'],
      env: { ...process.env, JARVIS_PORT: String(port), JARVIS_TOKEN: token, JARVIS_DATA_DIR: dataDir },
    });
    // Persist backend output for diagnostics (never the auth token line).
    let logStream = null;
    try {
      const logDir = path.join(app.getPath('userData'), 'logs');
      fs.mkdirSync(logDir, { recursive: true });
      logStream = fs.createWriteStream(path.join(logDir, 'backend.log'), { flags: 'a' });
      logStream.write(`\n=== backend start ${new Date().toISOString()} cmd=${cmd} port=${port} ===\n`);
    } catch { logStream = null; }
    const writeLog = (d) => {
      const text = String(d).split('\n')
        .filter((line) => !line.includes('JARVIS_TOKEN='))
        .join('\n');
      if (logStream && text.trim()) logStream.write(`${text}\n`);
    };
    backend.stdout.on('data', (d) => { process.stdout.write(`[backend] ${d}`); writeLog(d); });
    backend.stderr.on('data', (d) => { process.stderr.write(`[backend] ${d}`); writeLog(d); });
    backend.on('exit', (code) => {
      console.log(`[jarvis] backend exited (code ${code})`);
      backend = null;
      backendHealthySince = 0;
      if (!quitting) scheduleBackendRestart();
    });
    backend.on('error', (err) => console.error('[jarvis] failed to spawn backend:', err.message));
  } catch (err) {
    console.error('[jarvis] backend spawn failed:', err.message);
  }
  const ok = await waitForBackend(port, token, 30000);
  console.log(ok
    ? `[jarvis] backend healthy on 127.0.0.1:${port}`
    : '[jarvis] backend did not become healthy within 30s — UI will keep retrying');
  if (ok) {
    backendHealthySince = Date.now();
    mainWindow?.webContents.send('jarvis:backend-ready');
  }
  return backendInfo;
}

// Backend crash recovery with backoff: 1s, 2s, 5s, 10s, then 30s cap.
// Counter resets after 2 minutes of healthy running.
function scheduleBackendRestart() {
  if (quitting || backendRestartTimer) return;
  const delays = [1000, 2000, 5000, 10000, 30000];
  const delay = delays[Math.min(backendRestarts, delays.length - 1)];
  backendRestarts += 1;
  console.log(`[jarvis] backend restart #${backendRestarts} in ${delay}ms`);
  mainWindow?.webContents.send('jarvis:backend-restarting', { attempt: backendRestarts, delayMs: delay });
  backendRestartTimer = setTimeout(async () => {
    backendRestartTimer = null;
    if (quitting || backend) return;
    await startBackend(true);
  }, delay);
  backendRestartTimer.unref?.();
}

// Watchdog: if the backend process is alive but stops answering /health
// (hung), restart it. Two consecutive failures (~30s) before acting.
function startBackendWatchdog() {
  if (backendWatchdog) return;
  let failures = 0;
  backendWatchdog = setInterval(async () => {
    if (quitting || !backend) return;
    if (backendHealthySince && Date.now() - backendHealthySince > 120000) backendRestarts = 0;
    const ok = await healthCheck(backendInfo.port, backendInfo.token);
    if (ok) { failures = 0; return; }
    failures += 1;
    if (failures >= 2) {
      failures = 0;
      console.warn('[jarvis] backend unresponsive — restarting');
      stopBackend(); // exit handler schedules the restart
      if (!backend) scheduleBackendRestart();
    }
  }, 15000);
  backendWatchdog.unref?.();
}

function stopBackend() {
  if (!backend) return;
  const child = backend;
  backend = null;
  try {
    if (process.platform === 'win32') {
      // Kill the whole tree; the backend may have spawned helpers.
      spawn('taskkill', ['/pid', String(child.pid), '/T', '/F'], { windowsHide: true });
    } else {
      child.kill('SIGTERM');
      setTimeout(() => { try { child.kill('SIGKILL'); } catch { /* already gone */ } }, 3000).unref();
    }
  } catch { /* already gone */ }
}

function iconPath() {
  const candidates = app.isPackaged
    ? [path.join(process.resourcesPath, 'icons', 'icon.png'), path.join(__dirname, '..', 'resources', 'icons', 'icon.png')]
    : [path.join(__dirname, '..', 'resources', 'icons', 'icon.png')];
  return candidates.find((p) => fs.existsSync(p)) || null;
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1600,
    height: 950,
    minWidth: 1100,
    minHeight: 700,
    frame: false,
    backgroundColor: '#030B16',
    show: false,
    autoHideMenuBar: true,
    icon: iconPath() || undefined,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  mainWindow.once('ready-to-show', () => mainWindow.show());
  // Renderer diagnostics -> userData/logs/renderer.log (blank-screen debugging)
  try {
    const logDir = path.join(app.getPath('userData'), 'logs');
    fs.mkdirSync(logDir, { recursive: true });
    const rlog = fs.createWriteStream(path.join(logDir, 'renderer.log'), { flags: 'a' });
    const stamp = () => new Date().toISOString();
    rlog.write(`\n=== renderer start ${stamp()} ===\n`);
    mainWindow.webContents.on('console-message', (_e, level, message, line, sourceId) => {
      if (level >= 2) rlog.write(`${stamp()} [console:${level}] ${message} (${sourceId}:${line})\n`);
    });
    mainWindow.webContents.on('did-fail-load', (_e, code, desc, url) => {
      rlog.write(`${stamp()} [did-fail-load] ${code} ${desc} ${url}\n`);
    });
    mainWindow.webContents.on('render-process-gone', (_e, details) => {
      rlog.write(`${stamp()} [render-process-gone] ${JSON.stringify(details)}\n`);
    });
    mainWindow.webContents.on('preload-error', (_e, preloadPath, error) => {
      rlog.write(`${stamp()} [preload-error] ${preloadPath}: ${error?.stack || error}\n`);
    });
  } catch { /* logging must never block startup */ }
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });
  // Close-to-tray (default): closing hides to tray, JARVIS keeps
  // listening; real quit is via the tray menu.
  mainWindow.on('close', (e) => {
    if (!quitting && closeToTray) {
      e.preventDefault();
      mainWindow.hide();
    }
  });
  // Mini orb appears when main window goes away (other tab/app in front).
  mainWindow.on('hide', () => { if (miniAutoShow) updateMiniVisibility(); });
  mainWindow.on('minimize', () => { if (miniAutoShow) updateMiniVisibility(); });
  mainWindow.on('closed', () => { mainWindow = null; });

  const devUrl = process.env.JARVIS_DEV_URL;
  if (isDev && devUrl) {
    mainWindow.loadURL(devUrl);
  } else {
    const indexHtml = path.join(__dirname, '..', 'frontend', 'dist', 'index.html');
    if (fs.existsSync(indexHtml)) {
      mainWindow.loadFile(indexHtml);
    } else if (isDev) {
      // No build yet: try the Vite dev server, UI explains if it's down.
      mainWindow.loadURL('http://127.0.0.1:5173');
    } else {
      mainWindow.loadURL('data:text/html,<body style="background:#030B16;color:#E4F7FF;font-family:sans-serif;padding:40px"><h1>J.A.R.V.I.S.</h1><p>Frontend build missing (frontend/dist/index.html). Reinstall JARVIS.</p></body>');
    }
  }
}

// Mini floating orb (v2.1.0): always-on-top 72px logo over other apps.
// Click = open JARVIS, double-click = push-to-talk, right-click = menu,
// drag = move (position remembered). focusable:false so it never steals
// typing focus from the app underneath.
function miniPositionPath() {
  return path.join(app.getPath('userData'), 'mini-position.json');
}
function loadMiniPosition() {
  try {
    const pos = JSON.parse(fs.readFileSync(miniPositionPath(), 'utf-8'));
    if (Number.isFinite(pos.x) && Number.isFinite(pos.y)) return pos;
  } catch { /* first run */ }
  const { screen } = require('electron');
  const area = screen.getPrimaryDisplay().workArea;
  return { x: area.x + area.width - 96, y: area.y + area.height - 120 };
}
function saveMiniPosition() {
  if (!miniWindow) return;
  try {
    const [x, y] = miniWindow.getPosition();
    fs.writeFileSync(miniPositionPath(), JSON.stringify({ x, y }));
  } catch { /* non-fatal */ }
}
function showMainWindow() {
  if (!mainWindow) { createWindow(); return; }
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.focus();
}
function createMiniWindow() {
  if (miniWindow) return miniWindow;
  const pos = loadMiniPosition();
  miniWindow = new BrowserWindow({
    width: 72, height: 72, x: pos.x, y: pos.y,
    frame: false, transparent: true, resizable: false, movable: true,
    alwaysOnTop: true, skipTaskbar: true, focusable: false,
    hasShadow: false, show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true, nodeIntegration: false, sandbox: true,
    },
  });
  miniWindow.setAlwaysOnTop(true, 'screen-saver');
  miniWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  miniWindow.loadFile(path.join(__dirname, 'mini.html'));
  miniWindow.once('ready-to-show', () => {
    if (miniMode) miniWindow.showInactive();
    miniWindow.webContents.send('mini:state', miniState, miniTheme);
  });
  miniWindow.on('moved', saveMiniPosition);
  miniWindow.on('closed', () => { miniWindow = null; });
  return miniWindow;
}
function updateMiniVisibility() {
  if (miniMode) {
    createMiniWindow();
    miniWindow?.showInactive();
  } else {
    miniWindow?.hide();
  }
}

function createTray() {
  const icon = iconPath();
  const image = icon ? nativeImage.createFromPath(icon).resize({ width: 32, height: 32 }) : nativeImage.createEmpty();
  tray = new Tray(image);
  tray.setToolTip('J.A.R.V.I.S. — AI Desktop Assistant');
  const menu = Menu.buildFromTemplate([
    { label: 'Open JARVIS', click: () => { mainWindow?.show(); mainWindow?.focus(); } },
    {
      label: 'Push to talk (Ctrl+Shift+J)',
      click: () => { mainWindow?.show(); mainWindow?.webContents.send('jarvis:push-to-talk'); },
    },
    { type: 'separator' },
    {
      label: 'Always on top',
      type: 'checkbox',
      checked: false,
      click: (item) => mainWindow?.setAlwaysOnTop(item.checked),
    },
    {
      label: 'Start with Windows',
      type: 'checkbox',
      checked: app.getLoginItemSettings().openAtLogin,
      click: (item) => app.setLoginItemSettings({ openAtLogin: item.checked }),
    },
    { type: 'separator' },
    { label: 'Quit JARVIS', click: () => { quitting = true; app.quit(); } },
  ]);
  tray.setContextMenu(menu);
  tray.on('click', () => {
    if (!mainWindow) return;
    if (mainWindow.isVisible()) mainWindow.hide();
    else { mainWindow.show(); mainWindow.focus(); }
  });
}

function registerIpc() {
  ipcMain.handle('app:get-backend-info', () => backendInfo);
  ipcMain.on('window:minimize', () => {
    if (minimizeToTray) mainWindow?.hide();
    else mainWindow?.minimize();
  });
  ipcMain.on('window:maximize', () => {
    if (!mainWindow) return;
    if (mainWindow.isMaximized()) mainWindow.unmaximize();
    else mainWindow.maximize();
  });
  ipcMain.on('window:close', () => mainWindow?.close());
  ipcMain.on('settings:set-always-on-top', (_e, v) => mainWindow?.setAlwaysOnTop(!!v));
  ipcMain.on('settings:set-fullscreen', (_e, v) => mainWindow?.setFullScreen(!!v));
  ipcMain.on('settings:set-autostart', (_e, v) => app.setLoginItemSettings({ openAtLogin: !!v }));
  ipcMain.on('settings:set-minimize-to-tray', (_e, v) => { minimizeToTray = !!v; });
  ipcMain.on('settings:set-close-to-tray', (_e, v) => { closeToTray = !!v; });
  ipcMain.on('settings:set-mini-mode', (_e, v) => { miniMode = !!v; updateMiniVisibility(); });
  ipcMain.on('settings:set-mini-auto-show', (_e, v) => { miniAutoShow = !!v; });
  ipcMain.on('mini:set-state', (_e, state, theme) => {
    miniState = state || 'idle';
    if (theme) miniTheme = theme;
    miniWindow?.webContents.send('mini:state', miniState, miniTheme);
  });
  ipcMain.on('mini:click', () => showMainWindow());
  ipcMain.on('mini:double-click', () => {
    showMainWindow();
    mainWindow?.webContents.send('jarvis:push-to-talk');
  });
  ipcMain.on('mini:drag', (_e, dx, dy) => {
    if (!miniWindow) return;
    const [x, y] = miniWindow.getPosition();
    miniWindow.setPosition(x + Math.round(dx), y + Math.round(dy));
  });
  ipcMain.on('mini:context-menu', () => {
    const menu = Menu.buildFromTemplate([
      { label: 'Open JARVIS', click: () => showMainWindow() },
      { label: 'Push to talk', click: () => {
          showMainWindow();
          mainWindow?.webContents.send('jarvis:push-to-talk');
        } },
      { label: 'Mute mic', click: () =>
          mainWindow?.webContents.send('jarvis:mini-mute-mic') },
      { type: 'separator' },
      { label: 'Hide mini logo', click: () => {
          miniMode = false;
          miniWindow?.hide();
          mainWindow?.webContents.send('jarvis:mini-mode-changed', false);
        } },
      { label: 'Quit JARVIS', click: () => { quitting = true; app.quit(); } },
    ]);
    menu.popup({ window: miniWindow || undefined });
  });
}

app.whenReady().then(async () => {
  registerIpc();
  applyGeneralSettings(); // autostart + tray defaults / saved choices
  // Microphone/camera for our own window only (renderer requests mic only
  // when listening is on / auto-listen is enabled with permission granted
  // in JARVIS settings).
  session.defaultSession.setPermissionRequestHandler((_wc, permission, cb) => {
    cb(permission === 'media' || permission === 'audioCapture' || permission === 'videoCapture');
  });
  await startBackend();
  startBackendWatchdog();
  // Wake from sleep / unlock: backend health check (restart if dead) and
  // tell the renderer to resume wake-word listening.
  const onResume = async () => {
    console.log('[jarvis] system resumed — checking backend + listening');
    if (!backend) scheduleBackendRestart();
    else if (!(await healthCheck(backendInfo.port, backendInfo.token))) {
      stopBackend();
      scheduleBackendRestart();
    }
    mainWindow?.webContents.send('jarvis:system-resumed');
  };
  powerMonitor.on('resume', onResume);
  powerMonitor.on('unlock-screen', onResume);
  createWindow();
  createTray();
  if (miniMode) createMiniWindow();
  const ok = globalShortcut.register('Control+Shift+J', () => {
    if (!mainWindow) return;
    mainWindow.show();
    mainWindow.focus();
    mainWindow.webContents.send('jarvis:push-to-talk');
  });
  if (!ok) console.warn('[jarvis] Ctrl+Shift+J shortcut registration failed (already in use?)');
  // Emergency stop for desktop control / agent tasks. Ctrl+Shift+Esc is
  // Task Manager on Windows and may refuse registration; fall back too.
  const stop = () => mainWindow?.webContents.send('jarvis:emergency-stop');
  const okStop = globalShortcut.register('Control+Shift+Escape', stop);
  const okStop2 = globalShortcut.register('Control+Alt+J', stop);
  if (!okStop && !okStop2) console.warn('[jarvis] emergency-stop shortcut registration failed');
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
    else mainWindow?.show();
  });
});

app.on('before-quit', () => {
  quitting = true;
  if (backendRestartTimer) clearTimeout(backendRestartTimer);
  if (backendWatchdog) clearInterval(backendWatchdog);
  globalShortcut.unregisterAll();
  stopBackend();
});
app.on('window-all-closed', () => {
  // Tray app: stay alive on Windows/Linux until Quit; macOS convention too.
  if (quitting) app.quit();
});
process.on('exit', stopBackend);
