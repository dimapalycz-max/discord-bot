/* ═══════════════════════════════
   Bot Dashboard — app.js
   ═══════════════════════════════ */

let countdown = 10;
let countdownInterval;
let startTimeISO = null;
let authState = { oauth_configured: false, user: null, invite_url: '#' };
let serversList = [];
let selectedGuildId = localStorage.getItem('selectedGuildId') || '';

const PERM_LABELS = {
  administrator:        '👑 Администратор',
  manage_guild:         '⚙️ Управление сервером',
  manage_roles:         '🎭 Управление ролями (Автороль)',
  manage_messages:      '🧹 Управление сообщениями (!очистить)',
  send_messages:        '💬 Отправка сообщений',
  view_channel:         '👁️ Просмотр каналов',
  embed_links:          '🔗 Встраивание ссылок (Embed)',
  read_message_history: '📜 Чтение истории сообщений',
  kick_members:         '👢 Выгонять участников',
  ban_members:          '🔨 Банить участников',
};

// ── Auth ─────────────────────────────

async function fetchAuth() {
  try {
    const r = await fetch('/api/auth');
    authState = await r.json();

    const inviteEl = document.getElementById('invite-link');
    if (authState.invite_url) inviteEl.href = authState.invite_url;
    if (authState.redirect_uri) {
      document.getElementById('redirect-uri-code').textContent = authState.redirect_uri;
    }

    const params = new URLSearchParams(window.location.search);
    const authErr = params.get('auth_error');
    if (authErr) {
      const errBox = document.getElementById('login-error');
      errBox.style.display = 'block';
      errBox.textContent = authErr === 'not_configured'
        ? 'OAuth2 не настроен: добавьте DISCORD_CLIENT_SECRET в .env'
        : 'Не удалось войти через Discord. Попробуйте ещё раз.';
    }

    if (!authState.logged_in || !authState.user) {
      document.getElementById('login-gate').style.display = 'flex';
      document.getElementById('app-sidebar').style.display = 'none';
      document.getElementById('app-main').style.display = 'none';
      return false;
    }

    // Авторизован: показываем дашборд
    document.getElementById('login-gate').style.display = 'none';
    document.getElementById('app-sidebar').style.display = 'flex';
    document.getElementById('app-main').style.display = 'block';

    const area = document.getElementById('auth-area');
    const ownerTag = authState.user.is_bot_owner ? ' 👑' : '';
    area.innerHTML = `
      <div class="user-pill">
        <img src="${authState.user.avatar_url}" alt="avatar">
        <span>${escapeHtml(authState.user.username)}${ownerTag}</span>
        <a class="btn-logout" href="/auth/logout" title="Выйти">Выйти</a>
      </div>`;

    // Общие настройки бота может менять только владелец бота
    const botSettingsSec = document.getElementById('bot-settings');
    if (botSettingsSec) {
      botSettingsSec.style.display = authState.user.is_bot_owner ? 'block' : 'none';
    }
    return true;
  } catch (e) {
    console.error('Auth error:', e);
    return false;
  }
}

function handleDiscordLogin() {
  if (!authState.oauth_configured) {
    document.getElementById('oauth-banner').style.display = 'flex';
    showToast('ℹ️ Сначала добавь DISCORD_CLIENT_SECRET в .env', true);
    return;
  }
  window.location.href = '/auth/login';
}

// ── Stats ────────────────────────────

async function fetchStats() {
  try {
    const r = await fetch('/api/stats');
    const d = await r.json();

    const online = d.ready;
    document.getElementById('sv-status').textContent  = online ? 'Онлайн' : 'Офлайн';
    document.getElementById('sv-servers').textContent = d.guild_count ?? '—';
    document.getElementById('sv-ping').textContent    = online ? `${d.latency} мс` : '— мс';

    document.getElementById('status-dot').className   = 'status-dot' + (online ? ' online' : '');
    document.getElementById('status-label').textContent = online ? 'Онлайн' : 'Офлайн';

    if (d.user_name) {
      document.getElementById('sidebar-name').textContent = d.user_name;
      document.title = d.user_name + ' Dashboard';
    }
    if (d.avatar_url) {
      document.getElementById('sidebar-avatar').innerHTML =
        `<img src="${d.avatar_url}" alt="avatar" onerror="this.style.display='none'">`;
    }

    if (d.start_time) startTimeISO = d.start_time;
    if (startTimeISO && online) {
      const sec = Math.floor((Date.now() - new Date(startTimeISO).getTime()) / 1000);
      document.getElementById('sv-uptime').textContent = formatUptime(sec);
    } else {
      document.getElementById('sv-uptime').textContent = '—';
    }

    document.getElementById('update-time').textContent =
      'Обновлено: ' + new Date().toLocaleTimeString('ru');
  } catch {
    document.getElementById('sv-status').textContent = 'Нет связи';
    document.getElementById('status-dot').className  = 'status-dot';
    document.getElementById('status-label').textContent = 'Офлайн';
  }
  resetCountdown();
}

