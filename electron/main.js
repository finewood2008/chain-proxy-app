const { app, BrowserWindow, WebContentsView, ipcMain, session } = require('electron');
const http = require('node:http');
const path = require('node:path');

const CLAUDE_URL = 'https://claude.ai/';
const IP_CHECK_URL = 'https://ipinfo.cv/claude-ai-check';
const BLANK_URL = 'about:blank';
// On Linux the browser runs inside a network namespace where the manager is
// bridged on 18531; on macOS there is no namespace so the manager's real TCP
// port 8531 is reachable directly.
const MANAGER_URL =
  process.platform === 'darwin' ? 'http://127.0.0.1:8531/' : 'http://127.0.0.1:18531/';
const PARTITION = 'persist:claude-chain-proxy';
const SHELL_HEIGHT = 88;
const WINDOW_WIDTH = 1320;
const WINDOW_HEIGHT = 900;
const SETTINGS_ONLY = process.argv.includes('--mode=settings');

let mainWindow = null;
const tabs = new Map();
let activeTabId = null;
let nextTabId = 1;
let settingsWindow = null;
let proxySessionReady = null;
let mainWindowReady = null;

const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
} else {
  app.on('second-instance', (_event, commandLine) => {
    if (commandLine.includes('--mode=settings')) launchSettingsWindow();
    else focusMainWindow();
  });
}

app.setName('Centaur-superdoor');
// Keep the browser's Chromium profile (cookies/cache) out of the Python
// backend's data directory on macOS (they would otherwise collide under
// ~/Library/Application Support/Centaur-superdoor).
if (process.platform === 'darwin') {
  app.setPath(
    'userData',
    path.join(app.getPath('appData'), 'Centaur-superdoor', 'browser-profile')
  );
}
app.commandLine.appendSwitch('proxy-server', 'socks5://127.0.0.1:11080');
app.commandLine.appendSwitch('proxy-bypass-list', 'localhost;127.0.0.1;[::1]');
app.commandLine.appendSwitch(
  'host-resolver-rules',
  'MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1, EXCLUDE [::1]'
);
app.commandLine.appendSwitch('disable-quic');
app.commandLine.appendSwitch('force-webrtc-ip-handling-policy', 'disable_non_proxied_udp');

function managerRequest(pathname) {
  return new Promise((resolve, reject) => {
    const request = http.get({
      hostname: '127.0.0.1',
      port: 18531,
      path: pathname,
      timeout: 5000,
      headers: { Host: '127.0.0.1:18531' },
    }, (response) => {
      const chunks = [];
      response.on('data', (chunk) => chunks.push(chunk));
      response.on('end', () => {
        try {
          const payload = JSON.parse(Buffer.concat(chunks).toString('utf8'));
          if (response.statusCode < 200 || response.statusCode >= 300) {
            reject(new Error(payload.error || `HTTP ${response.statusCode}`));
            return;
          }
          resolve(payload);
        } catch (error) {
          reject(error);
        }
      });
    });
    request.on('timeout', () => request.destroy(new Error('status request timed out')));
    request.on('error', reject);
  });
}

function isAllowedNavigation(rawUrl) {
  if (rawUrl === BLANK_URL) return true;
  try {
    const url = new URL(rawUrl);
    return url.protocol === 'https:' || url.href.startsWith(MANAGER_URL);
  } catch (_error) {
    return false;
  }
}

function positionTabView(browserWindow, tab) {
  if (browserWindow.isDestroyed() || tab.view.webContents.isDestroyed()) return;
  const [width, height] = browserWindow.getContentSize();
  tab.view.setBounds({ x: 0, y: SHELL_HEIGHT, width, height: Math.max(0, height - SHELL_HEIGHT) });
}

async function openSettings() {
  if (settingsWindow && !settingsWindow.isDestroyed()) {
    settingsWindow.show();
    settingsWindow.focus();
    return;
  }
  settingsWindow = new BrowserWindow({
    width: 1180,
    height: 820,
    minWidth: 760,
    minHeight: 600,
    title: 'Centaur-superdoor Settings',
    autoHideMenuBar: true,
    backgroundColor: '#f3f5f6',
    webPreferences: {
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: false,
    },
  });
  settingsWindow.on('closed', () => { settingsWindow = null; });
  settingsWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  settingsWindow.webContents.on('will-navigate', (event, url) => {
    if (!url.startsWith(MANAGER_URL)) event.preventDefault();
  });
  await settingsWindow.loadURL(MANAGER_URL);
}

function activeTab() {
  return activeTabId ? tabs.get(activeTabId) : null;
}

