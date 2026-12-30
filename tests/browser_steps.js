/* Loaded only by browser_smoke.py on the temporary localhost test server. */
(async () => {
  'use strict';
  const checks = [];
  const viewport = [innerWidth, innerHeight];
  const find = selector => document.querySelector(selector);
  const content = () => document.querySelector('#view')?.innerText ?? '';
  const waitFor = async (predicate, description) => {
    const deadline = Date.now() + 8000;
    while (Date.now() < deadline) {
      if (predicate()) return;
      await new Promise(resolve => setTimeout(resolve, 25));
    }
    throw Error('Timed out waiting for ' + description + '.\n' + document.body.innerText.slice(-1600));
  };
  async function visible(selector) {
    await waitFor(() => find(selector), selector);
    return find(selector);
  }
  async function click(selector) {
    const button = await visible(selector);
    const menu = find('.mobile-menu');
    if (button.closest('.sidebar') && menu?.offsetWidth && menu.getAttribute('aria-expanded') !== 'true') {
      menu.click();
      await waitFor(() => menu.getAttribute('aria-expanded') === 'true', 'mobile navigation');
    }
    if (document.documentElement.scrollWidth > window.innerWidth + 1) {
      const outside = Array.from(document.querySelectorAll('body *')).filter(element => {
        const box = element.getBoundingClientRect();
        return box.width > 0 && box.right > window.innerWidth + 1;
      }).slice(0, 10).map(element => element.tagName + '.' + element.className);
      throw Error('Horizontal page overflow on ' + location.hash + ': ' +
        document.documentElement.scrollWidth + 'px at ' + window.innerWidth + 'px viewport (' + outside.join(', ') + ').');
    }
    button.scrollIntoView({block: 'nearest', inline: 'nearest'});
    button.click();
  }
  async function tab(label) {
    await click('[data-action="tab"][data-tab="' + label + '"]');
    await visible('[data-action="tab"][data-tab="' + label + '"][aria-pressed=true]');
  }
  function fill(name, value) {
    const control = find('dialog[open] [name="' + name + '"]');
    if (!control) throw Error('Missing form field ' + name);
    control.value = value;
    control.dispatchEvent(new Event('input', {bubbles: true}));
    control.dispatchEvent(new Event('change', {bubbles: true}));
  }
  function save() {
    const form = find('dialog[open] form');
    if (!form.reportValidity()) throw Error('The dialog form is invalid.');
    form.requestSubmit();
  }
  async function closed() {
    await waitFor(() => !find('dialog[open]'), 'saved dialog to close');
  }
  try {
    const login = await visible('#login');
    login.elements.email.value = 'browser@example.invalid';
    login.elements.password.value = 'isolated-test-password';
    login.requestSubmit();
    await visible('[data-nav=dashboard][aria-current=page]');
    await waitFor(() => content().includes('Pipeline') || content().includes('pipeline'), 'management dashboard');
    checks.push('Staff sign-in and management dashboard at ' + innerWidth + ' x ' + innerHeight + ' CSS pixels');
    await click('[data-nav=leads]');
    await click('[data-action=new]');
    fill('name', 'Browser Representative');
    fill('email', 'smoke@example.invalid');
    fill('phone', '+12025550100');
    fill('company', 'Smoke Textile Mill');
    fill('capacity_kw', '200');
    find('dialog [name=wa_opt_in]').checked = true;
    fill('consent_source', 'Fictional test consent');
    save();
    await waitFor(() => find('.wf-record-identity h1')?.textContent === 'Browser Representative', 'new lead detail');
    const record = (await window.Sky.api('/api/leads')).leads[0];
    if (record.category !== 'Industrial' || record.priority !== 'High') throw Error('Unexpected lead classification.');
    checks.push('Lead creation, consent, classification, score and detail navigation');

    await tab('Proposals');
    await click('[data-action=proposal]');
    fill('title', 'Textile rooftop');
    fill('amount', '1000000');
    fill('interval', '2');
    save();
    await closed();
    await waitFor(() => content().includes('Textile rooftop'), 'recorded proposal');
    checks.push('Proposal recorded with two-day follow-up');

    await click('[data-action=proposal-detail]');
    fill('status', 'Responded');
    save();
    await closed();
    await tab('Follow-ups');
    await waitFor(() => content().includes('cancelled'), 'automatic cancellation after proposal response');
    await click('[data-action=schedule]');
    await visible('dialog[open] [name=interval]');
    fill('interval', '1');
    save();
    await closed();
    await waitFor(() => content().includes('pending'), 'scheduled general follow-up');
    checks.push('Proposal response cancellation and independent general follow-up');

    await tab('Conversation');
    await click('[data-action=reply]');
    fill('text', 'I am interested. Please ask an engineer to call.');
    save();
    await closed();
    await waitFor(() => content().includes('ask an engineer'), 'inbound conversation history');
    await click('[data-action=insights]');
    await visible('.wf-insight-list');
    const queue = (await window.Sky.api('/api/followups')).items;
    if (queue.some(job => job.status === 'pending')) throw Error('Outreach still pending after a customer reply.');
    checks.push('Customer reply, outreach cancellation, communication assistant');

    await tab('Overview');
    await click('[data-action=note]');
    fill('text', 'Site visit next week');
    save();
    await closed();
    await waitFor(() => content().includes('Site visit next week'), 'saved activity note');
    await click('[data-action=edit]');
    fill('priority_override', 'Low');
    save();
    await waitFor(() => /reason/i.test(find('dialog [data-form-error]')?.innerText), 'required override reason');
    fill('override_reason', 'Awaiting a site survey');
    save();
    await closed();
    await waitFor(() => find('.wf-strip-right .wf-badge')?.textContent === 'Low', 'manager priority override');
    await click('[data-action=all-leads]');
    await click('[data-action=import]');
    const file = new File([
      'name,email,category\r\nImported Lead,imported@example.invalid,Commercial\r\n',
      'Repeat,smoke@example.invalid,Residential\r\nMissing Contact,,Commercial\r\n'
    ], 'test.csv', {type: 'text/csv'});
    const upload = new DataTransfer();
    upload.items.add(file);
    find('dialog input[type=file]').files = upload.files;
    save();
    await visible('.wf-import-preview');
    if ((await window.Sky.api('/api/leads')).leads.length !== 1) throw Error('Preview committed records.');
    save();
    await visible('.wf-import-counts');
    const stats = [...document.querySelectorAll('.wf-import-counts b')].map(n => n.textContent).join('/');
    if (stats !== '1/1/1') throw Error('Unexpected imported/duplicate/invalid counts: ' + stats);
    await click('.wf-dialog-foot [data-dismiss]');
    const search = await visible('.wf-toolbar input[type=search]');
    search.value = 'Imported';
    search.dispatchEvent(new Event('input', {bubbles: true}));
    if (document.querySelectorAll('.wf-table tbody tr').length !== 1) throw Error('Search did not filter the directory.');
    checks.push('Activity note, priority override, CSV import outcomes, directory search');

    await click('[data-nav=pipeline]');
    await waitFor(() => document.querySelectorAll('.wf-lane').length === 7, 'all pipeline stages');
    await click('[data-nav=proposals]');
    await waitFor(() => content().includes('Textile rooftop'), 'proposal register');
    await click('[data-nav=followups]');
    await waitFor(() => document.querySelectorAll('.wf-table tbody tr').length === 2, 'follow-up queue');
    await click('#notices');
    await click('[data-notice]');
    await waitFor(() => find('[data-tab=Conversation][aria-pressed=true]'), 'notification deep link');
    await click('[data-nav=team]');
    await visible('#add-staff');
    await click('[data-nav=activity]');
    await waitFor(() => content().includes('lead.created'), 'audit log');
    await click('[data-nav=imports]');
    const rejected = await visible('a[href*="rejected.csv"]');
    const rejectedFile = await fetch(rejected.href);
    const rejectedRows = await rejectedFile.text();
    if (!rejectedFile.ok || !rejectedRows.includes('Repeat') || !rejectedRows.includes('Missing Contact')) throw Error('Missing rejected rows.');
    checks.push('Import history and download of rejected rows');

    await click('[data-nav=settings]');
    const settings = await visible('[data-settings]');
    settings.elements.approval_required.checked = true;
    settings.elements.reason.value = 'Browser workflow approval test';
    if (!settings.reportValidity()) throw Error('The settings form has invalid defaults.');
    settings.requestSubmit();
    await waitFor(() => !settings.isConnected, 'policy update');
    if (!find('[data-settings]').elements.approval_required.checked) throw Error('Approval policy did not persist.');
    checks.push('Management settings, delivery health and approval policy');

    await click('[data-nav=reports]');
    const filters = await visible('[data-filters]');
    filters.elements.metric.value = 'proposals';
    filters.elements.basis.value = 'proposal';
    filters.requestSubmit();
    const report = await visible('a[href*="metric=proposals"][href*="format=xlsx"]');
    const sheet = await fetch(report.href);
    if (!sheet.ok || (await sheet.blob()).size < 1000) throw Error('Failed XLSX report export.');
    await click('[data-record="' + record.id + '"]');
    await waitFor(() => find('.wf-record-identity h1')?.textContent === record.name, 'report drill-down');
    checks.push('Proposal report, filters, XLSX export and customer drill-down');

    await tab('Proposals');
    await click('[data-action=proposal-detail]');
    await click('dialog [data-revision]');
    fill('title', 'Textile revision B');
    const pdf = new DataTransfer();
    pdf.items.add(new File([await (await fetch('/__qa/proposal.pdf')).blob()], 'offer.pdf', {type:'application/pdf'}));
    find('dialog input[type=file]').files = pdf.files;
    save();
    await closed();
    await waitFor(() => content().includes('Textile revision B'), 'revised proposal');
    const proposals = (await window.Sky.api('/api/proposals')).proposals;
    const old = proposals.find(p => p.version === 1);
    const revision = proposals.find(p => p.version === 2);
    if (old?.status !== 'Superseded' || !revision?.has_pdf || revision.number === old.number) throw Error('Incorrect proposal revision.');
    await click('[data-action=proposal-detail][data-id="' + revision.id + '"]');
    const pdfLink = await visible('dialog a[href*="download=1"]');
    const documentFile = await fetch(pdfLink.href);
    if (!documentFile.ok || !documentFile.headers.get('Content-Type').includes('application/pdf')) throw Error('Missing PDF attachment.');
    await click('dialog .wf-dialog-foot [data-dismiss]');
    checks.push('Proposal revision, superseded history and authenticated PDF download');

    await tab('Follow-ups');
    const reminder = (await window.Sky.api('/api/followups')).items.find(f => f.proposal_id === revision.id);
    if (reminder?.approval_status !== 'pending') throw Error('Approval was not required.');
    await click('[data-action=follow-detail][data-id="' + reminder.id + '"]');
    await click('dialog [data-approve]');
    await closed();
    const approved = (await window.Sky.api('/api/followups')).items.find(f => f.id === reminder.id);
    if (approved.approval_status !== 'approved') throw Error('Approval did not persist.');
    checks.push('Manager approval of a proposal reminder');

    await click('[data-nav=assistant]');
    await click('[data-list] [data-id="' + record.id + '"]');
    await visible('[data-action=draft-reply]');
    await click('[data-action=reply]');
    fill('text', 'Please call about installation dates, independently of the new proposal.');
    fill('proposal_id', 'general');
    save();
    await closed();
    await waitFor(() => content().includes('installation dates'), 'independent general reply');
    const related = (await window.Sky.api('/api/proposals')).proposals.find(p => p.id === revision.id);
    if (related.status !== 'Awaiting response') throw Error('A general reply changed the proposal.');
    const language = find('[name=language]');
    language.value = 'roman-ur';
    const originalDraft = find('.wf-insight-list');
    await click('[data-action=insights]');
    await waitFor(() => find('.wf-insight-list') && !originalDraft?.isConnected, 'Roman Urdu draft');
    await click('[data-action=draft-reply]');
    if (!find('dialog [name=text]').value.trim()) throw Error('Assistant did not provide an editable draft.');
    fill('text', 'Our engineer will call after confirming availability.');
    save();
    await closed();
    const queued = (await window.Sky.api('/api/followups')).items.find(f => f.job_kind === 'reply');
    if (queued?.approval_status !== 'pending' || queued.channel !== 'outbox') throw Error('Draft was not queued for local approval.');
    await click('[data-action=reply]');
    fill('text', 'STOP');
    save();
    await closed();
    await waitFor(() => content().includes('STOP'), 'opt-out response');
    const afterStop = (await window.Sky.api('/api/followups')).items;
    if (afterStop.some(f => f.status === 'pending')) throw Error('Opt-out left messages pending.');
    checks.push('Assistant draft, language choice, human edit, local queue and opt-out cancellation');

    await click('[data-nav=leads]');
    await click('[data-action=new]');
    fill('name', 'Unclassified Prospect');
    fill('email', 'review@example.invalid');
    save();
    await closed();
    await waitFor(() => find('.wf-record-identity h1')?.textContent === 'Unclassified Prospect', 'unclassified lead');
    await click('[data-nav=review]');
    await click('[data-list] [data-id]');
    await click('[data-action=edit]');
    fill('category','Residential');
    fill('override_reason','Confirmed household use on the call');
    save();
    await closed();
    const reviewed = (await window.Sky.api('/api/leads')).leads.find(l => l.email === 'review@example.invalid');
    if (reviewed.category !== 'Residential' || reviewed.category_source === 'automatic') throw Error('Classification review did not persist.');
    await click('[data-action=contact]');
    save();
    await closed();
    await waitFor(() => !find('[data-action=contact]'), 'first contact');
    const outcome = await window.Sky.api('/api/leads/' + reviewed.id);
    if (!outcome.lead.initial_contact_at || outcome.lead.status !== 'Contacted') throw Error('First contact was not recorded.');
    if ((await window.Sky.api('/api/followups?lead_id=' + reviewed.id)).items.length) throw Error('Outreach scheduled without consent.');
    checks.push('Classification review, manual evidence, first contact and consent restrictions');

    const stage = await visible('[data-stage]');
    stage.value = 'Lost';
    stage.dispatchEvent(new Event('change'));
    fill('lost_reason', 'Budget postponed');
    save();
    await closed();
    await waitFor(() => find('[data-stage]')?.value === 'Lost', 'closed opportunity');
    const reopen = find('[data-stage]');
    reopen.value = 'Negotiation';
    reopen.dispatchEvent(new Event('change'));
    fill('reopen_reason', 'Customer approved an updated budget');
    save();
    await closed();
    await waitFor(() => find('[data-stage]')?.value === 'Negotiation', 'reopened opportunity');
    checks.push('Lost reason and audited opportunity reopening');

    await click('[data-nav=dashboard]');
    await click('.detail-line[data-metric=age]');
    const ageReport = await visible('[data-filters]');
    if (ageReport.elements.age_bucket.value !== '0–7 days' || !find('[data-record]')) throw Error('Age drill-down dropped its band.');
    await click('[data-nav=dashboard]');
    const month = (await visible('[data-month]')).dataset.month;
    await click('[data-month]');
    const monthly = await visible('[data-filters]');
    if (monthly.elements.metric.value !== 'monthly' || monthly.elements.month.value !== month) throw Error('Sales month was dropped.');
    checks.push('Dashboard age and monthly sales drill-downs retain their filters');
    await click('#signout');
    await visible('#login');
    checks.push('Pipeline, proposal register, queue, notification, team, audit log and sign-out');
    await fetch('/__qa/result', {method: 'POST', body: JSON.stringify({viewport, checks})});
  } catch (error) {
    await fetch('/__qa/result', {method: 'POST', body: JSON.stringify({viewport, checks, error: String(error)})});
  }
})();