function formatUptime(s) {
  if (s < 60) return s + 'с';
  const m = Math.floor(s / 60), rm = s % 60;
  if (m < 60) return `${m}м ${rm}с`;
  const h = Math.floor(m / 60), rh = m % 60;
  if (h < 24) return `${h}ч ${rh}м`;
  const d = Math.floor(h / 24), rd = h % 24;
  return `${d}д ${rd}ч`;
}

// ── Servers & Permissions & Autorole ──

async function fetchServers() {
  try {
    const r = await fetch('/api/servers');
    const d = await r.json();
    serversList = d.servers || [];

    const select = document.getElementById('server-select');
    const grid = document.getElementById('servers-grid');

    if (serversList.length === 0) {
      select.innerHTML = '<option value="">Нет доступных серверов</option>';
      grid.innerHTML = d.total_bot_guilds === 0
        ? `<div class="empty-card">Бот пока не добавлен ни на один сервер или находится офлайн.</div>`
        : `<div class="empty-card">На ваших серверах этот бот не найден. Нажмите «Добавить бота на сервер» выше.</div>`;
      renderSelectedServer(null);
      return;
    }

    if (!serversList.some(s => s.id === selectedGuildId)) {
      selectedGuildId = serversList[0].id;
      localStorage.setItem('selectedGuildId', selectedGuildId);
    }

    select.innerHTML = serversList
      .map(s => `<option value="${s.id}" ${s.id === selectedGuildId ? 'selected' : ''}>${escapeHtml(s.name)}</option>`)
      .join('');

    grid.innerHTML = serversList.map(s => {
      const icon = s.icon_url
        ? `<img src="${s.icon_url}" alt="">`
        : escapeHtml(s.name.slice(0, 2).toUpperCase());
      const activeCls = s.id === selectedGuildId ? 'selected' : '';
      const roleBadge = s.config?.autorole_enabled ? '🎭 Автороль вкл.' : 'Автороль выкл.';
      return `
        <div class="server-card ${activeCls}" onclick="selectServer('${s.id}')">
          <div class="srv-icon">${icon}</div>
          <div class="srv-meta">
            <div class="srv-name">${escapeHtml(s.name)}</div>
            <div class="srv-sub">👥 ${s.member_count} • ${roleBadge}</div>
          </div>
        </div>`;
    }).join('');

    const current = serversList.find(s => s.id === selectedGuildId) || serversList[0];
    renderSelectedServer(current);
  } catch (e) {
    console.error('Servers error:', e);
  }
}

function selectServer(guildId) {
  selectedGuildId = guildId;
  localStorage.setItem('selectedGuildId', guildId);
  const srv = serversList.find(s => s.id === guildId) || null;
  document.getElementById('server-select').value = guildId;
  document.querySelectorAll('.server-card').forEach((el, idx) => {
    el.classList.toggle('selected', serversList[idx]?.id === guildId);
  });
  renderSelectedServer(srv);
}

