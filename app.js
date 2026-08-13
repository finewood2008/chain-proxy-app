const labels = {
    proxied: '正在走代理',
    protected: '已保护，当前空闲',
    stopped: '未运行',
    unsafe: '隔离异常',
};

let verifying = false;
let profiles = [];
let activeProfileId = null;
let toastTimer = null;

function text(id, value) {
    document.getElementById(id).textContent = value;
}

function formatTime(timestamp) {
    if (!timestamp) return '尚未验证';
    return new Intl.DateTimeFormat('zh-CN', {
        month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
        hour12: false,
    }).format(new Date(timestamp * 1000));
}

function showToast(message, kind = 'ok') {
    const toast = document.getElementById('toast');
    toast.textContent = message;
    toast.dataset.kind = kind;
    toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toast.hidden = true; }, 5000);
}

async function api(path, options = {}) {
    const response = await fetch(path, { cache: 'no-store', ...options });
    let body = {};
    try { body = await response.json(); } catch (_error) { /* Ignore malformed error bodies. */ }
    if (!response.ok) {
        throw new Error(body.error || body.verification?.reason || `HTTP ${response.status}`);
    }
    return body;
}

function renderApp(key, app) {
    const item = document.getElementById(`app-${key}`);
    item.dataset.state = app.state;
    text(`${key}-state`, labels[app.state] || app.state);
    text(`${key}-processes`, app.running ? `${app.processes} 个进程` : '-');
    text(`${key}-namespace`, app.isolated ? '独立' : (app.running ? '异常' : '-'));
    text(`${key}-proxy`, app.proxy_configured && app.bridge_listening ? '127.0.0.1:11080' : '-');
    text(`${key}-connections`, app.running ? String(app.proxy_connections) : '-');
}

function renderDashboard(data) {
    document.body.dataset.ready = data.ready ? 'true' : 'false';
    const guard = data.guard || {};
    const expected = data.expected_exit || {};

    text('overall-title', data.ready ? 'Claude 安全出口正常' : 'Claude 已阻断');
    text('overall-reason', data.ready ? `${data.profile?.name || '当前配置'}：固定住宅出口已验证` : (guard.reason || '安全链路不可用'));
    text('exit-ip', expected.ip || '-');
    text('exit-location', `${expected.country || '-'} / AS${expected.asn || '-'}`);
    text('exit-timezone', expected.timezone || '-');
    text('last-verified', formatTime(guard.last_verified));
    text('active-tunnels', String(guard.active_tunnels || 0));
    text('service-state', data.service.active ? '运行中' : '已停止');
    text('service-boot', data.service.enabled ? '开机启动' : '未启用');
    text('first-hop-state', data.first_hop.ready ? '可用' : '不可用');
    text('first-hop-port', `${data.first_hop.host}:${data.first_hop.port}`);
    Object.entries(data.apps).forEach(([key, app]) => renderApp(key, app));
    text('updated-at', `更新于 ${formatTime(data.generated_at)}`);
}

function selectedProfile() {
    const id = document.getElementById('profile-select').value;
    return profiles.find((profile) => profile.id === id);
}

function updateProfileActions() {
    const selected = selectedProfile();
    document.getElementById('activate-profile').disabled = !selected || selected.id === activeProfileId;
    document.getElementById('edit-profile').disabled = !selected;
}

function renderProfiles(data, preserveSelection = true) {
    const select = document.getElementById('profile-select');
    const previous = preserveSelection ? select.value : null;
    profiles = data.profiles || [];
    activeProfileId = data.active_profile_id;
    select.replaceChildren();
    profiles.forEach((profile) => {
        const option = document.createElement('option');
        option.value = profile.id;
        option.textContent = profile.active ? `${profile.name}  (当前)` : profile.name;
        select.append(option);
    });
    const next = profiles.some((profile) => profile.id === previous) ? previous : activeProfileId;
    if (next) select.value = next;
    const active = profiles.find((profile) => profile.id === activeProfileId);
    text('active-profile-note', active ? `当前：${active.name}` : '尚未配置');
    updateProfileActions();
}

async function refreshDashboard() {
    try {
        renderDashboard(await api('/api/dashboard'));
        document.body.dataset.connection = 'online';
    } catch (error) {
        document.body.dataset.connection = 'offline';
        text('overall-title', 'Centaur-superdoor 无法读取状态');
        text('overall-reason', error.message);
    }
}

async function refreshProfiles(preserveSelection = true) {
    renderProfiles(await api('/api/profiles'), preserveSelection);
}

async function refreshAll() {
    await Promise.all([refreshDashboard(), refreshProfiles()]);
}

async function verify() {
    if (verifying) return;
    verifying = true;
    const button = document.getElementById('verify-button');
    button.disabled = true;
    button.textContent = '验证中';
    try {
        renderDashboard(await api('/api/verify', { method: 'POST' }));
        showToast('固定出口验证通过');
    } catch (error) {
        showToast(`验证失败：${error.message}`, 'error');
        await refreshDashboard();
    } finally {
        button.disabled = false;
        button.textContent = '立即验证';
        verifying = false;
    }
}

function setSecretRequirements(isNew) {
    ['second-host', 'second-port', 'second-username', 'second-password'].forEach((id) => {
        document.getElementById(id).required = isNew;
    });
    document.querySelectorAll('.secret-hint').forEach((hint) => {
        hint.textContent = isNew ? '' : '已安全保存，留空保留原值';
    });
}

