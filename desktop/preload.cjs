const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('studio', Object.freeze({
  call: (method, params = {}) => ipcRenderer.invoke('studio:read', method, params),
  choose: kind => ipcRenderer.invoke('studio:choose', kind),
}));