function renderSelectedServer(srv) {
  const badgeText = srv ? srv.name : 'не выбран';
  document.getElementById('welcome-srv-badge').textContent  = badgeText;
  document.getElementById('autorole-srv-badge').textContent = badgeText;
  document.getElementById('perm-srv-badge').textContent     = badgeText;

  if (!srv) {
    document.getElementById('perms-list').innerHTML =
      '<div class="empty-text">Выберите сервер (или запустите бота), чтобы увидеть права.</div>';
    document.getElementById('f-autorole-id').innerHTML =
      '<option value="">— Нет доступных серверов —</option>';
    return;
  }

  // Welcome form for server
  const c = srv.config || {};
  const wOn = c.welcome_enabled !== false;
  document.getElementById('f-welcome-on').checked = wOn;
  document.getElementById('f-welcome-msg').value  = c.welcome_message ?? '';
  document.getElementById('welcome-body').style.display = wOn ? 'block' : 'none';
  updateWelcomePreview();

  // Autorole form for server
  const aOn = !!c.autorole_enabled;
  document.getElementById('f-autorole-on').checked = aOn;
  document.getElementById('autorole-body').style.display = aOn ? 'block' : 'none';

  const roleSelect = document.getElementById('f-autorole-id');
  const roles = srv.roles || [];
  let opts = '<option value="">— Выберите роль —</option>';
  roles.forEach(r => {
    const lock = r.assignable ? '' : ' 🔒 (выше роли бота)';
    const sel = r.id === c.autorole_id ? 'selected' : '';
    opts += `<option value="${r.id}" ${sel}>${escapeHtml(r.name)}${lock}</option>`;
  });
  roleSelect.innerHTML = opts;

  const perms = srv.permissions || {};
  const canManageRoles = perms.administrator || perms.manage_roles;
  const warn = document.getElementById('autorole-warning');
  if (!canManageRoles) {
    warn.style.display = 'block';
    warn.textContent = '⚠️ У бота нет права «Управление ролями» (Manage Roles) на этом сервере — автороль не сможет выдаваться.';
  } else {
    warn.style.display = 'none';
  }

  // Permissions list
  const permsHtml = Object.entries(PERM_LABELS).map(([key, label]) => {
    const has = perms.administrator || !!perms[key];
    return `
      <div class="perm-row">
        <span>${label}</span>
        <span class="badge ${has ? 'ok' : 'no'}">${has ? '✅ Есть' : '❌ Нет'}</span>
      </div>`;
  }).join('');
  document.getElementById('perms-list').innerHTML = permsHtml;

  // Feature badges
  const arBadge = document.getElementById('feat-autorole-badge');
  arBadge.textContent = canManageRoles ? 'Доступно' : 'Нет Manage Roles';
  arBadge.className = 'badge ' + (canManageRoles ? 'ok' : 'no');

  const canClear = perms.administrator || perms.manage_messages;
  const clBadge = document.getElementById('feat-clear-badge');
  clBadge.textContent = canClear ? 'Доступно' : 'Нет Manage Messages';
  clBadge.className = 'badge ' + (canClear ? 'ok' : 'no');
}

// ── Global Settings ───────────────────

async function fetchSettings() {
  try {
    const r = await fetch('/api/settings');
    const d = await r.json();
    document.getElementById('f-prefix').value        = d.prefix        ?? '!';
    document.getElementById('f-status').value        = d.status        ?? 'online';
    document.getElementById('f-activity-type').value = d.activity_type ?? 'playing';
    document.getElementById('f-activity-text').value = d.activity_text ?? '';
    updatePrefixPreview();
    updateActivityPreview();
  } catch (e) {
    console.error('Settings error:', e);
  }
}