function openProfileDialog(profile = null) {
    const dialog = document.getElementById('profile-dialog');
    document.getElementById('profile-form').reset();
    document.getElementById('profile-id').value = profile?.id || '';
    text('dialog-title', profile ? '编辑配置' : '新建配置');
    document.getElementById('delete-profile').hidden = !profile;
    document.getElementById('delete-profile').disabled = profile?.id === activeProfileId;
    setSecretRequirements(!profile);
    if (profile) {
        document.getElementById('profile-name').value = profile.name;
        document.getElementById('first-host').value = profile.first_hop.host;
        document.getElementById('first-port').value = profile.first_hop.port;
        document.getElementById('expected-ip').value = profile.expected_exit.ip;
        document.getElementById('expected-country').value = profile.expected_exit.country;
        document.getElementById('expected-asn').value = profile.expected_exit.asn;
        document.getElementById('expected-timezone').value = profile.expected_exit.timezone;
    } else {
        document.getElementById('first-host').value = '127.0.0.1';
        document.getElementById('first-port').value = '17897';
        document.getElementById('expected-country').value = 'US';
        document.getElementById('expected-timezone').value = 'America/Los_Angeles';
    }
    dialog.showModal();
}

function profilePayload() {
    const value = (id) => document.getElementById(id).value.trim();
    return {
        id: value('profile-id') || undefined,
        name: value('profile-name'),
        first_hop: { host: value('first-host'), port: value('first-port') },
        second_hop: {
            host: value('second-host'), port: value('second-port'),
            username: value('second-username'), password: value('second-password'),
        },
        expected_exit: {
            ip: value('expected-ip'), country: value('expected-country'),
            asn: value('expected-asn'), timezone: value('expected-timezone'),
        },
    };
}

async function saveProfile(event) {
    event.preventDefault();
    const button = document.getElementById('save-profile');
    button.disabled = true;
    button.textContent = '保存中';
    try {
        const result = await api('/api/profiles/save', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(profilePayload()),
        });
        document.getElementById('profile-dialog').close();
        await refreshAll();
        if (result.verification && !result.verification.ready) {
            showToast(`配置已保存，但当前出口未通过验证：${result.verification.reason}`, 'error');
        } else {
            showToast('配置已保存');
        }
    } catch (error) {
        showToast(`保存失败：${error.message}`, 'error');
        await refreshDashboard();
    } finally {
        button.disabled = false;
        button.textContent = '保存配置';
    }
}

async function activateSelected() {
    const profile = selectedProfile();
    if (!profile || profile.id === activeProfileId) return;
    const button = document.getElementById('activate-profile');
    button.disabled = true;
    button.textContent = '切换中';
    try {
        await api('/api/profiles/activate', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ id: profile.id }),
        });
        await refreshAll();
        showToast(`已启用 ${profile.name}，固定出口验证通过`);
    } catch (error) {
        await refreshAll();
        showToast(`配置已切换，但出口未通过验证：${error.message}`, 'error');
    } finally {
        button.textContent = '启用配置';
        updateProfileActions();
    }
}

async function importCurlProfile() {
    const input = document.getElementById('curl-command');
    const button = document.getElementById('import-curl');
    const command = input.value.trim();
    if (!command) {
        showToast('请粘贴住宅 IP 代理 curl 命令', 'error');
        input.focus();
        return;
    }
    button.disabled = true;
    button.textContent = '检测中';
    try {
        const result = await api('/api/profiles/import-curl', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ command, activate: true }),
        });
        input.value = '';
        await refreshAll();
        showToast(`${result.updated ? '已更新' : '已添加'} ${result.profile.name}，Claude 固定出口验证通过`);
    } catch (error) {
        await refreshDashboard();
        showToast(`住宅代理导入失败：${error.message}`, 'error');
    } finally {
        button.disabled = false;
        button.textContent = '检测并启用';
    }
}

async function deleteCurrentProfile() {
    const profile = profiles.find((item) => item.id === document.getElementById('profile-id').value);
    if (!profile || profile.id === activeProfileId) return;
    if (!window.confirm(`删除配置“${profile.name}”？`)) return;
    try {
        await api('/api/profiles/delete', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ id: profile.id }),
        });
        document.getElementById('profile-dialog').close();
        await refreshProfiles(false);
        showToast('配置已删除');
    } catch (error) {
        showToast(`删除失败：${error.message}`, 'error');
    }
}

document.getElementById('verify-button').addEventListener('click', verify);
document.getElementById('import-curl').addEventListener('click', importCurlProfile);
document.getElementById('curl-command').addEventListener('keydown', (event) => {
    if (event.key === 'Enter') importCurlProfile();
});
document.getElementById('profile-select').addEventListener('change', updateProfileActions);
document.getElementById('activate-profile').addEventListener('click', activateSelected);
document.getElementById('new-profile').addEventListener('click', () => openProfileDialog());
document.getElementById('edit-profile').addEventListener('click', () => openProfileDialog(selectedProfile()));
document.getElementById('profile-form').addEventListener('submit', saveProfile);
document.getElementById('delete-profile').addEventListener('click', deleteCurrentProfile);
document.getElementById('close-dialog').addEventListener('click', () => document.getElementById('profile-dialog').close());
document.getElementById('cancel-dialog').addEventListener('click', () => document.getElementById('profile-dialog').close());

refreshAll().catch((error) => showToast(error.message, 'error'));
setInterval(refreshDashboard, 5000);
