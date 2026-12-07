// Bridge for the matting workshop window: the page only gets these two functions (h3studio.matting/1).
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('h3studioHost', Object.freeze({
  send: message => ipcRenderer.send('matting:message', message),
  onMessage: callback => {
    const listener = (_event, message) => callback(message);
    ipcRenderer.on('matting:message', listener);
    return () => ipcRenderer.removeListener('matting:message', listener);
  },
}));
