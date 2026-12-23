// Bridge for the matting workshop and timing editor windows: the page only gets these two functions.
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('h3studioHost', Object.freeze({
  send: message => ipcRenderer.send('tool:message', message),
  onMessage: callback => {
    const listener = (_event, message) => callback(message);
    ipcRenderer.on('tool:message', listener);
    return () => ipcRenderer.removeListener('tool:message', listener);
  },
}));
