const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('pywebview', {
  api: {
    set_title: (title) => ipcRenderer.invoke('set-title', title),
    confirm_dialog: (title, message) => ipcRenderer.invoke('confirm-dialog', title, message),
    quit_app: () => ipcRenderer.invoke('quit-app'),
    open_external_monitor: (videoPath) => ipcRenderer.invoke('open-external-monitor', videoPath),
    open_gallery_external: (url) => ipcRenderer.invoke('open-gallery-external', url),
    close_gallery_external: () => ipcRenderer.invoke('close-gallery-external'),
    open_scopes_external: () => ipcRenderer.invoke('open-scopes-external'),
    close_scopes_external: () => ipcRenderer.invoke('close-scopes-external'),
    close_live_broadcast_monitor: () => ipcRenderer.invoke('close-live-broadcast-monitor'),
    toggle_live_broadcast_fullscreen: () => ipcRenderer.invoke('toggle-live-broadcast-fullscreen'),
  }
});

contextBridge.exposeInMainWorld('electronAPI', {
  isElectron: true,
  platform: process.platform,
});
