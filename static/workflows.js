(() => {
  'use strict';

  const CATEGORIES = ['Industrial', 'Commercial', 'Residential', 'Small business'];
  const STAGES = ['New Lead', 'Contacted', 'Proposal Sent', 'Follow-up', 'Negotiation', 'Won', 'Lost'];
  const PRIORITIES = ['High', 'Medium', 'Low'];
  const RESPONSES = ['Awaiting response', 'Responded', 'Accepted', 'Rejected'];
  const DELIVERY = ['pending', 'processing', 'completed', 'failed', 'cancelled'];
  const PAGE_SIZE = 25;
  const S = () => window.Sky;
  const esc = value => S().escape(String(value ?? ''));
  const api = (path, options) => S().api(path, options);
  const go = (view, params = {}) => S().navigate(view, params);
  const icon = (name, size = 17) => S().icon(name, size);
  const money = value => S().money(Number(value) || 0);
  const fullDate = value => window.BusinessTime.format(value);
  const localInput = date => window.BusinessTime.input(date);
  const utcInput = value => window.BusinessTime.utc(value);
  const zonedLabel = label => label + ' (' + window.BusinessTime.zone() + ')';
  const field = (label, control, wide = false) => '<label class="wf-field' + (wide ? ' wf-wide' : '') +
    '"><span>' + esc(label) + '</span>' + control + '</label>';
  const input = (name, value = '', type = 'text', attrs = '') => '<input name="' + name + '" type="' + type +
    '" value="' + esc(value) + '" ' + attrs + '>';
  const area = (name, value, hint = '') => '<textarea name="' + name + '" rows="3" placeholder="' + esc(hint) +
    '">' + esc(value) + '</textarea>';
  const choices = (values, selected) => values.map(item => {
    const [value, label] = Array.isArray(item) ? item : [item, item];
    return '<option value="' + esc(value) + '"' + (String(selected ?? '') === String(value) ? ' selected' :
      '') + '>' + esc(label) + '</option>';
  }).join('');
  const select = (name, values, selected, attrs = '') => '<select name="' + name + '" ' + attrs + '>' + choices(
    values, selected) + '</select>';
  const btn = (action, label, glyph, kind = '', extra = '') => '<button type="button" class="wf-btn ' + kind +
    '" data-action="' + action + '" ' + extra + '>' + (glyph ? icon(glyph) : '') + esc(label) + '</button>';
  const nums = value => Number(value || 0).toLocaleString();
  const ownerLabel = lead => lead.owner_name || 'Unassigned';
  const desktopClass = value => String(value || '').toLowerCase().replace(/[^a-z0-9]+/g, '-');
  const badge = (text, type = '') => '<span class="wf-badge wf-' + desktopClass(type || text) +
    '"><i aria-hidden="true"></i>' + esc(text) + '</span>';
  const initials = name => String(name || 'Lead').trim().split(/\s+/).slice(0, 2).map(s => s[0]).join('')
    .toUpperCase();
  const avatar = (lead, large = false) => '<span aria-hidden="true" class="wf-avatar wf-tone-' + (Number(lead
    .id || 0) % 5) + (large ? ' wf-avatar-lg' : '') + '">' + esc(initials(lead.name)) + '</span>';
  const title = (heading, sub, actions = '') => '<div class="wf-head"><div><h1>' + esc(heading) + '</h1><p>' +
    esc(sub) + '</p></div><div class="wf-actions">' + actions + '</div></div>';
  const empty = (label, desc, glyph = 'layers') => '<div class="wf-empty"><span>' + icon(glyph, 21) +
    '</span><strong>' + esc(label) + '</strong><p>' + esc(desc) + '</p></div>';
  const menu = (name, list, caption, current = '') => '<label class="wf-filter"><span class="wf-sr">' + esc(
    caption) + '</span>' + select(name, [
    ['', caption], ...list
  ], current) + '</label>';
  const search = (placeholder, value = '') => '<label class="wf-search">' + icon('search') +
    '<input type="search" name="search" aria-label="' + esc(placeholder) + '" placeholder="' + esc(placeholder) +
    '" value="' + esc(value) + '"></label>';
  const panel = (heading, body, actions = '') => '<section class="wf-card"><div class="wf-panel-head"><h2>' +
    esc(heading) + '</h2>' + actions + '</div>' + body + '</section>';
  const warning = message => '<div role="alert" class="wf-error">' + esc(message) + '</div>';
  const errorMsg = err => err instanceof Error ? err.message : String(err || 'Something went wrong.');
  let active;
  let popup;

  function openDialog(heading, contents, onSave, submit = 'Save', setup) {
    closeDialog();
    const returnFocus = document.activeElement;
    const dlg = document.createElement('dialog');
    dlg.className = 'wf-dialog wf';
    dlg.setAttribute('aria-labelledby', 'wf-dialog-title');
    dlg.innerHTML = '<form><div class="wf-dialog-head"><h2 id="wf-dialog-title">' + esc(heading) +
      '</h2><button type="button" class="wf-close" aria-label="Close dialog" data-dismiss>' + icon('close') +
      '</button></div><div class="wf-dialog-body">' + contents +
      '<div data-form-error aria-live="polite"></div></div><div class="wf-dialog-foot"><button type="button" class="wf-btn" data-dismiss>Cancel</button><button class="wf-btn wf-primary" type="submit">' +
      esc(submit) + '</button></div></form>';
    document.body.appendChild(dlg);
    popup = dlg;
    const form = dlg.querySelector('form');
    const saveButton = form.querySelector('[type=submit]');
    dlg.addEventListener('close', () => {
      if (popup === dlg) popup = null;
      dlg.remove();
      if (returnFocus?.isConnected) returnFocus.focus();
    }, {
      once: true
    });
    dlg.querySelectorAll('[data-dismiss]').forEach(el => el.addEventListener('click', () => dlg.close()));
    let saving = false;
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (saving || !form.reportValidity()) return;
      saving = true;
      saveButton.disabled = true;
      const errorBox = form.querySelector('[data-form-error]');
      errorBox.textContent = '';
      try {
        await onSave(new FormData(form), dlg, form);
      } catch (err) {
        errorBox.innerHTML = warning(errorMsg(err));
        errorBox.scrollIntoView({
          block: 'nearest'
        });
      } finally {
        saving = false;
        saveButton.disabled = false;
      }
    });
    setup?.(form, dlg);
    dlg.showModal();
    return dlg;
  }

  function closeDialog() {
    if (popup?.open) popup.close();
  }

  function validContext(ctx) {
    return active === ctx && ctx.node.isConnected;
  }

  function customerLink(lead) {
    return '<button type="button" class="wf-person" data-action="customer" data-id="' + Number(lead.id) + '">' +
      avatar(lead) + '<span><strong>' + esc(lead.name) + '</strong><small>' + esc(lead.company || lead
        .category || 'Customer') + '</small></span></button>';
  }

  function pagination(root, items, pageState, draw) {
    const pages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
    pageState.page = Math.min(pages, Math.max(1, pageState.page));
    root.innerHTML = draw(items.slice((pageState.page - 1) * PAGE_SIZE, pageState.page * PAGE_SIZE)) +
      (items.length ? '<div class="wf-pagination"><span>' + nums((pageState.page - 1) * PAGE_SIZE + 1) + '–' +
        nums(Math.min(pageState.page * PAGE_SIZE, items.length)) + ' of ' + nums(items.length) +
        '</span><div><button type="button" data-page="-1" ' + (pageState.page === 1 ? 'disabled' : '') +
        '>Previous</button><button type="button" data-page="1" ' + (pageState.page === pages ? 'disabled' : '') +
        '>Next</button></div></div>' : '');
    root.querySelectorAll('[data-page]').forEach(button => button.onclick = () => {
      pageState.page += Number(button.dataset.page);
      pagination(root, items, pageState, draw);
    });
  }

  function showLeads(ctx) {
    const {
      node,
      leads,
      params
    } = ctx;
    const toolbar = search('Search leads, companies, or contacts') + menu('category', CATEGORIES,
        'All categories', params.category) + menu('priority', PRIORITIES, 'All priorities', params.priority) +
      menu('stage', STAGES, 'All stages', params.status) + menu('owner', ctx.users.map(u => [u.id, u.name]),
        'All owners', params.owner_id);
    node.innerHTML = title('Leads', 'Review opportunities ranked by priority and project potential.',
        btn('import', 'Import leads', 'upload') + btn('new', 'New lead', 'plus', 'wf-primary')) +
      '<section class="wf-card"><div class="wf-panel-head"><h2>Lead directory <span class="wf-count">' + nums(
        leads.length) + '</span></h2></div><form class="wf-toolbar">' + toolbar +
      '</form><div data-results></div></section>';
    const form = node.querySelector('.wf-toolbar'),
      state = {
        page: 1
      };
    const filter = () => {
      const q = Object.fromEntries(new FormData(form));
      const term = q.search.toLowerCase().trim();
      const list = leads.filter(l => (!q.category || l.category === q.category) && (!q.priority || l
          .priority === q.priority) && (!q.stage || l.status === q.stage) && (!q.owner || String(l
          .owner_id) === q.owner) && [l.name, l.company, l.phone, l.email, l.requirements].join(' ')
        .toLowerCase().includes(term));
      state.page = 1;
      pagination(node.querySelector('[data-results]'), list, state, rows => rows.length ?
        '<div class="wf-scroll"><table class="wf-table"><thead><tr><th>Customer</th><th>Project value</th><th>Priority</th><th>Sales stage</th><th>Owner</th></tr></thead><tbody>' +
        rows.map(l => '<tr><td>' + customerLink(l) + '</td><td><strong>' + esc(money(l.estimated_value)) +
          '</strong><small>' + nums(l.capacity_kw) + ' kW · ' + esc(l.category) + '</small></td><td>' +
          badge(l.priority) + '</td><td>' + badge(l.status) + '</td><td>' + esc(ownerLabel(l)) + '</td></tr>'
          ).join('') + '</tbody></table></div>' : empty('No matching leads', leads.length ?
          'Try another search or adjust the filters.' : 'Add a customer or import a marketing spreadsheet.',
          'users'));
    };
    form.onsubmit = e => e.preventDefault();
    form.oninput = filter;
    filter();
  }

  function showPipeline(ctx) {
    const {
      node,
      leads
    } = ctx;
    node.innerHTML = title('Sales pipeline', 'Track opportunities from first contact to project confirmation.',
        btn('new', 'New lead', 'plus', 'wf-primary')) +
      '<form class="wf-toolbar wf-board-controls">' + search('Search opportunities') + menu('owner', ctx.users
        .map(u => [u.id, u.name]), 'All owners') + '</form><div class="wf-board" data-board></div>';
    const form = node.querySelector('form');
    const draw = () => {
      const q = Object.fromEntries(new FormData(form));
      const list = leads.filter(l => (!q.owner || String(l.owner_id) === q.owner) && [l.name, l.company].join(
        ' ').toLowerCase().includes(q.search.trim().toLowerCase()));
      node.querySelector('[data-board]').innerHTML = STAGES.map((stage, idx) => {
        const rows = list.filter(l => l.status === stage);
        return '<section class="wf-lane" style="--lane:var(--wf-stage-' + idx + ')"><header><h2>' + esc(
            stage) + '</h2><span class="wf-count">' + rows.length +
          '</span></header><p class="wf-lane-total">' + esc(money(rows.reduce((s, l) => s + Number(l
            .estimated_value || 0), 0))) + '</p><div class="wf-lane-list">' +
          (rows.length ? rows.map(l =>
              '<button type="button" class="wf-opportunity" data-action="customer" data-id="' + Number(l
                .id) + '">' + badge(l.priority) + '<strong>' + esc(l.name) + '</strong><small>' + esc(l
                .company || l.category) + '</small><span class="wf-deal-size">' + esc(money(l
                .estimated_value)) + '</span><span class="wf-deal-foot">' + icon('bolt', 14) + nums(l
                .capacity_kw) + ' kW<span>' + esc(ownerLabel(l)) + '</span></span></button>').join('') :
            '<div class="wf-lane-empty">No opportunities</div>') + '</div></section>';
      }).join('');
    };
    form.oninput = draw;
    form.onsubmit = e => e.preventDefault();
    draw();
  }

  function canEdit(lead) {
    return S().user.role !== 'sales' || Number(lead?.owner_id) === Number(S().user.id);
  }

  function rowCell(label, value) {
    return '<div><dt>' + esc(label) + '</dt><dd>' + esc(value || '—') + '</dd></div>';
  }

  function stagePicker(lead) {
    return canEdit(lead) && (S().user.role !== 'sales' || !['Won','Lost'].includes(lead.status)) ? '<label class="wf-stage-select"><span>Sales stage</span>' + select('status', STAGES,
        lead.status, 'aria-label="Change sales stage" data-stage') + '</label>' :
      '<span class="wf-stage-select">Sales stage ' + badge(lead.status) + '</span>';
  }

  function showCustomer(ctx) {
    const {
      node,
      record
    } = ctx, l = record.lead;
    const editable = canEdit(l);
    node.innerHTML =
      '<button class="wf-back" data-action="all-leads">← All leads</button><div class="wf-head wf-record-head"><div class="wf-record-identity">' +
      avatar(l, true) + '<div><h1>' + esc(l.name) + '</h1><p>' + esc([l.company, l.category].filter(Boolean)
        .join(' · ')) + '</p></div></div><div class="wf-actions">' + (editable && !l.initial_contact_at && openOpportunity(l) ? btn('contact','Record first contact','clock') : '') + (editable ? btn('edit', 'Edit lead',
        'settings') : '') + '</div></div>' +
      '<div class="wf-record-strip">' + stagePicker(l) + '<div class="wf-strip-right">' + badge(l.priority) +
      '<span>Score <strong>' + nums(l.score) +
      '/100</strong></span></div></div><nav class="wf-tabs" aria-label="Lead record sections">' + ['Overview',
        'Proposals', 'Follow-ups', 'Conversation'
      ].map(t => '<button type="button" aria-pressed="' + (t === ctx.tab) + '" data-action="tab" data-tab="' +
        t + '">' + t + '</button>').join('') + '</nav><div data-tab-body></div>';
    const body = node.querySelector('[data-tab-body]');
    if (ctx.tab === 'Overview') {
      const activities = record.activities || [];
      const info = '<dl class="wf-facts">' + rowCell('Category decision',l.classification_reason) + rowCell('Rule confidence',l.classification_confidence) + rowCell('Business type',l.business_type) +
        rowCell('Actual first contact',fullDate(l.initial_contact_at)) + rowCell('Last customer response',fullDate(l.last_response_at)) + rowCell('Last outbound',fullDate(l.last_outbound_at))+
        rowCell('Next scheduled activity',fullDate(l.next_activity_at)) + rowCell('Age',nums(l.age_days)+' days') + (l.status==='Won'?rowCell('Confirmed value',l.won_value == null ? 'Unknown' : money(l.won_value)):l.status==='Lost'?rowCell('Lost reason',l.lost_reason):'') + rowCell('Email', l.email) + rowCell('Phone', l.phone) + rowCell(
          'Priority assessment', l.score_reason || l.priority) + rowCell('Account owner', ownerLabel(l)) +
        rowCell('Lead created', fullDate(l.created_at)) + rowCell('System capacity', nums(l.capacity_kw) +
        ' kW') + rowCell('Monthly consumption', nums(l.monthly_kwh) + ' kWh') + rowCell(
          'Estimated project value', money(l.estimated_value)) + rowCell('WhatsApp communication', l
          .do_not_contact ? 'Do not contact' : l.wa_opt_in ? 'Opted in' : 'Consent pending') +
        '</dl><div class="wf-description"><h3>Installation requirements</h3><p>' + esc(l.requirements ||
          'No requirements recorded.') + '</p></div>';
      const activity = activities.length ? '<ol class="wf-timeline">' + activities.map(a => '<li><div><strong>' +
        esc(a.detail || a.action) + '</strong><small>' + esc([a.actor_name || a.user_name || '', fullDate(a
          .created_at)].filter(Boolean).join(' · ')) + '</small></div></li>').join('') + '</ol>' : empty(
        'No recorded activity', 'Changes and team notes appear here.', 'activity');
      body.innerHTML = '<div class="wf-detail-grid">' + panel('Customer details', info + historyList('Stage transitions',record.stage_history,entry=>[entry.from_stage || entry.from_status,entry.to_stage || entry.to_status || entry.status].filter(Boolean).join(' → ') + (entry.reason?' · '+entry.reason:''))) + panel(
        'Activity history', activity, editable ? btn('note', 'Add note', 'plus', 'wf-compact') : '') + '</div>';
    } else if (ctx.tab === 'Proposals') {
      body.innerHTML = panel('Proposals', proposalTable(record.proposals, ctx, true), openOpportunity(l) ? btn('proposal',
        'Record proposal', 'plus', 'wf-compact') : '');
    } else if (ctx.tab === 'Follow-ups') {
      body.innerHTML = panel('Scheduled follow-ups', followTable(ctx.followups, ctx, true), eligibleForFollowup(l) ? btn(
        'schedule', 'Schedule', 'plus', 'wf-compact') : '');
    } else {
      const history = ctx.messages.length ? '<ol class="wf-messages">'+ctx.messages.map(m=>'<li class="wf-message '+(m.direction==='inbound'?'wf-in':'wf-out')+'"><div><strong>'+esc(m.direction==='inbound'?l.name:'SkyWave Energy')+'</strong><small>'+esc(fullDate(m.created_at))+'</small></div><p dir="auto">'+esc(m.body)+'</p><small>'+esc([m.channel,m.delivery_status].filter(Boolean).join(' · '))+'</small>'+
        (editable && m.context_kind==='ambiguous'?btn('associate','Associate reply','file','wf-compact','data-id="'+Number(m.id)+'"'):'')+'</li>').join('')+'</ol>':empty('No messages recorded','Incoming replies and automated follow-ups appear here.','mail');
      const assist=S().preferences.ai_enabled ? '<div class="wf-assist">'+field('Draft language',select('language',[['en','English'],['ur','اردو'],['roman-ur','Roman Urdu']],'en'))+'<div class="wf-actions">'+btn('insights','Generate insights','bolt','wf-primary')+'</div><div data-insights aria-live="polite"></div></div>' : '<p class="wf-description">The assistant is disabled in workspace settings.</p>';
      const manual=editable && eligibleForFollowup(l) && ctx.messageMeta.service_window_open ? btn('manual-reply','Compose reply','mail','wf-compact') : '';
      const consent=historyList('Consent history',ctx.messageMeta.consent_history,e=>[e.action || e.status || (e.granted?'Opted in':'Opted out'),e.source || e.reason].filter(Boolean).join(' · '));
      body.innerHTML='<div class="wf-detail-grid">'+panel('Communication history',history+consent,(editable?btn('reply','Log reply','plus','wf-compact'):'')+manual)+panel('Communication assistant',assist)+'</div>';
      if(ctx.params.insights && S().preferences.ai_enabled) { delete ctx.params.insights; insights(ctx,node.querySelector('[data-action=insights]')); }
    }
    const stage = node.querySelector('[data-stage]');
    if (stage) stage.onchange = () => {
      const selected = stage.value;
      stage.value = l.status;
      if(selected === 'Contacted' && openOpportunity(l) && !l.initial_contact_at) return contactForm(ctx);
      stageForm(ctx, selected);
    };
  }

  function historyList(heading, entries, description) {
    if(!entries?.length) return '';
    return '<div class="wf-description"><h3>'+esc(heading)+'</h3></div><ul class="wf-history">'+entries.map(entry=>
      '<li>'+esc(description(entry))+'<small>'+esc(fullDate(entry.occurred_at || entry.created_at || entry.changed_at || entry.event_at))+'</small></li>').join('')+'</ul>';
  }

  function stageForm(ctx, status) {
    const lead=ctx.record.lead;
    const reopen=['Won','Lost'].includes(lead.status);
    const extra=(status==='Won'?field('Actual confirmed value (PKR)',input('won_value',lead.won_value,'number','required min="0" step="0.01"')):'')+
      (status==='Lost'?field('Why was this opportunity lost?',area('lost_reason','')):'')+
      (reopen?field('Audit reason for reopening',area('reopen_reason','')):'');
    openDialog('Change sales stage','<p class="wf-form-note">'+esc(lead.name)+' · '+esc(lead.status)+' → '+esc(status)+'</p>'+extra,async(data,dlg)=>{
      const fields=Object.fromEntries(data); if(status==='Won') fields.won_value=Number(fields.won_value);
      if(status==='Lost' && !fields.lost_reason.trim()) throw Error('Enter a lost-deal reason.');
      if(reopen && !fields.reopen_reason.trim()) throw Error('Explain why the opportunity is reopening.');
      await api('/api/leads/'+lead.id,{method:'PATCH',body:{status,...fields}}); dlg.close(); S().toast('Sales stage updated'); await reload(ctx);
    },reopen?'Reopen opportunity':'Change stage');
  }

  function timingPayload(data) {
    const timing=data.get('interval');
    if(timing==='custom') return {followup_at:utcInput(data.get('custom_date'))};
    return timing==='default'?{}:{followup_days:Number(timing)};
  }

  function contactForm(ctx) {
    const lead=ctx.record.lead;
    const fields=field(zonedLabel('Actual first contact'),input('contact_at',localInput(new Date()),'datetime-local','required'),true)+timingFields('contact');
    openDialog('Record initial customer contact','<div class="wf-form-grid">'+fields+'</div>',async(data,dlg)=>{
      const result=await api('/api/leads/'+lead.id+'/contact',{method:'POST',body:{contact_at:utcInput(data.get('contact_at')),...timingPayload(data)}});
      dlg.close(); S().toast(result.scheduling?.message || 'Initial customer contact recorded'); await reload(ctx);
    },'Record contact',setupTiming);
  }

  function lookup(ctx, id) {
    return ctx.record?.lead.id === Number(id) ? ctx.record.lead : (ctx.leads || []).find(l => Number(l.id) ===
      Number(id));
  }

  function proposalTable(rows, ctx, focused = false) {
    if (!rows.length) return empty('No proposals found', focused ? 'Record a proposal when it has been sent.' :
      'Adjust the filters or record a proposal.', 'file');
    return '<div class="wf-scroll"><table class="wf-table"><thead><tr><th>Proposal</th>' + (focused ? '' :
        '<th>Customer</th>') +
      '<th>Amount</th><th>Sent</th><th>Response</th><th><span class="wf-sr">Details</span></th></tr></thead><tbody>' +
      rows.map(p => '<tr><td><strong>' + esc(p.title) + '</strong><small>' + nums(p.capacity_kw) +
        ' kW</small></td>' + (focused ? '' :
          '<td><button type="button" class="wf-text" data-action="customer" data-id="' + Number(p.lead_id) +
          '">' + esc(p.lead_name || lookup(ctx, p.lead_id)?.name) + '</button></td>') + '<td>' + esc(money(p
          .amount)) + '</td><td>' + esc(fullDate(p.sent_at)) + '</td><td>' + badge(p.status) +
        '</td><td><button type="button" class="wf-text" data-action="proposal-detail" data-id="' + Number(p.id) +
        '">View<span class="wf-sr"> ' + esc(p.title) + '</span></button></td></tr>').join('') +
      '</tbody></table></div>';
  }

  function showProposals(ctx) {
    const {
      node,
      proposals
    } = ctx;
    node.innerHTML = title('Proposals', 'Track solar quotations, project details, and customer responses.', btn(
        'proposal', 'Record proposal', 'plus', 'wf-primary')) +
      '<section class="wf-card"><div class="wf-panel-head"><h2>Proposal register <span class="wf-count">' + nums(
        proposals.length) + '</span></h2></div><form class="wf-toolbar">' + search(
        'Search proposals or customers') + menu('status',[...RESPONSES,'Superseded'],'All responses') +
      '</form><div data-results></div></section>';
    const form = node.querySelector('form'),
      state = {
        page: 1
      };
    const filter = () => {
      const q = Object.fromEntries(new FormData(form));
      const filtered = proposals.filter(p => (!q.status || p.status === q.status) && [p.title, p.lead_name, p
        .equipment
      ].join(' ').toLowerCase().includes(q.search.trim().toLowerCase()));
      state.page = 1;
      pagination(node.querySelector('[data-results]'), filtered, state, rows => proposalTable(rows, ctx));
    };
    form.onsubmit = e => e.preventDefault();
    form.oninput = filter;
    filter();
  }

  function jobDescription(job) {
    const purpose = job.job_kind === 'reply' ? 'Manual reply' : 'Reminder';
    return purpose + (job.proposal_id ? ' · Proposal #' + Number(job.proposal_id) : ' · General');
  }

  function followTable(rows, ctx, focused = false) {
    if (!rows.length) return empty('No follow-ups found', 'Scheduled outreach and delivery results appear here.',
      'clock');
    return '<div class="wf-scroll"><table class="wf-table"><thead><tr>' + (focused ? '' : '<th>Customer</th>') +
      '<th>Scheduled for</th><th>Follow-up type</th><th>Delivery</th><th>Status</th><th><span class="wf-sr">Actions</span></th></tr></thead><tbody>' +
      rows.map(f => '<tr>' + (focused ? '' :
          '<td><button type="button" class="wf-text" data-action="customer" data-id="' + Number(f.lead_id) +
          '">' + esc(f.lead_name || lookup(ctx, f.lead_id)?.name) + '</button></td>') + '<td><strong>' + esc(
          fullDate(f.due_at)) + '</strong></td><td>' + jobDescription(f) + '</td><td>' + esc(f.channel === 'outbox' ? 'Local outbox' : f.channel ===
          'whatsapp' ? 'WhatsApp' : '—') + '</td><td>' + badge(f.status) +
        (f.approval_status==='pending' && f.status==='pending' ? '<small>Awaiting approval</small>' : '') +
        (f.hold_reason && f.status==='pending' ? '<small>Held for review</small>' : '') +
        '</td><td><button type="button" class="wf-text" data-action="follow-detail" data-id="' + Number(f.id) +
        '">View</button></td></tr>').join('') + '</tbody></table></div>';
  }

  function showFollowups(ctx) {
    const {
      node,
      followups
    } = ctx;
    node.innerHTML = title('Follow-ups', 'Manage scheduled outreach and check delivery outcomes.', btn('reload',
        'Refresh', 'clock') + btn('schedule', 'Schedule follow-up', 'plus', 'wf-primary')) +
      '<section class="wf-card"><div class="wf-panel-head"><h2>Follow-up queue <span class="wf-count">' + nums(
        followups.length) + '</span></h2></div><form class="wf-toolbar">' + search('Search customers') + menu(
        'status', DELIVERY.map(s => [s, s[0].toUpperCase() + s.slice(1)]), 'All statuses', ctx.params.status) +
      '</form><div data-results></div></section>';
    const form = node.querySelector('form'),
      state = {
        page: 1
      };
    const filter = () => {
      const q = Object.fromEntries(new FormData(form));
      const filtered = followups.filter(f => (!q.status || f.status === q.status) && (f.lead_name || lookup(
        ctx, f.lead_id)?.name || '').toLowerCase().includes(q.search.trim().toLowerCase()));
      state.page = 1;
      pagination(node.querySelector('[data-results]'), filtered, state, rows => followTable(rows, ctx));
    };
    form.onsubmit = e => e.preventDefault();
    form.oninput = filter;
    filter();
  }

  function leadForm(ctx, lead) {
    const l = lead || {},
      privileged = S().user.role !== 'sales';
    const details = field('Customer name', input('name', l.name, 'text',
        'required maxlength="160" autocomplete="name"'), true) +
      field('Company', input('company', l.company, 'text', 'autocomplete="organization" maxlength="180"')) +
      field('Business type', input('business_type',l.business_type,'text','maxlength="180"')) + field('Category', select('category', [
        ['', 'Classify automatically'], ...CATEGORIES
      ], l.category_source === 'automatic' ? '' : l.category)) +
      field('Email', input('email', l.email, 'email', 'maxlength="254" autocomplete="email"')) + field('Phone',
        input('phone', l.phone, 'tel', 'maxlength="40" placeholder="+92…" autocomplete="tel"')) +
      '<p class="wf-form-note wf-wide">Enter at least one contact method. Include the country code for WhatsApp. A changed number needs fresh consent and a new consent source.</p>' +
      field('System capacity (kW)', input('capacity_kw', l.capacity_kw, 'number', 'min="0" step="any"')) +
      field('Monthly electricity use (kWh)', input('monthly_kwh', l.monthly_kwh, 'number',
      'min="0" step="any"')) +
      field('Estimated project value', input('estimated_value', l.estimated_value, 'number',
        'min="0" step="0.01"')) +
      (privileged ? field('Account owner', select('owner_id', ctx.users.filter(u => u.active !== 0 && u
          .active !== false || u.id === l.owner_id).map(u => [u.id, u.name]), l.owner_id || S().user.id)) +
        field('Priority override', select('priority_override', [
          ['', 'Use calculated priority'], ...PRIORITIES
        ], l.priority_override)) : '') +
      (privileged ? field('Business tier override',select('rank_tier_override',[['','Use category tier'],[1,'Tier 1'],[2,'Tier 2'],[3,'Tier 3']],l.rank_tier_override)) : '') +
      field('Reason for a manual classification or ranking change',input('override_reason','','text','maxlength="500"'),true) +
      field('WhatsApp consent source',input('consent_source','','text','maxlength="250" placeholder="For example, signed site survey"'),true) +
      field('Requirements', area('requirements', l.requirements,
        'System type, installation site, or customer needs'), true) +
      '<label class="wf-checkbox wf-wide"><input type="checkbox" name="wa_opt_in" ' + (l.wa_opt_in ? 'checked' :
        '') +
      '>Customer has opted in to WhatsApp follow-ups</label><label class="wf-checkbox wf-wide"><input type="checkbox" name="do_not_contact" ' +
      (l.do_not_contact ? 'checked' : '') + '>Do not contact this customer</label>';
    openDialog(lead ? 'Edit lead' : 'New lead', '<div class="wf-form-grid">' + details + '</div>', async (data,
      dlg) => {
      const payload = Object.fromEntries(data);
      for (const key of ['capacity_kw', 'monthly_kwh', 'estimated_value']) payload[key] = Number(payload[
        key] || 0);
      if (!payload.email.trim() && !payload.phone.trim()) throw Error(
        'Enter an email address or a phone number.');
      if (!lead && !payload.category) delete payload.category;
      if (privileged) {
        payload.priority_override = payload.priority_override || null;
        payload.rank_tier_override = payload.rank_tier_override ? Number(payload.rank_tier_override) : null;
        if(payload.priority_override === (l.priority_override || null)) delete payload.priority_override;
        if(payload.rank_tier_override === (l.rank_tier_override || null)) delete payload.rank_tier_override;
        if (payload.owner_id) payload.owner_id = Number(payload.owner_id);
        else delete payload.owner_id;
      }
      if(lead && payload.category === (l.category_source==='automatic' ? '' : l.category)) delete payload.category;
      if(!payload.override_reason?.trim()) delete payload.override_reason;
      if(!payload.consent_source?.trim()) delete payload.consent_source;
      payload.wa_opt_in = data.has('wa_opt_in');
      payload.do_not_contact = data.has('do_not_contact');
      const result = await api(lead ? '/api/leads/' + l.id : '/api/leads', {
        method: lead ? 'PATCH' : 'POST',
        body: payload
      });
      dlg.close();
      S().toast(lead ? 'Lead updated' : 'Lead created');
      if (!lead && result.lead?.id) go('leads', {
        id: result.lead.id
      });
      else await reload(ctx);
    }, lead ? 'Save changes' : 'Create lead', form => {
      // Consent belongs to the recipient number. A replacement number needs fresh consent.
      const phone = form.elements.phone,
        consent = form.elements.wa_opt_in,
        blocked = form.elements.do_not_contact;
      phone.addEventListener('input', () => {
        consent.checked = false;
        form.elements.consent_source.value = '';
      });
      const updateConsent = () => {
        consent.disabled = blocked.checked;
        if (blocked.checked) consent.checked = false;
      };
      blocked.addEventListener('change', updateConsent);
      updateConsent();
    });
  }

  function importForm(ctx) {
    const sample =
      'name,company,email,phone,category,capacity_kw,monthly_kwh,estimated_value,requirements\r\nExample Customer,Sample Company,example@example.com,,Commercial,50,6000,0,Rooftop installation\r\n';
    const contents = '<label class="wf-file-drop">' + icon('upload', 26) +
      '<strong>Choose a spreadsheet</strong><span>Excel workbook (.xlsx) or comma-separated file (.csv)</span><input type="file" name="file" accept=".csv,.xlsx" required></label><p class="wf-form-note">Include a name and either an email or a phone number in each row. Add capacity, electricity use, project value, and requirements to improve priority scoring.</p><a class="wf-text" download="skywave-lead-template.csv" href="data:text/csv;charset=utf-8,' +
      encodeURIComponent(sample) + '">Download CSV template</a>';
    let approved = null;
    let mapping = null;
    const dialog = openDialog('Import leads',contents+'<div data-preview aria-live="polite"></div>',async(data,dlg,form)=>{
      const file = form.elements.file.files[0];
      if(!file) throw Error('Choose an Excel workbook or CSV file.');
      const payload = new FormData(); payload.append('file',file);
      if(mapping) payload.append('mapping',JSON.stringify(mapping));
      const save=form.querySelector('[type=submit]');
      const preview=form.querySelector('[data-preview]');
      if(!approved) {
        const report=await api('/api/import/preview',{method:'POST',body:payload});
        if(!dlg.open || form.elements.file.files[0]!==file) return;
        approved=report; mapping={...report.mapping};
        const fields=Array.isArray(report.fields)?report.fields:Object.keys(report.fields || {});
        const options=[['','Skip'],...report.headers.map((h,i)=>[i,h || 'Column '+(i+1)])];
        const controls=fields.map(f=>{const key=typeof f==='string'?f:f.key;return field(key.replaceAll('_',' '),select('map_'+key,options,mapping[key] ?? '','data-map="'+esc(key)+'"'));}).join('');
        const rows=report.rows.map(r=>'<tr><td>'+Number(r.row)+'</td><td>'+esc(r.name)+'</td><td>'+esc(r.category)+'</td><td>'+esc(r.score ?? '—')+'</td><td>'+esc(r.priority)+'</td><td>'+esc(r.status)+'</td><td>'+esc(r.reason)+'</td></tr>').join('');
        preview.innerHTML='<p class="wf-form-note">Header row '+Number(report.header_row)+' · '+Number(report.total)+' rows · '+Number(report.valid)+' valid · '+Number(report.duplicates)+' duplicates · '+Number(report.invalid)+' invalid</p>'+
          '<details class="wf-intake-map"><summary>Map spreadsheet columns</summary><div class="wf-form-grid">'+controls+'</div></details>'+
          '<div class="wf-import-preview wf-scroll"><table class="wf-table"><thead><tr><th>Row</th><th>Name</th><th>Category</th><th>Score</th><th>Priority</th><th>Status</th><th>Details</th></tr></thead><tbody>'+rows+'</tbody></table></div>';
        preview.querySelectorAll('[data-map]').forEach(control=>control.onchange=()=>{
          mapping=Object.fromEntries([...preview.querySelectorAll('[data-map]')].filter(c=>c.value!=='').map(c=>[c.dataset.map,Number(c.value)]));
          approved=null; save.textContent='Preview new mapping';
          preview.querySelector('.wf-import-preview')?.replaceChildren();
        });
        save.textContent='Confirm import'; return;
      }
      const report=await api('/api/import',{method:'POST',body:payload});
      await reload(ctx);
      if(!dlg.isConnected) return;
      dlg.querySelector('.wf-dialog-body').innerHTML='<div class="wf-import-counts">'+[['Imported',report.imported],['Duplicates',report.duplicates],['Invalid',report.invalid]].map(([l,n])=>'<div><b>'+nums(n)+'</b><span>'+l+'</span></div>').join('')+'</div>'+
        ((report.invalid || report.duplicates)?'<a class="wf-text" href="/api/import/'+Number(report.import_id)+'/rejected.csv">Download rejected rows</a>':'')+
        (report.errors?.length?'<ol class="wf-import-errors">'+report.errors.map(e=>'<li><strong>Row '+nums(e.row)+'</strong> '+esc(e.reason)+'</li>').join('')+'</ol>':'');
      save.remove(); form.querySelector('.wf-dialog-foot [data-dismiss]').textContent='Done';
    },'Preview spreadsheet');
    dialog.querySelector('input[type=file]').onchange=()=>{approved=null;mapping=null;dialog.querySelector('[data-preview]').replaceChildren();dialog.querySelector('[type=submit]').textContent='Preview spreadsheet';};
  }

  function openOpportunity(lead) {
    return canEdit(lead) && !['Won', 'Lost'].includes(lead.status);
  }

  function eligibleForFollowup(lead) {
    return openOpportunity(lead) && lead.phone && lead.wa_opt_in && !lead.do_not_contact;
  }

  function selectedLeadField(ctx, eligible = openOpportunity) {
    const lead = ctx.record?.lead;
    if (lead) return field('Customer', input('customer_name', lead.name, 'text', 'readonly') + input('lead_id',
      lead.id, 'hidden'), true);
    const rows = (ctx.leads || []).filter(eligible);
    return field('Customer', select('lead_id', [
      ['', 'Choose a customer'], ...rows.map(l => [l.id, l.name + (l.company ? ' · ' + l.company : '')])
    ], '', 'required'), true);
  }

  function timingFields(context) {
    const preset=context==='proposal' ? S().preferences.proposal_days : S().preferences.general_days;
    const values=context==='manual'?[]:[['default','Management default ('+preset+' days)'],['0','No automated follow-up']];
    values.push(...[...new Set([1,2,3,4,7,preset])].sort((a,b)=>a-b).map(n=>[n,'After '+n+(n===1?' day':' days')]),['custom','Custom date and time']);
    return field('Follow-up timing',select('interval',values,context==='manual'?preset:'default'),true)+
      '<div class="wf-wide" data-custom hidden>'+field(zonedLabel('Custom date and time'),input('custom_date','','datetime-local'),true)+'</div>';
  }

  function setupTiming(form) {
    const interval = form.elements.interval;
    const update = () => {
      form.querySelector('[data-custom]').hidden = interval.value !== 'custom';
      form.elements.custom_date.required = interval.value === 'custom';
    };
    interval.addEventListener('change', update);
    update();
  }

  function proposalForm(ctx, original) {
    const lead=ctx.record?.lead || (original?lookup(ctx,original.lead_id):null);
    if(!lead && !ctx.leads.some(openOpportunity)) return S().toast('Add or reopen an assigned lead to record a proposal.');
    const customer=original ? field('Customer',input('customer',lead.name,'text','readonly')+input('lead_id',lead.id,'hidden'),true) : selectedLeadField(ctx);
    const content='<div class="wf-form-grid">'+customer+field('Proposal title',input('title',original?.title,'text','required maxlength="200"'),true)+
      field('Proposed price (PKR)',input('amount',original?.amount ?? lead?.estimated_value,'number','required min="0.01" step="0.01"'))+
      field('Installation capacity (kW)',input('capacity_kw',original?.capacity_kw ?? lead?.capacity_kw,'number','min="0" step="any"'))+
      field('Equipment',area('equipment',original?.equipment),true)+field('Installation requirements',area('installation_requirements',original?.installation_requirements),true)+
      field('Additional notes',area('notes',original?.notes),true)+
      field(zonedLabel('Actual sending time'),input('sent_at',localInput(new Date()),'datetime-local','required'))+
      field('Sending channel',select('sending_channel',['Email','WhatsApp','In person','Other'],original?.sending_channel || 'Email'))+
      field('Proposal document (PDF)', input('file','','file','accept="application/pdf,.pdf"'),true)+timingFields('proposal')+'</div>';
    openDialog(original?'Record proposal revision':'Record sent proposal',content,async(data,dlg)=>{
      const payload={lead_id:Number(data.get('lead_id')),title:data.get('title'),amount:Number(data.get('amount')),capacity_kw:Number(data.get('capacity_kw')||0),
        equipment:data.get('equipment'),installation_requirements:data.get('installation_requirements'),notes:data.get('notes'),sent_at:utcInput(data.get('sent_at')),
        sending_channel:data.get('sending_channel'),...timingPayload(data)};
      if(original) payload.revision_of=original.id;
      let body=payload;
      const file=data.get('file');
      if(file?.size) {body=new FormData();body.append('data',JSON.stringify(payload));body.append('file',file);}
      const result=await api('/api/proposals',{method:'POST',body});dlg.close();S().toast(result.scheduling?.restriction || 'Proposal recorded');await reload(ctx);
    },original?'Save revision':'Record proposal',setupTiming);
  }

  function detailsDialog(heading, contents) {
    const dlg = openDialog(heading, contents, async (_data, dialog) => dialog.close(), 'Done');
    dlg.querySelector('.wf-dialog-foot [data-dismiss]').hidden = true;
  }

  async function proposalDetail(ctx,id) {
    const p=(ctx.record?.proposals || ctx.proposals).find(item=>Number(item.id)===id);
    if(!p) return;
    const record=ctx.record || await api('/api/leads/'+Number(p.lead_id));
    if(!validContext(ctx)) return;
    const files=p.has_pdf?'<div class="wf-actions"><a class="wf-btn" target="_blank" rel="noopener" href="/api/proposals/'+id+'/pdf">Preview PDF</a><a class="wf-btn" href="/api/proposals/'+id+'/pdf?download=1">Download PDF</a></div>':'';
    const content='<dl class="wf-facts wf-dialog-facts">'+rowCell('Proposal number',p.number)+rowCell('Version',p.version)+rowCell('Customer',record.lead.name)+
      rowCell('Sent',fullDate(p.sent_at))+rowCell('Sending channel',p.sending_channel)+rowCell('Sent by',p.sender_name || ctx.users.find(u=>u.id===p.sent_by)?.name || '—')+
      rowCell('Proposed price',money(p.amount))+rowCell('Capacity',nums(p.capacity_kw)+' kW')+rowCell('Equipment',p.equipment)+rowCell('Installation requirements',p.installation_requirements)+
      rowCell('Additional notes',p.notes)+'</dl>'+files+historyList('Proposal history',(record.proposal_history||[]).filter(h=>h.proposal_id===p.id),e=>[e.from_status,e.to_status].filter(Boolean).join(' → '));
    if(!canEdit(record.lead) || p.status==='Superseded') return detailsDialog(p.title,content+badge(p.status));
    const revision=openOpportunity(record.lead)?'<button type="button" class="wf-btn" data-revision>Record revision</button>':'';
    const dlg=openDialog(p.title,content+field('Customer response',select('status',RESPONSES,p.status))+revision,async(data,dialog)=>{
      if(data.get('status')!==p.status){await api('/api/proposals/'+id,{method:'PATCH',body:{status:data.get('status')}});S().toast('Proposal response updated');await reload(ctx);}
      dialog.close();
    },'Save');
    dlg.querySelector('[data-revision]')?.addEventListener('click',()=>{dlg.close();proposalForm(ctx,p);});
  }

  async function scheduleForm(ctx) {
    if (!ctx.record && !ctx.leads.some(eligibleForFollowup)) {
      return S().toast('Choose an open, assigned lead with a phone number and WhatsApp consent.');
    }
    const contents = '<div class="wf-form-grid">' + selectedLeadField(ctx, eligibleForFollowup) + field('Purpose', select(
        'proposal_id', [
          ['', 'General follow-up']
        ]), true) + timingFields('manual') +
      '<p class="wf-form-note wf-wide">WhatsApp follow-ups require customer consent and a phone number. Times use the configured business time zone.</p></div>';
    const proposals = ctx.record?.proposals || ctx.proposals || (await api('/api/proposals')).proposals;
    if (!validContext(ctx)) return;
    openDialog('Schedule follow-up', contents, async (data, dlg) => {
      const due = data.get('interval') === 'custom' ? new Date(utcInput(data.get('custom_date'))) : new Date(Date
        .now() + Number(data.get('interval')) * 86400000);
      const payload = {
        lead_id: Number(data.get('lead_id')),
        due_at: due.toISOString()
      };
      if (data.get('proposal_id')) payload.proposal_id = Number(data.get('proposal_id'));
      await api('/api/followups', {
        method: 'POST',
        body: payload
      });
      dlg.close();
      S().toast('Follow-up scheduled');
      await reload(ctx);
    }, 'Schedule follow-up', form => {
      setupTiming(form);
      const update = () => {
        const leadId = Number(form.elements.lead_id.value);
        const rows = proposals.filter(p => Number(p.lead_id) === leadId && p.status ===
          'Awaiting response');
        form.elements.proposal_id.innerHTML = choices([
          ['', 'General follow-up'], ...rows.map(p => [p.id, 'Proposal · ' + p.title])
        ], '');
      };
      form.elements.lead_id.addEventListener('change', update);
      update();
    });
  }

  function followDetail(ctx, id) {
    const f = ctx.followups.find(item => Number(item.id) === id);
    if (!f) return;
    const details = '<dl class="wf-facts wf-dialog-facts">' + rowCell('Approval',f.approval_status) + rowCell('Review hold',f.hold_reason) + rowCell('Customer', f.lead_name || lookup(ctx, f
      .lead_id)?.name) + rowCell('Due', fullDate(f.due_at)) + rowCell('Status', f.status) + rowCell('Channel',
      f.channel) + rowCell('Delivery status', f.delivery_status) + rowCell('Purpose', jobDescription(f)) + '</dl>' + (f.body ?
      '<div class="wf-description"><h3>Message</h3><p>' + esc(f.body) + '</p></div>' : '') + (f.error ?
      warning(f.error) : '');
    if(S().user.role!=='sales' && f.delivery_status==='unknown'){
      return openDialog('Reconcile uncertain delivery',details+field('Verified provider outcome',select('outcome',[['','Choose outcome'],['delivered','Provider confirms delivery'],['not_sent','Provider confirms message was not sent']],'','required'))+
        field('Evidence and audit reason',area('reason','')),async(data,dlg)=>{
          if(!data.get('reason').trim()) throw Error('Record how the delivery outcome was verified.');
          await api('/api/followups/'+id+'/reconcile',{method:'POST',body:Object.fromEntries(data)});
          dlg.close();S().toast('Delivery reconciled');await reload(ctx);
        },'Record reconciliation');
    }
    if (!['pending', 'processing'].includes(f.status) || !canEdit(lookup(ctx, f.lead_id))) {
      detailsDialog('Follow-up details', details);
      return;
    }
    const dialog = openDialog('Follow-up details', details, async (_data, dlg) => {
      await api('/api/followups/' + id + '/cancel', {
        method: 'POST',
        body: {}
      });
      dlg.close();
      S().toast('Follow-up cancelled');
      await reload(ctx);
    }, 'Cancel scheduled follow-up');
    dialog.querySelector('.wf-dialog-foot [data-dismiss]').textContent = 'Close';
    if(S().user.role!=='sales' && f.approval_status==='pending'){
      const approve=document.createElement('button'); approve.type='button';approve.dataset.approve='';approve.className='wf-btn';approve.textContent='Approve dispatch';
      dialog.querySelector('.wf-dialog-foot').prepend(approve);
      approve.onclick=async()=>{approve.disabled=true;try{await api('/api/followups/'+id+'/approve',{method:'POST',body:{}});dialog.close();S().toast('Dispatch approved');await reload(ctx);}catch(err){dialog.querySelector('[data-form-error]').innerHTML=warning(err.message);}finally{approve.disabled=false;}};
    }
  }

  function messageForm(ctx, reply) {
    const l = ctx.record.lead;
    const control = field(reply ? 'Customer reply' : 'Activity note',
      '<textarea name="text" rows="5" required maxlength="4000" placeholder="' + (reply ?
        'Enter the message received from the customer' : 'What happened with this account?') + '"></textarea>',
      true);
    const associated=select('proposal_id',[['','Unspecified'],['general','General conversation'],...ctx.record.proposals.filter(p=>p.status==='Awaiting response').map(p=>[p.id,p.title])],'');
    openDialog(reply ? 'Log customer reply' : 'Add activity note', control + (reply?field('Related proposal (if known)',associated):'') + (reply ?
        '<p class="wf-form-note">Relevant outreach stops when a customer replies. Ambiguous proposal replies are held for review.</p>' : ''),
      async (data, dlg) => {
        const text = String(data.get('text')).trim();
        if (!text) throw Error('Enter a message before saving.');
        await api('/api/leads/' + l.id + (reply ? '/messages' : '/activities'), {
          method: 'POST',
          body: reply ? {text,...(data.get('proposal_id')==='general'?{context:'general'}:data.get('proposal_id')?{proposal_id:Number(data.get('proposal_id'))}:{})} : {
            detail: text
          }
        });
        dlg.close();
        S().toast(reply ? 'Customer reply logged' : 'Activity note added');
        await reload(ctx);
      }, reply ? 'Log reply' : 'Save note');
  }
  function associateReply(ctx,id) {
    const choices=[['','Select the context'],['general','General conversation'],...ctx.record.proposals.filter(p=>p.status!=='Superseded').map(p=>[p.id,p.title])];
    openDialog('Associate customer reply',field('Message relates to',select('context',choices,'','required')),async(data,dlg)=>{
      const value=data.get('context');
      await api('/api/leads/'+ctx.record.lead.id+'/messages/'+id+'/associate',{method:'POST',body:value==='general'?{context:'general'}:{proposal_id:Number(value)}});
      dlg.close();S().toast('Reply context saved');await reload(ctx);
    },'Associate reply');
  }

  function manualReply(ctx, useDraft=false) {
    const mode=S().preferences.mode;
    const requestKey=crypto.getRandomValues(new Uint32Array(4)).join('-');
    openDialog(mode==='live'?'Review WhatsApp reply':'Compose local outbox reply',field('Message to '+ctx.record.lead.name,area('text',useDraft ? ctx.draft : ''))+
      '<p class="wf-form-note">'+(mode==='live'?'This reply is intended for live WhatsApp delivery.':'This reply will be recorded in the local outbox.')+'</p>',
      async(data,dlg)=>{
        const text=data.get('text').trim();if(!text)throw Error('Enter the customer reply.');
        await api('/api/leads/'+ctx.record.lead.id+'/reply',{method:'POST',body:{text,request_key:requestKey,language:ctx.node.querySelector('[name=language]')?.value || 'en'}});
        dlg.close();S().toast('Reply queued');await reload(ctx);
      },mode==='live'?'Queue live reply':'Queue in local outbox');
  }
  async function insights(ctx, button) {
    const out = ctx.node.querySelector('[data-insights]');
    button.disabled = true;
    button.textContent = 'Generating…';
    try {
      const info = await api('/api/leads/' + ctx.record.lead.id + '/insights?language='+encodeURIComponent(ctx.node.querySelector('[name=language]').value));
      if (!out.isConnected) return;
      ctx.draft=info.suggested_response || info.draft || '';
      out.innerHTML = '<dl class="wf-insight-list">'+rowCell('Uncertainty',info.uncertainty==='uncertain'? 'Review recommended':'No uncertainty flagged')+rowCell('Objection',info.objection) + rowCell('Conversation summary', info.summary) + rowCell(
          'Customer intent', info.intent) + rowCell('Suggested next action', info.next_action) + rowCell(
          'Follow-up draft', ctx.draft) + '</dl>' + (info.requires_human ? badge('Needs human review',
          'high') : '') + '<small class="wf-source">' + esc(info.source || 'Communication assistant') +
        '</small>';
      if(ctx.draft && eligibleForFollowup(ctx.record.lead) && ctx.messageMeta.service_window_open) out.insertAdjacentHTML('beforeend',btn('draft-reply','Review draft reply','mail','wf-compact'));
    } catch (err) {
      out.innerHTML = warning(errorMsg(err));
    } finally {
      button.disabled = false;
      button.textContent = 'Refresh insights';
    }
  }
  async function load(ctx) {
    const {
      view,
      params
    } = ctx;
    if (view === 'leads' && params.id) {
      const id = Number(params.id);
      if (!Number.isInteger(id) || id <= 0) throw Error('Invalid customer ID.');
      const [record, reps, tabData] = await Promise.all([
        api('/api/leads/' + id), api('/api/users'),
        ctx.tab === 'Follow-ups' ? api('/api/followups?lead_id=' + id) : ctx.tab === 'Conversation' ? api(
          '/api/leads/' + id + '/messages') : Promise.resolve({
          items: []
        })
      ]);
      if (!validContext(ctx)) return;
      ctx.record = record;
      ctx.users = reps.users;
      ctx.followups = ctx.tab === 'Follow-ups' ? tabData.items : [];
      ctx.messages = ctx.tab === 'Conversation' ? tabData.items : [];
      ctx.messageMeta=tabData;
      showCustomer(ctx);
    } else {
      const [result, reps, extras] = await Promise.all([api('/api/leads'), api('/api/users'), view ===
        'proposals' ? api('/api/proposals') : view === 'followups' ? api('/api/followups') : Promise
        .resolve({})
      ]);
      if (!validContext(ctx)) return;
      ctx.leads = result.leads;
      ctx.users = reps.users;
      ctx.proposals = extras.proposals;
      ctx.followups = extras.items;
      ({
        leads: showLeads,
        pipeline: showPipeline,
        proposals: showProposals,
        followups: showFollowups
      } [view])(ctx);
    }
  }
  async function reload(ctx) {
    if (!validContext(ctx)) return;
    const version = (ctx.version || 0) + 1;
    ctx.version = version;
    try {
      await load(ctx);
    } catch (err) {
      if (validContext(ctx) && version === ctx.version) ctx.node.innerHTML = warning(errorMsg(err)) + btn(
        'reload', 'Try again', 'clock');
    }
  }
  async function act(ctx, button) {
    const action = button.dataset.action,
      id = Number(button.dataset.id);
    if (action === 'customer') return go('leads', {
      id
    });
    if (action === 'all-leads') return go('leads');
    if (action === 'reload') return reload(ctx);
    if (action === 'new' || action === 'edit') return leadForm(ctx, action === 'edit' ? ctx.record.lead :
    null);
    if (action === 'import') return importForm(ctx);
    if (action === 'tab') {
      const next = button.dataset.tab;
      if (ctx.tab === next) return;
      return go('leads', {
        id: ctx.record.lead.id,
        tab: next
      });
    }
    if (action === 'contact') return contactForm(ctx);
    if (action === 'proposal') return proposalForm(ctx);
    if (action === 'proposal-detail') return proposalDetail(ctx, id);
    if (action === 'schedule') return scheduleForm(ctx);
    if (action === 'follow-detail') return followDetail(ctx, id);
    if (action === 'note' || action === 'reply') return messageForm(ctx, action === 'reply');
    if(action==='associate') return associateReply(ctx,id);
    if(action==='draft-reply' || action==='manual-reply') return manualReply(ctx,action==='draft-reply');
    if (action === 'insights') return insights(ctx, button);
  }
  async function render(view, params = {}) {
    closeDialog();
    const host = document.getElementById('view');
    const node = document.createElement('div');
    node.className = 'wf wf-workspace';
    host.replaceChildren(node);
    const ctx = {
      node,
      view,
      params,
      tab: ['Overview', 'Proposals', 'Follow-ups', 'Conversation'].includes(params.tab) ? params.tab :
        'Overview'
    };
    active = ctx;
    node.innerHTML = '<div class="wf-loading" role="status">Loading workspace…</div>';
    node.addEventListener('click', async event => {
      const button = event.target.closest('[data-action]');
      if (!button || !node.contains(button)) return;
      try {
        await act(ctx, button);
      } catch (err) {
        S().toast(errorMsg(err));
      }
    });
    await reload(ctx);
    if (!validContext(ctx) || !ctx.leads) return;
    if (params.action === 'new') leadForm(ctx);
    if (params.action === 'import') importForm(ctx);
  }
  window.Workflows = {
    render
  };
})();
