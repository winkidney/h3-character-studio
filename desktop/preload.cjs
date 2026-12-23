const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('studio', Object.freeze({
  call: (method, params = {}) => ipcRenderer.invoke('studio:read', method, params),
  choose: kind => ipcRenderer.invoke('studio:choose', kind),
  reveal: target => ipcRenderer.invoke('studio:reveal', target),
  openOfflineDownloads: () => ipcRenderer.invoke('studio:offline-downloads'),
  openSlassgear: (pathSuffix = '') => ipcRenderer.invoke('studio:open-slassgear', pathSuffix),
  showLicenses: () => ipcRenderer.invoke('studio:licenses'),
  matting: (project, source, label) => ipcRenderer.invoke('studio:matting', {project, source, label}),
  cadence: request => ipcRenderer.invoke('studio:cadence', request),
  commandLine: action => ipcRenderer.invoke('studio:cli', action),
  preferences: change => ipcRenderer.invoke('studio:preferences', change),
  confirmEdits: () => ipcRenderer.invoke('studio:confirm-edits'),
  pendingEdits: draft => ipcRenderer.send('studio:pending-edits', draft),
  invalidRaw: value => ipcRenderer.send('studio:invalid-raw', value),
  onSavedOnClose: callback => {
    const listener = () => callback();
    ipcRenderer.on('studio:saved-on-close', listener);
    return () => ipcRenderer.removeListener('studio:saved-on-close', listener);
  },
  onClosing: callback => {
    const listener = () => callback();
    ipcRenderer.on('studio:closing', listener);
    return () => ipcRenderer.removeListener('studio:closing', listener);
  },
}));
