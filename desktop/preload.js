'use strict';
const { contextBridge, ipcRenderer } = require('electron');

if (location.protocol === 'file:') {
  contextBridge.exposeInMainWorld('codastSplash', {
    onState: (show) => { ipcRenderer.on('splash:state', (_event, state) => show(state)); },
    act: (name) => ipcRenderer.send('splash:act', name),
  });
} else {
  // Only tells the page that it runs in the desktop app; it gets no access to the computer.
  contextBridge.exposeInMainWorld('codastDesktop', { version: 1 });
}