function publishTabsState() {
  if (!mainWindow || mainWindow.isDestroyed() || mainWindow.webContents.isDestroyed()) return;
  const active = activeTab();
  mainWindow.webContents.send('tabs-state', {
    activeTabId,
    tabs: Array.from(tabs.values()).map((tab) => ({
      id: tab.id,
      title: tab.title || '新标签页',
      url: tab.url || '',
      loading: Boolean(tab.loading),
    })),
  });
  if (active && !active.view.webContents.isDestroyed()) {
    mainWindow.webContents.send('navigation-state', {
      canGoBack: active.view.webContents.navigationHistory.canGoBack(),
      canGoForward: active.view.webContents.navigationHistory.canGoForward(),
      loading: active.view.webContents.isLoading(),
      url: active.view.webContents.getURL(),
    });
  }
}

function activateTab(tabId) {
  const tab = tabs.get(String(tabId));
  if (!tab || !mainWindow || mainWindow.isDestroyed()) return;
  activeTabId = tab.id;
  for (const item of tabs.values()) {
    item.view.setVisible(item.id === activeTabId);
    positionTabView(mainWindow, item);
  }
  publishTabsState();
}

function configureTabContents(contents) {
  contents.setWindowOpenHandler(({ url }) => {
    if (!isAllowedNavigation(url)) return { action: 'deny' };
    createTab(url, true).catch((error) => console.error('Failed to open new tab:', error));
    return { action: 'deny' };
  });
  contents.on('will-navigate', (event, url) => {
    if (!isAllowedNavigation(url)) event.preventDefault();
  });
}

async function createTab(rawUrl = CLAUDE_URL, activate = true) {
  if (!mainWindow || mainWindow.isDestroyed()) return null;
  const url = isAllowedNavigation(rawUrl) ? rawUrl : BLANK_URL;
  const id = String(nextTabId++);
  const view = new WebContentsView({
    webPreferences: {
      partition: PARTITION,
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: false,
      spellcheck: true,
    },
  });
  const tab = { id, view, title: url === BLANK_URL ? '新标签页' : '加载中...', url, loading: url !== BLANK_URL };
  tabs.set(id, tab);
  mainWindow.contentView.addChildView(view);
  view.setVisible(false);
  configureTabContents(view.webContents);
  const publish = () => {
    if (view.webContents.isDestroyed()) return;
    tab.url = view.webContents.getURL() || tab.url;
    tab.loading = view.webContents.isLoading();
    publishTabsState();
  };
  view.webContents.on('page-title-updated', (_event, title) => {
    tab.title = title || '新标签页';
    publishTabsState();
  });
  ['did-start-loading', 'did-stop-loading', 'did-navigate', 'did-navigate-in-page']
    .forEach((event) => view.webContents.on(event, publish));

  if (activate) activateTab(id);
  publishTabsState();
  if (url === BLANK_URL) {
    publishTabsState();
    return tab;
  }
  try {
    await view.webContents.loadURL(url);
  } catch (error) {
    if (!view.webContents.isDestroyed()) {
      tab.title = '页面加载失败';
      tab.loading = false;
      publishTabsState();
    }
    console.error(`Failed to load tab ${url}:`, error.message);
  }
  return tab;
}

function closeTab(tabId) {
  const id = String(tabId);
  const tab = tabs.get(id);
  if (!tab || !mainWindow || mainWindow.isDestroyed()) return;
  const wasActive = activeTabId === id;
  const tabIds = Array.from(tabs.keys());
  const removedIndex = tabIds.indexOf(id);
  mainWindow.contentView.removeChildView(tab.view);
  if (!tab.view.webContents.isDestroyed()) tab.view.webContents.close();
  tabs.delete(id);
  if (tabs.size === 0) {
    activeTabId = null;
    createTab(BLANK_URL, true).catch((error) => console.error('Failed to restore tab:', error));
    return;
  }
  if (wasActive) {
    const remaining = Array.from(tabs.values());
    const next = remaining[Math.max(0, Math.min(removedIndex - 1, remaining.length - 1))] || remaining[0];
    activateTab(next.id);
  } else {
    publishTabsState();
  }
}

function normalizeNavigationUrl(rawUrl) {
  const value = String(rawUrl || '').trim();
  if (!value) return null;
  const candidate = /^[a-z][a-z\d+.-]*:/i.test(value) ? value : `https://${value}`;
  return isAllowedNavigation(candidate) ? candidate : null;
}

