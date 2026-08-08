// 链式代理管理器 - 前端

let servers = [];
let editingIndex = -1;

async function api(url, method = 'GET', body = null) {
    const opts = { method, headers: {} };
    if (body) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    return (await fetch(url, opts)).json();
}

// ─── 加载 ───
async function refresh() {
    await Promise.all([loadServers(), loadStatus(), loadSysProxy()]);
}

async function loadServers() {
    servers = await api('/api/servers');
    renderServerList();
}

async function loadStatus() {
    const s = await api('/api/status');
    const dot = document.getElementById('statusDot');
    const txt = document.getElementById('statusText');
    const detail = document.getElementById('statusDetail');
    const btnStart = document.getElementById('btnStart');
    const btnStop = document.getElementById('btnStop');
    if (s.running) {
        dot.className = 'status-dot on';
        txt.textContent = '运行中';
        detail.textContent = `127.0.0.1:${s.port} → ${s.config ? (s.config.name || s.config.host) : ''}`;
        btnStart.classList.add('hidden');
        btnStop.classList.remove('hidden');
    } else {
        dot.className = 'status-dot off';
        txt.textContent = '未启动';
        detail.textContent = '';
        btnStart.classList.remove('hidden');
        btnStop.classList.add('hidden');
    }
    document.getElementById('exitIp').textContent = ((await api('/api/ip')).ip) || '—';
}

async function loadSysProxy() {
    document.getElementById('sysProxyPort').textContent = (await api('/api/sysproxy')).port;
}

// ─── URL 解析 ───
function parseProxyUrl(url) {
    // socks5h://user:pass@host:port  or  http://user:pass@host:port
    url = url.trim();
    const m = url.match(/^(socks5h?|https?):\/\/(?:([^:@]+):([^@]+)@)?([^:]+):(\d+)/i);
    if (!m) return null;
    const proto = m[1].toLowerCase();
    const type = proto.startsWith('socks') ? 'socks5' : 'http';
    return {
        name: `${type.toUpperCase()} ${m[4]}:${m[5]}`,
        type: type,
        host: m[4],
        port: parseInt(m[5]),
        username: m[2] || '',
        password: m[3] || '',
    };
}

async function addFromUrl() {
    const url = document.getElementById('proxyUrl').value.trim();
    if (!url) return;
    const server = parseProxyUrl(url);
    if (!server) {
        alert('无法解析代理链接\n格式: socks5h://user:pass@host:port');
        return;
    }
    // 检查重复
    const dup = servers.find(s => s.host === server.host && s.port === server.port);
    if (dup) {
        alert(`服务器 ${server.name} 已存在`);
        return;
    }
    servers.push(server);
    await api('/api/save', 'POST', { servers });
    document.getElementById('proxyUrl').value = '';
    await loadServers();
}

// ─── 代理控制 ───
async function startProxy() {
    if (servers.length === 0) { alert('请先添加代理服务器'); return; }
    await api('/api/start', 'POST', { server: servers[0] });
    await refresh();
}
async function stopProxy() {
    await api('/api/stop', 'POST');
    await refresh();
}
async function setSysProxy(port) {
    await api('/api/sysproxy', 'POST', { port });
    await loadSysProxy();
}

// ─── 服务器管理 ───
function renderServerList() {
    const el = document.getElementById('serverList');
    if (servers.length === 0) {
        el.innerHTML = '<div style="color:#666;padding:30px;text-align:center">暂无服务器 — 在上方粘贴代理链接即可添加</div>';
        return;
    }
    el.innerHTML = servers.map((s, i) => `
        <div class="server-item">
            <span class="badge ${s.type === 'socks5' ? 'badge-socks5' : 'badge-http'}">${s.type.toUpperCase()}</span>
            <span class="name">${s.name || s.host}</span>
            <span class="info">${s.host}:${s.port}</span>
            <div class="actions">
                <button class="btn btn-sm btn-primary" onclick="useServer(${i})">使用</button>
                <button class="btn btn-sm" onclick="editServer(${i})">编辑</button>
                <button class="btn btn-sm btn-danger" onclick="deleteServer(${i})">删除</button>
            </div>
        </div>
    `).join('');
}

async function useServer(index) {
    await api('/api/start', 'POST', { server: servers[index] });
    await refresh();
}

function addServer() {
    editingIndex = -1;
    document.getElementById('editorTitle').textContent = '手动添加';
    ['edName','edType','edHost','edPort','edUser','edPass'].forEach(id => document.getElementById(id).value = '');
    document.getElementById('edType').value = 'http';
    document.getElementById('editorCard').classList.remove('hidden');
}

function editServer(index) {
    editingIndex = index;
    const s = servers[index];
    document.getElementById('editorTitle').textContent = '编辑服务器';
    document.getElementById('edName').value = s.name || '';
    document.getElementById('edType').value = s.type || 'http';
    document.getElementById('edHost').value = s.host || '';
    document.getElementById('edPort').value = s.port || '';
    document.getElementById('edUser').value = s.username || '';
    document.getElementById('edPass').value = s.password || '';
    document.getElementById('editorCard').classList.remove('hidden');
}

function closeEditor() {
    document.getElementById('editorCard').classList.add('hidden');
    editingIndex = -1;
}

async function saveServer() {
    const server = {
        name: document.getElementById('edName').value.trim() || document.getElementById('edHost').value.trim(),
        type: document.getElementById('edType').value,
        host: document.getElementById('edHost').value.trim(),
        port: parseInt(document.getElementById('edPort').value) || 0,
        username: document.getElementById('edUser').value.trim(),
        password: document.getElementById('edPass').value.trim(),
    };
    if (!server.host || !server.port) { alert('主机和端口不能为空'); return; }
    if (editingIndex >= 0) servers[editingIndex] = server; else servers.push(server);
    await api('/api/save', 'POST', { servers });
    closeEditor();
    await loadServers();
}

async function deleteServer(index) {
    if (!confirm(`删除「${servers[index].name || servers[index].host}」？`)) return;
    servers.splice(index, 1);
    await api('/api/save', 'POST', { servers });
    await loadServers();
}

// ─── 初始化 ───
refresh();
setInterval(refresh, 10000);
