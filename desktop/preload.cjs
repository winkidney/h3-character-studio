const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('studio', Object.freeze({
  call: (method, params = {}) => ipcRenderer.invoke('studio:read', method, params),
  choose: kind => ipcRenderer.invoke('studio:choose', kind),
  preferences: change => ipcRenderer.invoke('studio:preferences', change),
  onClosing: callback => {
    const listener = () => callback();
    ipcRenderer.on('studio:closing', listener);
    return () => ipcRenderer.removeListener('studio:closing', listener);
  },
}));
