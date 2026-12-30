(() => {
  'use strict';
  const root = document.querySelector('#app');
  const icon = window.skyIcon;
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;'
  } [c]));
  const money = value => 'PKR ' + Number(value || 0).toLocaleString('en-PK', {
    maximumFractionDigits: 0
  });
  const names = {
    dashboard: 'Overview',
    leads: 'Lead directory',
    pipeline: 'Sales pipeline',
    proposals: 'Proposals',
    followups: 'Follow-ups',
    team: 'Team',
    activity: 'Audit log', reports:'Reports', settings:'Settings', imports:'Spreadsheet import', review:'Classification review', messages:'Conversations', assistant:'AI assistant'
  };
  const glyphs = {
    dashboard: 'grid',
    leads: 'users',
    pipeline: 'layers',
    proposals: 'file',
    followups: 'clock',
    team: 'team',
    activity: 'activity', reports:'chart', settings:'settings', imports:'upload', review:'target', messages:'mail', assistant:'bolt'
  };
  const fmtTime = stamp => window.BusinessTime.format(stamp);
  let token, demo = false,
    current = 'dashboard',
    screen = 0,
    noticeItems = [],
    pollTimer;
  const sky = window.Sky = {
    user: null,
    api,
    navigate,
    toast,
    escape,
    money,
    icon,
    dialog
  };
  const brand =
    '<span class="brand"><img src="/static/mark.svg" alt="" width="43" height="43"><span>SkyWave<small>ENERGY</small></span></span>';

  function toast(message) {
    const box = document.querySelector('#feedback');
    box.textContent = message;
    box.classList.add('on');
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => box.classList.remove('on'), 3600);
  }
  async function api(path, options = {}) {
    const headers = new Headers(options.headers || {});
    let body = options.body;
    if (body && !(body instanceof FormData) && typeof body !== 'string') {
      headers.set('Content-Type', 'application/json');
      body = JSON.stringify(body);
    }
    if (token) headers.set('X-CSRF-Token', token);
    const response = await fetch(path, {
      ...options,
      headers,
      body,
      credentials: 'same-origin'
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (response.status === 401 && sky.user && path !== '/api/login') {
        sky.user = null;
        clearInterval(pollTimer);
        showLogin();
      }
      throw Error(data.error || 'Request failed (' + response.status + ').');
    }
    if (data.csrf) token = data.csrf;
    return data;
  }

  function navigate(view, params = {}) {
    const query = new URLSearchParams(params).toString();
    const hash = '#' + view + (query ? '?' + query : '');
    if (location.hash === hash) route();
    else location.hash = hash;
  }

  function dialog(title, html, onMount) {
    document.querySelector('#shell-dialog')?.close();
    const el = document.createElement('dialog');
    el.id = 'shell-dialog';
    el.className = 'dialog';
    el.setAttribute('aria-labelledby', 'dlg-title');
    el.innerHTML = '<div class="dialog-head"><h2 id="dlg-title">' + escape(title) +
      '</h2><button type="button" class="icon-btn" aria-label="Close" data-close>' + icon('close') +
      '</button></div><div class="dialog-content">' + html + '</div>';
    document.body.append(el);
    el.addEventListener('close', () => el.remove(), {
      once: true
    });
    el.addEventListener('click', e => {
      if (e.target === el || e.target.closest('[data-close]')) el.close();
    });
    el.showModal();
    onMount?.(el);
    return el;
  }

  function showLogin() {
    document.querySelectorAll('dialog').forEach(el => el.close());
    root.innerHTML = '<main class="login"><div class="login-wrap">' + brand +
      '<h1>Welcome back</h1><p>Sign in to the SkyWave sales workspace.</p><form id="login"><label>Work email<input name="email" type="email" autocomplete="username" required></label><label>Password<input type="password" name="password" autocomplete="current-password" required></label><div class="form-error" role="alert"></div><button class="btn primary">Sign in</button></form>' +
      (demo ? '<button class="btn demo-btn" id="enter-demo">Open demo workspace</button>' : '') +
      '</div></main>';
    async function enter(path, body) {
      try {
        const session = await api(path, {
          method: 'POST',
          body
        });
        sky.user = session.user;
        sessionStorage.removeItem('sky-signed-out');
        await shell();
      } catch (err) {
        root.querySelector('.form-error').textContent = err.message;
      }
    }
    root.querySelector('form').onsubmit = e => {
      e.preventDefault();
      enter('/api/login', Object.fromEntries(new FormData(e.target)));
    };
    root.querySelector('#enter-demo')?.addEventListener('click', () => enter('/api/demo', {}));
  }
  const navItem = key => '<a class="nav-link" href="#' + key + '" data-nav="' + key + '">' + icon(glyphs[
    key], 19) + '<span>' + names[key] + '</span></a>';

  async function shell() {
    sky.preferences=await api('/api/preferences');
    const u = sky.user,
      initials = u.name.trim().split(/\s+/).slice(0, 2).map(s => s[0]).join('');
    root.innerHTML =
      '<div class="layout"><aside class="sidebar" id="sidebar"><a href="#dashboard" class="brand-link" aria-label="SkyWave overview">' +
      brand + '</a><nav aria-label="Workspace"><div class="nav-label">Workspace</div>' + ['dashboard',
        'leads', 'pipeline', 'imports', 'review', 'proposals', 'followups', 'messages', 'assistant'
      ].map(navItem).join('') + '<div class="nav-label nav-second">Management</div>' + navItem('reports') + navItem('team') + (u
        .role !== 'sales' ? navItem('settings') + navItem('activity') : '') +
      '</nav><div class="side-bottom"><div class="workspace-state"><span class="state-dot"></span>' + (
        demo ? 'Demo workspace' : 'Sales workspace') + '</div><div class="profile"><span class="avatar">' +
      escape(initials) + '</span><div><strong>' + escape(u.name) + '</strong><small>' + ({
        admin: 'Administrator',
        manager: 'Sales manager',
        sales: 'Sales representative'
      } [u.role]) +
      '</small></div><button id="signout" class="icon-btn" aria-label="Sign out" title="Sign out">' + icon(
        'logout', 16) +
      '</button></div></div></aside><button class="scrim" tabindex="-1" aria-label="Close navigation"></button><div class="stage"><header class="topbar"><button class="icon-btn mobile-menu" aria-label="Open navigation" aria-expanded="false">' +
      icon('menu') + '</button><span class="breadcrumbs">' + icon('panel', 17) + '<span>Workspace</span>' +
      icon('chevron', 12) +
      '<strong id="crumb"></strong></span><div class="header-actions"><span class="today">' + icon(
        'calendar', 15) + new Date().toLocaleDateString("en-GB", {
        weekday: "short",
        day: "numeric",
        month: "short",
        year: "numeric"
      }) +
      '</span><span class="header-line"></span><button aria-label="Notifications" title="Notifications" class="icon-btn bell" id="notices">' +
      icon('bell', 20) +
      '<i hidden></i></button></div></header><main id="view" tabindex="-1"></main></div></div>';
    const layout = root.querySelector('.layout'),
      menu = root.querySelector('.mobile-menu');
    const toggle = open => {
      layout.classList.toggle('menu-open', open);
      menu.setAttribute('aria-expanded', String(open));
    };
    menu.onclick = () => toggle(!layout.classList.contains('menu-open'));
    root.querySelector('.scrim').onclick = () => toggle(false);
    root.querySelector('nav').onclick = () => toggle(false);
    root.querySelector('#signout').onclick = async () => {
      try {
        await api('/api/logout', {
          method: 'POST',
          body: {}
        });
        sessionStorage.setItem('sky-signed-out', '1');
        sky.user = null;
        clearInterval(pollTimer);
        showLogin();
      } catch (err) {
        toast(err.message);
      }
    };
    root.querySelector('#notices').onclick = () => notifications().catch(err => toast(err.message));
    route();
    loadNotices().catch(() => {});
    clearInterval(pollTimer);
    pollTimer = setInterval(() => {
      if (document.hidden || !sky.user) return;
      loadNotices().catch(() => {});
      if (current === 'dashboard' && !document.querySelector('dialog[open]') && !document.querySelector(
          '#view :focus')) window.Dashboard.refresh();
    }, 30000);
  }
  async function route() {
    if (!sky.user) return;
    const [key, query = ''] = (location.hash.slice(1) || 'dashboard').split('?');
    current = Object.prototype.hasOwnProperty.call(names, key) ? key : 'dashboard';
    const rev = ++screen,
      view = document.querySelector('#view');
    document.title = names[current] + ' · SkyWave Energy';
    document.querySelector('#crumb').textContent = names[current];
    document.querySelectorAll('[data-nav]').forEach(a => {
      const active = a.dataset.nav === current;
      a.classList.toggle('active', active);
      if (active) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    });
    document.querySelectorAll('dialog[open]').forEach(el => el.close());
    view.replaceChildren();
    window.scrollTo(0, 0);
    try {
      if (current === 'dashboard') return await window.Dashboard.render(view);
      if (['reports','settings','imports','review','messages','assistant'].includes(current)) return await window.Management.render(current,view,Object.fromEntries(new URLSearchParams(query)));
      if (current === 'team') return await team(view, rev);
      if (current === 'activity') return await historyView(view, rev);
      await window.Workflows.render(current, Object.fromEntries(new URLSearchParams(query)));
    } catch (err) {
      if (screen === rev) view.innerHTML = '<div class="error-box">' + escape(err.message) + '</div>';
    }
  }
  async function loadNotices() {
    noticeItems = (await api('/api/notifications')).items;
    const dot = document.querySelector('#notices i');
    if (dot) dot.hidden = !noticeItems.some(n => !n.read_at);
  }
  async function notifications() {
    await loadNotices();
    dialog('Notifications', noticeItems.length ? noticeItems.map(n => '<button class="notice ' + (n
          .read_at ? '' : 'unread') + '" data-notice="' + n.id + '"><span>' + escape(n.title) +
        '</span><strong>' + escape(n.lead_name) + '</strong><p>' + escape(n.body) + '</p><small>' +
        escape(fmtTime(n.created_at)) + '</small></button>').join('') :
      '<p class="muted">You have no notifications.</p>', el => {
        el.onclick = async e => {
          const b = e.target.closest('[data-notice]');
          if (!b) return;
          try {
            const n = noticeItems.find(x => String(x.id) === b.dataset.notice);
            await api('/api/notifications/' + n.id + '/read', {
              method: 'POST',
              body: {}
            });
            el.close();
            await loadNotices();
            navigate('leads', {
              id: n.lead_id,
              tab: 'Conversation'
            });
          } catch (err) {
            toast(err.message);
          }
        };
      });
  }

  function staffEditor(u) {
    const opts = ['sales', 'manager', 'admin'].map(s => '<option ' + (s === u?.role ? 'selected' : '') +
      '>' + s + '</option>').join('');
    dialog(u ? 'Manage ' + u.name : 'Add team member', '<form class="stack-form">' + (u ? '' :
        '<label>Full name<input name="name" required maxlength="100"></label><label>Work email<input name="email" type="email" required></label>'
        ) + '<label>Role<select name="role">' + opts + '</select></label><label>' + (u ?
        'New password (optional)' : 'Password') +
      '<input type="password" name="password" autocomplete="new-password" minlength="12" maxlength="256" ' +
      (u ? '' : 'required') + '></label>' + (u ?
        '<label class="inline-check"><input name="active" type="checkbox" ' + (u.active ? 'checked' :
        '') + '>Active account</label>' : '') +
      '<p class="form-error" role="alert"></p><button class="btn primary">' + (u ? 'Save changes' :
        'Create account') + '</button></form>', el => {
        el.querySelector('form').onsubmit = async e => {
          e.preventDefault();
          const data = Object.fromEntries(new FormData(e.target));
          if (u) {
            data.active = e.target.elements.active.checked;
            if (!data.password) delete data.password;
          }
          try {
            await api('/api/users' + (u ? '/' + u.id : ''), {
              method: u ? 'PATCH' : 'POST',
              body: data
            });
            el.close();
            toast('Team updated');
            route();
          } catch (err) {
            el.querySelector('.form-error').textContent = err.message;
          }
        };
      });
  }
  async function team(view, rev) {
    const [staff, report] = await Promise.all([api('/api/users'), api('/api/dashboard')]);
    if (screen !== rev) return;
    const admin = sky.user.role === 'admin';
    view.innerHTML =
      '<div class="page-head"><div><div class="overline">Management</div><h1>Team</h1></div>' + (admin ?
        '<button class="btn primary" id="add-staff">' + icon('plus') + 'Add member</button>' : '') +
      '</div><section class="card pad"><h2>Sales team performance</h2><div class="table-scroll"><table><thead><tr><th>Team member</th><th>Role</th><th>Leads</th><th>Won</th><th>Open value</th><th>Access</th>' +
      (admin ? '<th></th>' : '') + '</tr></thead><tbody>' + staff.users.map(u => {
        const p = report.team.find(r => r.id === u.id) || {};
        return '<tr><td class="bold">' + escape(u.name) + '</td><td>' + escape(u.role) + '</td><td>' + (
            p.leads || 0) + '</td><td>' + (p.won || 0) + '</td><td>' + money(p.value) + '</td><td>' + (u
            .active ? 'Active' : 'Inactive') + '</td>' + (admin ?
            '<td><button class="text-btn" data-staff="' + u.id + '">Manage</button></td>' : '') +
          '</tr>';
      }).join('') + '</tbody></table></div></section>';
    view.querySelector('#add-staff')?.addEventListener('click', () => staffEditor(null));
    view.querySelectorAll('[data-staff]').forEach(b => b.onclick = () => staffEditor(staff.users.find(u =>
      String(u.id) === b.dataset.staff)));
  }
  async function historyView(view, rev) {
    const first = await api('/api/audit');
    if (screen !== rev) return;
    view.innerHTML =
      '<div class="page-head"><div><div class="overline">Management</div><h1>Audit log</h1></div></div><section class="card pad"><h2>Workspace changes</h2><div class="table-scroll"><table><thead><tr><th>Event</th><th>Details</th><th>Actor</th><th>Time</th></tr></thead><tbody></tbody></table></div><button class="btn more">Load earlier events</button></section>';

    function append(data) {
      view.querySelector('tbody').insertAdjacentHTML('beforeend', data.items.map(a =>
          '<tr><td class="bold">' + escape(a.action) + '</td><td>' + escape(a.detail || '—') +
          '</td><td>' + escape(a.actor) + '</td><td>' + escape(fmtTime(a.created_at)) + '</td></tr>')
        .join(''));
      const more = view.querySelector('.more');
      more.hidden = !data.more;
      more.onclick = async () => {
        more.disabled = true;
        try {
          append(await api('/api/audit?before=' + data.items.at(-1).id));
        } catch (err) {
          toast(err.message);
        } finally {
          more.disabled = false;
        }
      };
    }
    append(first);
  }
  window.addEventListener('hashchange', route);
  async function start() {
    try {
      let s = await api('/api/session');
      demo = s.demo;
      if (!s.user && demo && !sessionStorage.getItem('sky-signed-out')) s = await api('/api/demo', {
        method: 'POST',
        body: {}
      });
      sky.user = s.user;
      if (sky.user) await shell();
      else showLogin();
    } catch (err) {
      root.innerHTML = '<main class="starting">' + escape(err.message) +
        ' <button class="btn" id="retry">Retry</button></main>';
      root.querySelector('#retry').onclick = start;
    }
  }
  start();
})();
