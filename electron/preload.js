// Preload bridge — the only surface the renderer gets (contextIsolation on,
// nodeIntegration off). Exposes window controls + backend connection info.
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('jarvisElectron', {
  isElectron: true,
  getBackendInfo: () => ipcRenderer.invoke('app:get-backend-info'),
  minimize: () => ipcRenderer.send('window:minimize'),
  maximize: () => ipcRenderer.send('window:maximize'),
  close: () => ipcRenderer.send('window:close'),
  setAlwaysOnTop: (v) => ipcRenderer.send('settings:set-always-on-top', !!v),
  setFullscreen: (v) => ipcRenderer.send('settings:set-fullscreen', !!v),
  setAutostart: (v) => ipcRenderer.send('settings:set-autostart', !!v),
  setMinimizeToTray: (v) => ipcRenderer.send('settings:set-minimize-to-tray', !!v),
  setCloseToTray: (v) => ipcRenderer.send('settings:set-close-to-tray', !!v),
  onSystemResumed: (cb) => {
    ipcRenderer.removeAllListeners('jarvis:system-resumed');
    ipcRenderer.on('jarvis:system-resumed', () => cb());
  },
  onBackendRestarting: (cb) => {
    ipcRenderer.removeAllListeners('jarvis:backend-restarting');
    ipcRenderer.on('jarvis:backend-restarting', (_e, info) => cb(info));
  },
  onBackendReady: (cb) => {
    ipcRenderer.removeAllListeners('jarvis:backend-ready');
    ipcRenderer.on('jarvis:backend-ready', () => cb());
  },
  onEmergencyStop: (cb) => {
    ipcRenderer.removeAllListeners('jarvis:emergency-stop');
    ipcRenderer.on('jarvis:emergency-stop', () => cb());
  },
  onPushToTalk: (cb) => {
    ipcRenderer.removeAllListeners('jarvis:push-to-talk');
    ipcRenderer.on('jarvis:push-to-talk', () => cb());
  },
});
