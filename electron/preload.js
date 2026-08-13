const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('centaurSuperdoor', {
  navigate: (action) => ipcRenderer.send('navigate', action),
  navigateUrl: (url) => ipcRenderer.send('navigate-url', url),
  newTab: () => ipcRenderer.send('new-tab'),
  selectTab: (tabId) => ipcRenderer.send('select-tab', tabId),
  closeTab: (tabId) => ipcRenderer.send('close-tab', tabId),
  openSettings: () => ipcRenderer.send('open-settings'),
  status: () => ipcRenderer.invoke('proxy-status'),
  onNavigation: (callback) => {
    ipcRenderer.on('navigation-state', (_event, state) => callback(state));
  },
  onTabs: (callback) => {
    ipcRenderer.on('tabs-state', (_event, state) => callback(state));
  },
});
