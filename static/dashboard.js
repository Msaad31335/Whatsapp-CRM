(() => {
  'use strict';
  const S = () => window.Sky,
    e = v => S().escape(v),
    ico = (n, s = 18) => S().icon(n, s);
  const compact = value => new Intl.NumberFormat('en', {
    notation: 'compact',
    maximumFractionDigits: 1
  }).format(value || 0);
  const number = v => Number(v || 0).toLocaleString();
  const dateLabel = d => new Date(d + 'T12:00:00Z').toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    timeZone: 'UTC'
  });
  const tones = ['#1f7059', '#78ab89', '#ecb955', '#98b6bf'];
  const categoryOrder = ['Industrial', 'Commercial', 'Residential', 'Small business'];
  let host, filters = {},
    period = 'all',
    version = 0,
    reps = [];
  const periods = {
    all: 'All time',
    month: 'This month',
    days: 'Last 30 days',
    quarter: 'Last 90 days',
    custom: 'Custom dates'
  };

  function dateISO(d) {
    return d.toISOString().slice(0, 10);
  }

  function setPeriod(key) {
    delete filters.from;
    delete filters.to;
    period = key;
    if (key === 'all') return;
    const end = new Date(window.BusinessTime.input(new Date()).slice(0,10) + "T00:00:00Z"),
      start = new Date(end);
    if (key === 'month') start.setUTCDate(1);
    else start.setUTCDate(start.getUTCDate() - (key === 'days' ? 29 : 89));
    filters.from = dateISO(start);
    filters.to = dateISO(end);
  }
  const button = (icon, label, attr = '', cls = '') => '<button type="button" class="btn ' + cls + '" ' +
    attr + '>' + ico(icon, 16) + e(label) + '</button>';

  function filterDialog() {
    const field = (label, key, values) => '<label>' + label + '<select name="' + key +
      '"><option value="">All ' + label.toLowerCase() + '</option>' + values.map(v => {
        const [k, t] = Array.isArray(v) ? v : [v, v];
        return '<option value="' + e(k) + '" ' + (String(filters[key]) === String(k) ? 'selected' : '') +
          '>' + e(t) + '</option>';
      }).join('') + '</select></label>';
    const html = '<form class="stack-form"><div class="form-cols">' + field('Categories', 'category',
        categoryOrder) + field('Priorities', 'priority', ['High', 'Medium', 'Low']) + field(
        'Representatives', 'owner_id', reps.map(u => [u.id, u.name])) + field('Stages', 'status', [
        'New Lead', 'Contacted', 'Proposal Sent', 'Follow-up', 'Negotiation', 'Won', 'Lost'
      ]) + '<label>From<input type="date" name="from" value="' + e(filters.from) +
      '"></label><label>Through<input type="date" name="to" value="' + e(filters.to) +
      '"></label></div><p class="form-error" role="alert"></p><div class="form-foot"><button type="button" class="btn" data-reset>Reset filters</button><button class="btn primary">Apply filters</button></div></form>';
    S().dialog('Dashboard filters', html, el => {
      const form = el.querySelector('form');
      const basis = document.createElement('label');
      basis.innerHTML = 'Date basis<select name="basis"><option value="lead">Lead created</option><option value="proposal">Proposal sent</option><option value="closure">Deal closed</option></select>';
      form.querySelector('.form-cols').prepend(basis);
      basis.querySelector('select').value = filters.basis || 'lead';
      el.querySelector('[data-reset]').onclick = () => {
        filters = {};
        period = 'all';
        el.close();
        refresh();
      };
      form.onsubmit = event => {
        event.preventDefault();
        const next = Object.fromEntries([...new FormData(form)].filter(([, v]) => v));
        if (next.from && next.to && next.from > next.to) {
          el.querySelector('.form-error').textContent = 'Choose an end date after the start date.';
          return;
        }
        if (next.from !== filters.from || next.to !== filters.to) period = (next.from || next.to) ?
          'custom' : 'all';
        filters = next;
        el.close();
        refresh();
      };
    });
  }
  const card = (label, value, unit, detail, glyph, tone) => '<article class="metric ' + tone +
    '"><div class="metric-top"><span>' + label + '</span><i>' + ico(glyph, 17) +
    '</i></div><div class="metric-num">' + (unit ? '<small>' + unit + '</small> ' : '') + value +
    '</div><div class="metric-foot">' + detail + '</div></article>';
  const sectionHead = (title, sub, action = '') => '<div class="section-head"><div><h2>' + title + '</h2>' +
    (sub ? '<p>' + sub + '</p>' : '') + '</div>' + action + '</div>';
  const jump = (view, label) => '<button type="button" class="text-btn" data-go="' + view + '">' + label +
    ico('chevron', 13) + '</button>';

  function trendChart(data) {
    const w = 640,
      h = 157,
      left = 31,
      right = 13,
      top = 10,
      bot = 22,
      graphH = h - top - bot,
      graphW = w - left - right;
    const peak = Math.max(...data.map(x => x.count), 3),
      step = Math.ceil(peak / 3),
      max = step * 3;
    const pts = data.map((w, i) => [left + i * graphW / (data.length - 1), top + (1 - w.count / max) *
      graphH
    ]);
    const points = pts.map(p => p.map(n => n.toFixed(2)).join(' '));
    let curve = 'M' + points[0];
    for (let i = 1; i < pts.length; i++) {
      const mid = (pts[i][0] + pts[i - 1][0]) / 2;
      curve += ' C' + mid + ' ' + pts[i - 1][1] + ', ' + mid + ' ' + pts[i][1] + ', ' + points[i];
    }
    const grid = Array.from({
      length: 4
    }, (_, i) => {
      const y = top + i * graphH / 3;
      return '<path d="M' + left + ' ' + y + 'H' + (w - right) +
        '" stroke="#e2e9e5" stroke-dasharray="3 5"/><text x="2" y="' + (y + 4) + '">' + (max - step *
        i) + '</text>';
    }).join('');
    const days = pts.map(([x, y], i) => '<circle cx="' + x + '" cy="' + y +
      '" r="4" fill="#fff" stroke="#2f8167" stroke-width="2"><title>Week of ' + dateLabel(data[i].date) +
      ': ' + data[i].count + ' leads</title></circle><text x="' + x + '" y="' + (h - 1) +
      '" text-anchor="' + (i === 0 ? 'start' : i === pts.length - 1 ? 'end' : 'middle') + '">' +
      dateLabel(data[i].date) + '</text>').join('');
    return '<svg class="trend-chart" role="img" aria-label="' + e('Weekly lead intake: ' + data.map(t =>
        dateLabel(t.date) + ', ' + t.count + ' leads').join('; ')) + '" viewBox="0 0 ' + w + ' ' + h +
      '"><defs><linearGradient id="trend-fill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#5eac88" stop-opacity=".32"/><stop offset="1" stop-color="#5eac88" stop-opacity=".025"/></linearGradient></defs>' +
      grid + '<path d="' + curve + ' L' + pts.at(-1)[0] + ' ' + (h - bot) + ' L' + left + ' ' + (h - bot) +
      'Z" fill="url(#trend-fill)"/><path d="' + curve +
      '" fill="none" stroke="#348165" stroke-width="3" stroke-linecap="round"/>' + days + '</svg>';
  }

  function mix(data, total) {
    let cumulative = 0;
    const arcs = categoryOrder.map((c, i) => {
      const start = cumulative;
      cumulative += (data[c] || 0) / Math.max(1, total) * 100;
      return tones[i] + ' ' + start + '% ' + cumulative + '%';
    });
    const legend = categoryOrder.map((c, i) => '<button class="mix-item" data-category="' + e(c) +
      '" title="Filter ' + e(c) + ' leads"><i style="background:' + tones[i] + '"></i><span>' + e(c) +
      '</span><strong>' + number(data[c]) + '</strong><small>' + Math.round((data[c] || 0) * 100 / Math
        .max(1, total)) + '%</small></button>').join('');
    return '<div class="mix-body"><div class="donut" style="background:' + (total ? 'conic-gradient(' + arcs
        .join(',') + ')' : '#e7ece9') + '"><div><strong>' + number(total) +
      '</strong><small>total leads</small></div></div><div class="mix-legend">' + legend + '</div></div>';
  }

  function ranked(rows) {
    if (!rows.length) return '<div class="empty">No open leads match these filters.</div>';
    return '<div class="table-scroll"><table class="ranking"><thead><tr><th>Lead / company</th><th>Priority</th><th>Est. value</th><th>Score</th></tr></thead><tbody>' +
      rows.map((r, i) => '<tr><td><button class="lead-link" data-lead="' + r.id +
        '"><span class="mini-avatar tone-' + (i % 4) + '">' + e((r.company || r.name).split(/\s+/).slice(0,
          2).map(k => k[0]).join('').toUpperCase()) + '</span><span><strong>' + e(r.company || r.name) +
        '</strong><small>' + e(r.company ? r.name : r.category) +
        '</small></span></button></td><td><span class="pill ' + e(r.priority.toLowerCase()) + '">' + e(r
          .priority) + '</span></td><td class="value" title="' + e(S().money(r.estimated_value)) +
        '">PKR ' + compact(r.estimated_value) + '</td><td><strong>' + r.score +
        '</strong><span class="dim"> /100</span></td></tr>').join('') + '</tbody></table></div>';
  }

  function agenda(rows) {
    return rows.length ? '<div class="agenda">' + rows.map(r => {
      const d = new Date(r.due_at);
      return '<button class="agenda-row" data-lead="' + r.lead_id +
        '" data-tab="Follow-ups"><span class="date-tile"><small>' + d.toLocaleString('en', {
          month:'short',timeZone:window.BusinessTime.zone()
        }) + '</small><strong>' + d.toLocaleString('en',{day:'numeric',timeZone:window.BusinessTime.zone()}) + '</strong></span><span><strong>' + e(r.company || r
          .name) + '</strong><small>' + (r.proposal_id ? 'Proposal check-in' : 'Customer follow-up') +
        ' · ' + d.toLocaleTimeString([], {
          hour: '2-digit',
          minute:'2-digit',timeZone:window.BusinessTime.zone()
        }) + '</small></span>' + ico('chevron', 14) + '</button>';
    }).join('') + '</div>' : '<div class="empty">No follow-ups are scheduled for this cohort.</div>';
  }

  function activity(data) {
    return data.recent.length ? data.recent.map(a => '<button class="event-row" data-lead="' + a.lead_id +
        '"><i>' + ico('activity', 15) + '</i><span><strong>' + e(a.name) + '</strong><small>' + e(a
        .detail) + '</small></span><time>' + dateLabel(a.created_at.slice(0, 10)) + '</time></button>')
      .join('') : '<div class="empty">No customer activity yet.</div>';
  }

  function paint(data) {
    const d = data.summary;
    const selectedFilters = Object.keys(filters).filter(k => !['from', 'to'].includes(k)).length;
    const periodSelect = '<label class="period">' + ico('calendar', 16) +
      '<select aria-label="Reporting period" data-period>' + Object.entries(periods).filter(([k]) => k !==
        'custom' || period === 'custom').map(([k, v]) => '<option value="' + k + '" ' + (period === k ?
        'selected' : '') + '>' + v + '</option>').join('') + '</select>' + ico('down', 13) + '</label>';
    const trendTotal = data.trend.reduce((n, x) => n + x.count, 0),
      open = d.total - d.won - d.lost;
    const sectionLink = jump('leads', 'View leads');
    const funnel = ['New Lead', 'Contacted', 'Proposal Sent', 'Follow-up', 'Negotiation', 'Won', 'Lost']
      .map(stage => [stage, data.stages[stage]]).map(([stage, n]) => '<div class="stage-row"><span>' + e(
          stage) + '</span><div><i style="width:' + n * 100 / Math.max(1, ...Object.values(data.stages)) +
        '%"></i></div><strong>' + n + '</strong></div>').join('');
    const facts = [
      ['Total project value', S().money(d.total_value)],
      ['Proposals sent', d.proposals],
      ['Awaiting a response', d.awaiting],
      ['Confirmed won value', S().money(d.confirmed_value)], ['Upcoming follow-ups', d.upcoming], ['Overdue follow-ups', d.overdue], ['Average response time',d.avg_response_hours==null?'—':Number(d.avg_response_hours).toFixed(1)+' hours'],
      ['Completed follow-ups', d.completed],
      ['Failed follow-ups', d.failed],
      ['Won deals', d.won], ['Lost deals',d.lost]
    ];
    const aging = ['0–7 days', '8–30 days', '31+ days'].map(k => '<div class="detail-line" data-age-band><span>' + k +
      '</span><strong>' + number(data.age[k]) + '</strong></div>').join('');
    const team = data.team.map(t => '<div class="detail-line" data-owner="' + Number(t.id) + '"><span>' + e(t.name) + '</span><strong>' +
      number(t.leads) + ' leads · ' + number(t.won) + ' won</strong></div>').join('');
    host.innerHTML =
      '<div class="page-head"><div class="title-line"><h1>Sales overview</h1><span class="live"><i></i>Auto-refresh</span></div><div class="actions">' +
      button('upload', 'Import leads', 'data-import') + button('plus', 'New lead', 'data-new', 'primary') +
      '</div></div><div class="dash-toolbar"><h2>Performance snapshot</h2><div class="actions">' +
      periodSelect + button('filter', 'Filters' + (selectedFilters ? ' (' + selectedFilters + ')' : ''),
        'data-filter') + '</div></div>' +
      '<div class="metrics">' + card('Open pipeline value', compact(d.pipeline_value), 'PKR', number(open) +
        ' open opportunities', 'wallet', 'featured') + card('Total leads', number(d.total), '', number(data
          .categories.Industrial + data.categories.Commercial) + ' commercial &amp; industrial', 'users',
        'sage') + card('High-priority leads', number(d.high), '', Math.round(d.high * 100 / Math.max(d
        .total, 1)) + '% of all leads', 'bolt', 'sand') + card('Conversion rate', number(d.conversion) +
        '<em>%</em>', '', number(d.won) + ' won of ' + number(d.total) + ' leads', 'target', 'blue') +
      '</div>' +
      '<div class="panel-grid"><section class="card chart-card">' + sectionHead('Lead intake',
        'New leads by week', '<span class="chart-key"><i></i>New leads</span>') +
      '<div class="chart-summary"><strong>' + number(trendTotal) +
      '</strong><span>leads in 8 weeks</span></div>' + trendChart(data.trend) +
      '</section><section class="card mix-card">' + sectionHead('Customer mix',
        'Leads by customer category') + mix(data.categories, d.total) + '</section></div>' +
      '<div class="panel-grid"><section class="card">' + sectionHead('Priority leads',
        'Highest-ranked open opportunities', sectionLink) + ranked(data.top) +
      '</section><section class="card">' + sectionHead('Upcoming follow-ups', 'Scheduled customer outreach',
        jump('followups', 'View all')) + agenda(data.agenda) + '</section></div>' +
      '<div class="panel-grid thirds"><section class="card">' + sectionHead('Pipeline stages',
        'Leads at each sales stage') + '<div class="stat-list">' + funnel +
      '</div></section><section class="card">' + sectionHead('Sales activity',
        'Proposals, follow-ups, and outcomes') + '<div class="stat-list">' + facts.map(([k, v]) =>
        '<div class="detail-line"><span>' + k + '</span><strong>' + v + '</strong></div>').join('') +
      '</div></section><section class="card">' + sectionHead('Lead aging', 'Age of open opportunities') +
      '<div class="stat-list"><div class="age-num">' + d.avg_age.toFixed(1) +
      ' <small>days on average</small></div>' + aging + '</div></section></div>' +
      '<div class="panel-grid"><section class="card">' + sectionHead('Recent customer activity',
        'Latest changes in the selected cohort') + '<div class="stat-list">' + activity(data) +
      '</div></section><section class="card">' + sectionHead('Team performance',
        'Assigned leads and confirmed projects', jump('team', 'View team')) + '<div class="stat-list">' + (
        team || '<p class="muted">No assigned leads.</p>') + '</div></section></div>';
    const drill = (metric,extra={}) => S().navigate('reports',{...filters,metric,...extra});
    const linkMetric = (element,metric,extra) => {
      const control=document.createElement('button');
      control.type='button'; control.dataset.metric=metric; control.className=element.className+' metric-link';
      control.innerHTML=element.innerHTML;
      control.addEventListener('click',()=>drill(metric,extra));
      element.replaceWith(control);
    };
    const kpis=['pipeline_value','total','high','conversion'];
    host.querySelectorAll('.metrics .metric').forEach((el,i)=>linkMetric(el,kpis[i]));
    const factKeys=['total_value','proposals','awaiting','confirmed_value','upcoming','overdue','response','completed','failed','won','lost'];
    host.querySelectorAll('.thirds .card:nth-child(2) .detail-line').forEach((el,i)=>linkMetric(el,factKeys[i]));
    host.querySelectorAll('.stage-row').forEach(el=>linkMetric(el,'total',{status:el.querySelector('span').textContent}));
    host.querySelectorAll('.age-num').forEach(el=>linkMetric(el,'age'));
    host.querySelectorAll('[data-age-band]').forEach(el=>linkMetric(el,'age',{age_bucket:el.querySelector('span').textContent}));
    host.querySelectorAll('[data-owner]').forEach(el=>linkMetric(el,'total',{owner_id:el.dataset.owner}));
    const monthRows=(data.monthly||[]).map(r=>'<tr><td><button class="wf-text" data-month="'+e(r.month)+'">'+e(r.month)+'</button></td><td>'+number(r.won)+'</td><td>'+e(S().money(r.confirmed_value))+'</td></tr>').join('');
    host.insertAdjacentHTML('beforeend','<section class="card monthly">'+sectionHead('Monthly sales performance','Confirmed sales by closure month',jump('reports','Reports'))+
      (monthRows?'<div class="table-scroll"><table><thead><tr><th>Month</th><th>Won deals</th><th>Confirmed value</th></tr></thead><tbody>'+monthRows+'</tbody></table></div>':'<div class="empty">No confirmed sales for this cohort.</div>')+'</section>');
    host.querySelectorAll('[data-month]').forEach(el=>el.onclick=()=>drill('monthly',{month:el.dataset.month}));
    host.querySelector('[data-period]').onchange = ev => {
      setPeriod(ev.target.value);
      refresh();
    };
    host.querySelector('[data-filter]').onclick = filterDialog;
    host.querySelector('[data-import]').onclick = () => S().navigate('leads', {
      action: 'import'
    });
    host.querySelector('[data-new]').onclick = () => S().navigate('leads', {
      action: 'new'
    });
    host.querySelectorAll('[data-category]').forEach(b => b.onclick = () => {
      drill('total',{category:b.dataset.category});
    });
    host.querySelectorAll('[data-go]').forEach(b => b.onclick = () => b.dataset.go==='leads'?drill('open'):b.dataset.go==='followups'?drill('upcoming'):b.dataset.go==='reports'?drill('total'):S().navigate(b.dataset.go));
    host.querySelectorAll('[data-lead]').forEach(b => b.onclick = () => S().navigate('leads', {
      id: b.dataset.lead,
      ...(b.dataset.tab ? {
        tab: b.dataset.tab
      } : {})
    }));
  }
  async function refresh() {
    const node = host,
      rev = ++version;
    if (!node?.isConnected) return;
    try {
      const data = await S().api('/api/dashboard?' + new URLSearchParams(filters));
      if (node.isConnected && rev === version) paint(data);
    } catch (err) {
      if (node.isConnected && rev === version) node.innerHTML = '<div class="error-box">' + e(err
        .message) + ' <button class="btn" data-retry>Retry</button></div>';
      node.querySelector('[data-retry]')?.addEventListener('click', refresh);
    }
  }
  async function render(view) {
    host = document.createElement('div');
    host.className = 'dashboard';
    view.replaceChildren(host);
    const node = host;
    node.innerHTML = '<div class="muted">Loading sales overview…</div>';
    reps = (await S().api('/api/users')).users;
    if (node.isConnected) await refresh();
  }
  window.Dashboard = {
    render,
    refresh
  };
})();
