// J.A.R.V.I.S. v2.0.0 — Electron main process (ClickLytics)
// Spawns the Python backend on a free localhost port with a random token,
// health-checks it, and hands {port, token} to the renderer via preload IPC.
const { app, BrowserWindow, Tray, Menu, ipcMain, globalShortcut, nativeImage, shell } = require('electron');
const { spawn } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const http = require('http');
const net = require('net');
const path = require('path');

const isDev = !app.isPackaged;
let mainWindow = null;
let tray = null;
let backend = null;
let backendInfo = { port: 8765, token: '' };
let quitting = false;
let minimizeToTray = true;

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.focus();
    }
  });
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

async function startBackend() {
  const port = await freePort();
  const token = crypto.randomBytes(24).toString('hex');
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
    });
    backend.on('error', (err) => console.error('[jarvis] failed to spawn backend:', err.message));
  } catch (err) {
    console.error('[jarvis] backend spawn failed:', err.message);
  }
  const ok = await waitForBackend(port, token, 30000);
  console.log(ok
    ? `[jarvis] backend healthy on 127.0.0.1:${port}`
    : '[jarvis] backend did not become healthy within 30s — UI will keep retrying');
  return backendInfo;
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
  // Minimize-to-tray: closing the window hides it; quit via tray menu.
  mainWindow.on('close', (e) => {
    if (!quitting && minimizeToTray) {
      e.preventDefault();
      mainWindow.hide();
    }
  });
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
}

app.whenReady().then(async () => {
  registerIpc();
  await startBackend();
  createWindow();
  createTray();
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
  globalShortcut.unregisterAll();
  stopBackend();
});
app.on('window-all-closed', () => {
  // Tray app: stay alive on Windows/Linux until Quit; macOS convention too.
  if (quitting) app.quit();
});
process.on('exit', stopBackend);