async function createMainWindow() {
  const proxySession = session.fromPartition(PARTITION, { cache: true });
  if (!proxySessionReady) {
    proxySessionReady = proxySession.setProxy({
      mode: 'fixed_servers',
      proxyRules: 'socks5://127.0.0.1:11080',
      proxyBypassRules: 'localhost,127.0.0.1,[::1]',
    });
  }
  await proxySessionReady;

  mainWindow = new BrowserWindow({
    width: WINDOW_WIDTH,
    height: WINDOW_HEIGHT,
    minWidth: 900,
    minHeight: 640,
    title: 'Centaur-superdoor',
    autoHideMenuBar: true,
    backgroundColor: '#f7f7f5',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: false,
    },
  });
  const positionViews = () => {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    for (const tab of tabs.values()) positionTabView(mainWindow, tab);
  };
  mainWindow.on('resize', positionViews);
  mainWindow.on('maximize', positionViews);
  mainWindow.on('unmaximize', positionViews);
  mainWindow.on('closed', () => {
    for (const tab of tabs.values()) {
      if (!tab.view.webContents.isDestroyed()) tab.view.webContents.close();
    }
    tabs.clear();
    activeTabId = null;
    mainWindow = null;
    mainWindowReady = null;
  });

  await mainWindow.loadFile(path.join(__dirname, 'shell.html'));
  await Promise.all([
    createTab(IP_CHECK_URL, false),
    createTab(CLAUDE_URL, true),
  ]);
}

function focusMainWindow() {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.show();
    mainWindow.focus();
    return;
  }
  if (mainWindowReady) {
    mainWindowReady
      .then(() => {
        if (!mainWindow || mainWindow.isDestroyed()) return;
        mainWindow.show();
        mainWindow.focus();
      })
      .catch((error) => console.error('Failed to focus Claude browser:', error));
    return;
  }
  mainWindowReady = createMainWindow();
  mainWindowReady.catch((error) => console.error('Failed to create Claude tab browser:', error));
}

function launchClaudeTab() {
  focusMainWindow();
}

function launchSettingsWindow() {
  openSettings().catch((error) => console.error('Failed to open settings:', error));
}

ipcMain.handle('proxy-status', async () => {
  try {
    const data = await managerRequest('/api/dashboard');
    return {
      ready: Boolean(data.ready),
      profile: data.profile?.name || 'Unknown profile',
      ip: data.expected_exit?.ip || 'Unknown',
      country: data.expected_exit?.country || 'Unknown',
      reason: data.guard?.reason || '',
    };
  } catch (error) {
    return { ready: false, profile: 'Unavailable', ip: 'Blocked', country: '', reason: error.message };
  }
});
ipcMain.on('navigate', (event, action) => {
  if (!mainWindow || event.sender.id !== mainWindow.webContents.id) return;
  const tab = activeTab();
  if (!tab || tab.view.webContents.isDestroyed()) return;
  const claudeView = tab.view;
  const history = claudeView.webContents.navigationHistory;
  if (action === 'back' && history.canGoBack()) history.goBack();
  if (action === 'forward' && history.canGoForward()) history.goForward();
  if (action === 'reload') {
    if (claudeView.webContents.isLoading()) claudeView.webContents.stop();
    else claudeView.webContents.reload();
  }
  if (action === 'home') claudeView.webContents.loadURL(CLAUDE_URL);
});
ipcMain.on('navigate-url', (event, rawUrl) => {
  if (!mainWindow || event.sender.id !== mainWindow.webContents.id) return;
  const url = normalizeNavigationUrl(rawUrl);
  const tab = activeTab();
  if (url && tab && !tab.view.webContents.isDestroyed()) tab.view.webContents.loadURL(url);
});
ipcMain.on('new-tab', (event) => {
  if (mainWindow && event.sender.id === mainWindow.webContents.id) createTab(BLANK_URL, true);
});
ipcMain.on('select-tab', (event, tabId) => {
  if (mainWindow && event.sender.id === mainWindow.webContents.id) activateTab(tabId);
});
ipcMain.on('close-tab', (event, tabId) => {
  if (mainWindow && event.sender.id === mainWindow.webContents.id) closeTab(tabId);
});
ipcMain.on('open-settings', (event) => {
  if (mainWindow && event.sender.id === mainWindow.webContents.id) launchSettingsWindow();
});

if (gotSingleInstanceLock) {
  app.whenReady().then(() => (SETTINGS_ONLY ? launchSettingsWindow() : launchClaudeTab()));
  app.on('activate', () => {
    if (SETTINGS_ONLY && (!settingsWindow || settingsWindow.isDestroyed())) launchSettingsWindow();
    if (!SETTINGS_ONLY && (!mainWindow || mainWindow.isDestroyed())) launchClaudeTab();
  });
  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit();
  });
}
