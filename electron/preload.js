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
  onEmergencyStop: (cb) => {
    ipcRenderer.removeAllListeners('jarvis:emergency-stop');
    ipcRenderer.on('jarvis:emergency-stop', () => cb());
  },
  onPushToTalk: (cb) => {
    ipcRenderer.removeAllListeners('jarvis:push-to-talk');
    ipcRenderer.on('jarvis:push-to-talk', () => cb());
  },
});