async function saveSettings() {
  const btn = document.getElementById('save-btn');
  btn.disabled = true;
  btn.textContent = '⏳ Сохранение...';

  const body = {
    prefix:        document.getElementById('f-prefix').value.trim() || '!',
    status:        document.getElementById('f-status').value,
    activity_type: document.getElementById('f-activity-type').value,
    activity_text: document.getElementById('f-activity-text').value.trim(),
  };

  try {
    const r = await fetch('/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const d = await r.json();
    showToast(d.success ? d.message : '❌ ' + d.message, !d.success);
  } catch {
    showToast('❌ Ошибка соединения', true);
  } finally {
    btn.disabled = false;
    btn.textContent = '💾 Сохранить общие настройки';
  }
}

async function restartBot() {
  if (!confirm('Перезапустить бота? Он будет офлайн около 10–30 секунд.')) return;
  const btn = document.getElementById('restart-btn');
  btn.disabled = true;
  try {
    const r = await fetch('/api/restart', {
      method: 'POST',
      headers: { 'X-Requested-With': 'dashboard' },
    });
    const d = await r.json();
    if (!d.success) {
      showToast('❌ ' + d.message, true);
      btn.disabled = false;
      return;
    }
    showToast('🔄 Перезапуск... страница обновится сама');
    // ждём, пока сайт снова ответит, и обновляем страницу
    let tries = 0;
    const timer = setInterval(async () => {
      tries++;
      try {
        const h = await fetch('/health', { cache: 'no-store' });
        if (h.ok && tries > 2) {
          clearInterval(timer);
          location.reload();
        }
      } catch (_) { /* сервер ещё поднимается */ }
      if (tries > 60) {
        clearInterval(timer);
        btn.disabled = false;
        showToast('⚠️ Сайт не ответил, обновите страницу вручную', true);
      }
    }, 2000);
  } catch (e) {
    showToast('❌ Ошибка соединения', true);
    btn.disabled = false;
  }
}

async function saveServerSettings() {
  if (!selectedGuildId) {
    showToast('❌ Сначала выберите сервер', true);
    return;
  }
  const btn = document.getElementById('save-srv-btn');
  btn.disabled = true;
  btn.textContent = '⏳ Сохранение...';

  const body = {
    welcome_enabled:  document.getElementById('f-welcome-on').checked,
    welcome_message:  document.getElementById('f-welcome-msg').value.trim(),
    autorole_enabled: document.getElementById('f-autorole-on').checked,
    autorole_id:      document.getElementById('f-autorole-id').value,
  };

  try {
    const r = await fetch(`/api/servers/${selectedGuildId}/settings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const d = await r.json();
    showToast(d.success ? d.message : '❌ ' + d.message, !d.success);
    if (d.success) fetchServers();
  } catch {
    showToast('❌ Ошибка соединения', true);
  } finally {
    btn.disabled = false;
    btn.textContent = '💾 Сохранить настройки сервера';
  }
}

// ── Previews & Helpers ────────────────

function updatePrefixPreview() {
  const p = document.getElementById('f-prefix').value.trim() || '!';
  document.getElementById('prefix-preview').textContent = p + 'ping';
  document.querySelectorAll('.prefix-cmd').forEach(el => {
    if (el.dataset.cmd) el.textContent = p + el.dataset.cmd;
  });
}

const ACT_LABEL = {
  playing:   '🎮 Играет в',
  watching:  '👁️ Смотрит',
  listening: '🎵 Слушает',
  competing: '🏆 Соревнуется в',
};

function updateActivityPreview() {
  const type = document.getElementById('f-activity-type').value;
  const text = document.getElementById('f-activity-text').value.trim() || '...';
  document.getElementById('act-preview').textContent = `${ACT_LABEL[type] ?? ''} ${text}`;
}

function updateWelcomePreview() {
  const msg = escapeHtml(document.getElementById('f-welcome-msg').value)
    .replace('{user}',   '<b>@Пользователь</b>')
    .replace('{server}', '<b>МойСервер</b>');
  document.getElementById('welcome-preview').innerHTML = msg || '<i>Введите текст...</i>';
}

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function resetCountdown() {
  countdown = 10;
  document.getElementById('countdown').textContent = countdown;
  clearInterval(countdownInterval);
  countdownInterval = setInterval(() => {
    countdown--;
    document.getElementById('countdown').textContent = countdown;
    if (countdown <= 0) refresh();
  }, 1000);
}

function refresh() {
  fetchStats();
  fetchServers();
}

function showToast(msg, isError = false) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.className = 'toast show' + (isError ? ' error' : '');
  setTimeout(() => { t.className = 'toast' + (isError ? ' error' : ''); }, 3500);
}

// ── Listeners ─────────────────────────

document.getElementById('f-prefix').addEventListener('input', updatePrefixPreview);
document.getElementById('f-activity-type').addEventListener('change', updateActivityPreview);
document.getElementById('f-activity-text').addEventListener('input', updateActivityPreview);
document.getElementById('f-welcome-msg').addEventListener('input', updateWelcomePreview);

document.getElementById('f-welcome-on').addEventListener('change', function () {
  document.getElementById('welcome-body').style.display = this.checked ? 'block' : 'none';
});
document.getElementById('f-autorole-on').addEventListener('change', function () {
  document.getElementById('autorole-body').style.display = this.checked ? 'block' : 'none';
});

const sections = document.querySelectorAll('section[id]');
const navLinks = document.querySelectorAll('.nav-item[href^="#"]');
window.addEventListener('scroll', () => {
  let cur = '';
  sections.forEach(s => { if (window.scrollY >= s.offsetTop - 110) cur = s.id; });
  navLinks.forEach(a => a.classList.toggle('active', a.getAttribute('href') === '#' + cur));
}, { passive: true });

// ── Init ──────────────────────────────

(async function init() {
  const ok = await fetchAuth();
  if (ok) {
    fetchStats();
    fetchSettings();
    fetchServers();
  }
})();
