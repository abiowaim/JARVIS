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
  setMiniMode: (v) => ipcRenderer.send('settings:set-mini-mode', !!v),
  setMiniAutoShow: (v) => ipcRenderer.send('settings:set-mini-auto-show', !!v),
  setMiniState: (state, theme) => ipcRenderer.send('mini:set-state', state, theme),
  miniClick: () => ipcRenderer.send('mini:click'),
  miniDoubleClick: () => ipcRenderer.send('mini:double-click'),
  miniContextMenu: () => ipcRenderer.send('mini:context-menu'),
  miniDrag: (dx, dy) => ipcRenderer.send('mini:drag', dx, dy),
  onMiniState: (cb) => {
    ipcRenderer.removeAllListeners('mini:state');
    ipcRenderer.on('mini:state', (_e, state, theme) => cb(state, theme));
  },
  onMiniMuteMic: (cb) => {
    ipcRenderer.removeAllListeners('jarvis:mini-mute-mic');
    ipcRenderer.on('jarvis:mini-mute-mic', () => cb());
  },
  onMiniModeChanged: (cb) => {
    ipcRenderer.removeAllListeners('jarvis:mini-mode-changed');
    ipcRenderer.on('jarvis:mini-mode-changed', (_e, on) => cb(on));
  },
  onPushToTalk: (cb) => {
    ipcRenderer.removeAllListeners('jarvis:push-to-talk');
    ipcRenderer.on('jarvis:push-to-talk', () => cb());
  },
});
