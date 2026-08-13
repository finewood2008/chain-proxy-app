const api = window.centaurSuperdoor;
const back = document.getElementById('back');
const forward = document.getElementById('forward');
const reload = document.getElementById('reload');
const status = document.getElementById('status');
const statusText = document.getElementById('status-text');
const address = document.getElementById('address');
const tabs = document.getElementById('tabs');

back.addEventListener('click', () => api.navigate('back'));
forward.addEventListener('click', () => api.navigate('forward'));
reload.addEventListener('click', () => api.navigate('reload'));
document.getElementById('home').addEventListener('click', () => api.navigate('home'));
document.getElementById('new-tab').addEventListener('click', api.newTab);
document.getElementById('settings').addEventListener('click', api.openSettings);

address.addEventListener('keydown', (event) => {
  if (event.key !== 'Enter') return;
  api.navigateUrl(address.value);
  address.blur();
});

api.onNavigation((state) => {
  back.disabled = !state.canGoBack;
  forward.disabled = !state.canGoForward;
  reload.textContent = state.loading ? '\u00d7' : '\u21bb';
  reload.title = state.loading ? '停止' : '刷新';
  if (document.activeElement !== address) address.value = state.url || '';
});

api.onTabs((state) => {
  tabs.replaceChildren();
  for (const tab of state.tabs) {
    const button = document.createElement('button');
    button.className = `tab${tab.id === state.activeTabId ? ' active' : ''}`;
    button.type = 'button';
    button.role = 'tab';
    button.ariaSelected = tab.id === state.activeTabId ? 'true' : 'false';
    button.title = tab.url || tab.title;
    button.addEventListener('click', () => api.selectTab(tab.id));

    const title = document.createElement('span');
    title.className = 'tab-title';
    title.textContent = tab.loading ? `${tab.title}...` : tab.title;
    button.appendChild(title);

    const close = document.createElement('span');
    close.className = 'tab-close';
    close.role = 'button';
    close.ariaLabel = `关闭 ${tab.title}`;
    close.textContent = '\u00d7';
    close.addEventListener('click', (event) => {
      event.stopPropagation();
      api.closeTab(tab.id);
    });
    button.appendChild(close);
    tabs.appendChild(button);
  }
  const add = document.createElement('button');
  add.className = 'tab-new';
  add.type = 'button';
  add.title = '新建标签';
  add.ariaLabel = '新建标签';
  add.textContent = '+';
  add.addEventListener('click', api.newTab);
  tabs.appendChild(add);
});

async function refreshStatus() {
  const data = await api.status();
  status.dataset.ready = data.ready ? 'true' : 'false';
  statusText.textContent = data.ready
    ? `${data.profile}  /  ${data.ip}  /  ${data.country}`
    : `Claude 已阻断  /  ${data.reason || '代理不可用'}`;
}

refreshStatus();
setInterval(refreshStatus, 5000);
