(() => {
  'use strict';
  const sky = () => window.Sky;
  const esc = value => sky().escape(value);
  const api = (url, options) => sky().api(url, options);
  const zone = () => sky()?.preferences?.timezone || 'Asia/Karachi';
  const dateParts = (date, timeZone) => {
    const fields = new Intl.DateTimeFormat('en-GB', {timeZone, hourCycle:'h23', year:'numeric', month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit'}).formatToParts(date);
    return Object.fromEntries(fields.map(p => [p.type,p.value]));
  };
  const wallTime = (date, timeZone = zone()) => {
    const p = dateParts(date,timeZone);
    return p.year+'-'+p.month+'-'+p.day+'T'+p.hour+':'+p.minute;
  };
  function utcInput(value) {
    if (!value) throw Error('Enter a date and time.');
    const target = Date.parse(value + ':00Z');
    if (!Number.isFinite(target)) throw Error('Enter a valid date and time.');
    // Try both offsets around a transition. Reject missing or repeated wall-clock times.
    const offsets = new Set([-86400000, 0, 86400000].map(delta => {
      const instant = new Date(target + delta);
      return Date.parse(wallTime(instant) + ':00Z') - instant.valueOf();
    }));
    const instants = [...offsets].map(offset => new Date(target-offset)).filter(d => wallTime(d) === value);
    if(instants.length !== 1) throw Error('This time is skipped or repeated in '+zone()+'. Select a different time.');
    return instants[0].toISOString();
  }
  const format = value => {
    if(!value) return '—';
    const date = new Date(/^\d{4}-\d\d-\d\d[ T]\d\d:\d\d(:\d\d)?$/.test(String(value)) ? String(value).replace(' ','T')+'Z' : value);
    if(!Number.isFinite(date.valueOf())) return '—';
    return new Intl.DateTimeFormat(undefined, {timeZone:zone(),dateStyle:'medium',timeStyle:'short'}).format(date);
  };
  window.BusinessTime = {format, input:wallTime, utc:utcInput, zone};
  const groups = ['Industrial','Commercial','Residential','Small business'];
  const statuses = ['New Lead','Contacted','Proposal Sent','Follow-up','Negotiation','Won','Lost'];
  const opt = (options,current) => options.map(entry => {
    const [value,label] = Array.isArray(entry)?entry:[entry,entry];
    return '<option value="'+esc(value)+'" '+(String(value)===String(current)?'selected':'')+'>'+esc(label)+'</option>';
  }).join('');
  const field = (label,html) => '<label class="wf-field"><span>'+esc(label)+'</span>'+html+'</label>';
  const inp = (key,val,type='text',attrs='') => '<input name="'+esc(key)+'" type="'+type+'" value="'+esc(val ?? '')+'" '+attrs+'>';
  const sel = (key,options,val) => '<select name="'+esc(key)+'">'+opt(options,val)+'</select>';
  const bool = (key,label,val) => '<label class="wf-checkbox"><input type="checkbox" name="'+key+'" '+(val?'checked':'')+'>'+esc(label)+'</label>';
  const heading = (name,detail) => '<div class="wf-head"><div><h1>'+esc(name)+'</h1><p>'+esc(detail)+'</p></div></div>';
  const section = (name,body) => '<section class="wf-card"><div class="wf-panel-head"><h2>'+esc(name)+'</h2></div><div class="mg-section">'+body+'</div></section>';
  const table = (headers,rows) => '<div class="wf-scroll"><table class="wf-table"><thead><tr>'+headers.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.join('')+'</tbody></table></div>';
  const titles = {category:'Customer category',capacity:'System capacity',value:'Project value',consumption:'Electricity consumption',requirements:'Opportunity requirements'};
  function settingsForm(s,admin) {
    const timing = bool('automation_enabled','Enable automated outreach',s.automation_enabled) + bool('approval_required','Require management approval before dispatch',s.approval_required) + bool('ai_enabled','Enable AI communication assistance',s.ai_enabled) +
      field('General follow-up delay (days)',inp('general_days',s.general_days,'number','min="1" max="365" required')) + field('Proposal follow-up delay (days)',inp('proposal_days',s.proposal_days,'number','min="1" max="365" required')) +
      field('Maximum reminders per context',inp('max_reminders',s.max_reminders,'number','min="1" required')) + field('Reminder sequence (days, comma separated)',inp('sequence_days',(s.sequence_days||[]).join(', '))) +
      field('Working hours start',inp('opens',s.opens,'time','required')) + field('Working hours end',inp('closes',s.closes,'text','required maxlength="5" placeholder="18:00 or 24:00"')) + field('Business time zone',inp('timezone',s.timezone,'text','required')) +
      '<fieldset class="mg-days"><legend>Working days</legend>'+['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map((d,i)=>bool('day_'+i,d,s.working_days.includes(i))).join('')+'</fieldset>';
    const templates = field('Approved general WhatsApp template',inp('template_general',s.template_general)) + field('Approved proposal WhatsApp template',inp('template_proposal',s.template_proposal));
    let adminSections='';
    if(admin) {
      const weights = Object.entries(titles).map(([k,text])=>field(text+' multiplier',inp('weight_'+k,s.scoring_weights[k],'number','min="0" max="10" step="0.01" required'))).join('');
      const rules = groups.map((name,i)=>{
        const r=s.classification_rules[name];
        return '<details class="mg-rule"><summary>'+esc(name)+'</summary><div class="wf-form-grid">'+field('Keywords (comma separated)',inp('keywords_'+i,r.keywords.join(', '))) + field('Minimum capacity (kW)',inp('kw_'+i,r.min_kw,'number','min="0" step="any" required')) + field('Minimum consumption (kWh)',inp('kwh_'+i,r.min_kwh,'number','min="0" step="any" required')) + field('Minimum project value (PKR)',inp('value_'+i,r.min_value,'number','min="0" step="any" required')) +'</div></details>';
      }).join('');
      adminSections=section('Sales access and pipeline', '<div class="wf-form-grid">'+bool('sales_shared_read','Allow representatives to read company-wide opportunities',s.sales_shared_read)+field('Stage transition policy',sel('stage_transition_mode',[['flexible','Flexible'],['sequential','Sequential']],s.stage_transition_mode))+'</div>')+
        section('Lead ranking','<div class="wf-form-grid">'+field('Ranking mode',sel('ranking_mode',[['strict','Strict business category ranking'],['opportunity','Opportunity score ranking'],['manual','Authorized manual override ranking']],s.ranking_mode)) +field('High priority score threshold',inp('high',s.priority_thresholds.high,'number','min="1" max="100" required')) + field('Medium priority score threshold',inp('medium',s.priority_thresholds.medium,'number','min="0" max="99" required')) +weights+'</div>')+
        section('Classification rules','<p class="wf-form-note">Zero disables a numeric threshold. Confidence describes matched business rules.</p>'+rules);
    }
    return '<form class="mg-stack" data-settings>'+section('Automation and working hours','<div class="wf-form-grid">'+timing+'</div>')+section('Approved templates','<div class="wf-form-grid">'+templates+'</div>')+adminSections+section('Save policy changes',field('Audit reason',inp('reason','','text','required minlength="3" maxlength="500"'))+'<div class="mg-footer"><span class="mg-error" role="alert"></span><button type="submit" class="wf-btn wf-primary">Save settings</button></div>')+'</form>';
  }
  function currentSettings(form,s,admin) {
    const data = new FormData(form), payload = {};
    for(const k of ['automation_enabled','approval_required','ai_enabled']) payload[k]=data.has(k);
    for(const k of ['general_days','proposal_days','max_reminders']) payload[k]=Number(data.get(k));
    for(const k of ['opens','closes','timezone','template_general','template_proposal']) payload[k]=String(data.get(k) || '').trim();
    const parts=String(data.get('sequence_days') || '').trim();
    payload.sequence_days=parts ? parts.split(',').map(x=>{if(!/^\d+$/.test(x.trim())) throw Error('Use whole days separated by commas for the reminder sequence.'); return Number(x.trim());}) : [];
    payload.working_days=[0,1,2,3,4,5,6].filter(i=>data.has('day_'+i));
    if(admin) {
      payload.sales_shared_read=data.has('sales_shared_read'); payload.stage_transition_mode=data.get('stage_transition_mode'); payload.ranking_mode=data.get('ranking_mode');
      payload.priority_thresholds={medium:Number(data.get('medium')),high:Number(data.get('high'))};
      payload.scoring_weights=Object.fromEntries(Object.keys(titles).map(k=>[k,Number(data.get('weight_'+k))]));
      payload.classification_rules=Object.fromEntries(groups.map((g,i)=>[g,{keywords:data.get('keywords_'+i).split(',').map(k=>k.trim()).filter(Boolean),min_kw:Number(data.get('kw_'+i)),min_kwh:Number(data.get('kwh_'+i)),min_value:Number(data.get('value_'+i))}]));
    }
    return Object.fromEntries(Object.entries(payload).filter(([key,value])=>JSON.stringify(value)!==JSON.stringify(s[key])));
  }
  async function settings(node) {
    const result=await api('/api/settings');
    if(!node.isConnected) return;
    const s=result.settings, admin=sky().user.role==='admin';
    const integration=result.integration || {}, health=result.worker || {};
    const facts = Object.entries(integration.mode==='live' ? integration.checks || {} : {}).map(([key,ok])=>'<li>'+esc(key.replaceAll('_',' '))+' <strong>'+(ok?'Configured':'Missing')+'</strong></li>').join('');
    const workerInfo = [
      ['Delivery mode', integration.mode || 'Unknown'],
      ['Worker status', health.healthy ? 'Healthy' : 'No recent heartbeat'],
      ['Last poll', format(health.last_poll_at)],
      ['Due now', health.due], ['Processing', health.processing], ['Awaiting approval', health.awaiting_approval],
      ['Review holds', health.review_holds], ['Uncertain delivery', health.unknown],
      ['Oldest overdue job', health.queue_age_seconds ? health.queue_age_seconds + ' seconds' : 'None']
    ].map(([label,value]) => '<div><span>'+esc(label)+'</span><strong>'+esc(value ?? '—')+'</strong></div>').join('');
    node.innerHTML=heading('Settings','Manage automation policies, integration status, and sales rules.')+
      section('Delivery and worker health','<div class="mg-health">'+workerInfo+'</div>'+(facts?'<ul class="mg-checks">'+facts+'</ul>':''))+settingsForm(s,admin);
    const form=node.querySelector('[data-settings]');
    form.onsubmit=async e=>{
      e.preventDefault();
      const error=form.querySelector('[role=alert]'), button=form.querySelector('[type=submit]');
      button.disabled=true;error.textContent='';
      try {
        const changed=currentSettings(form,s,admin);
        if(!Object.keys(changed).length) throw Error('Change at least one setting.');
        await api('/api/settings',{method:'PATCH',body:{settings:changed,reason:form.elements.reason.value}});
        sky().preferences=await api('/api/preferences');sky().toast('Settings saved');await settings(node);
      } catch(err){error.textContent=err.message;} finally {button.disabled=false;}
    };
  }
  const metrics = {
    total:['All leads','Every lead matching the selected cohort.'],high:['High-priority leads','Leads whose effective priority is High.'],
    open:['Open opportunities','Leads in an active sales stage.'],pipeline_value:['Estimated pipeline value','Estimated value of open opportunities, in PKR.'],
    total_value:['Estimated project value','Estimated project value across the filtered leads, in PKR.'],confirmed_value:['Confirmed won value','Confirmed value of won opportunities, in PKR.'],
    won:['Won opportunities','Leads currently in the Won stage.'],lost:['Lost opportunities','Leads currently in the Lost stage.'],conversion:['Conversion rate','Won opportunities divided by all leads in the cohort.'],
    proposals:['Sent proposals','Proposal records for the cohort, including revisions.'],awaiting:['Awaiting proposal response','Proposals awaiting a customer response.'],
    pending:['Pending follow-ups','Scheduled follow-ups with pending status.'],upcoming:['Upcoming follow-ups','Pending follow-ups whose due time is in the future.'],overdue:['Overdue follow-ups','Pending follow-ups whose due time has passed.'],
    completed:['Completed follow-ups','Completed jobs, including local outbox simulation.'],failed:['Failed follow-ups','Follow-up jobs with failed status.'],
    monthly:['Monthly sales','Won deals grouped by close month.'],
    age:['Open lead aging','Age of an open opportunity, measured from its creation.'],response:['Response time','Time between outbound communication and a customer response.']
  };
  async function reports(node,params) {
    const q = Object.fromEntries(Object.entries(params).filter(([k,v])=>['metric','basis','category','priority','status','from','to','owner_id','age_bucket','month'].includes(k) && v));
    if(!Object.hasOwn(metrics,q.metric)) q.metric='total';
    if(q.metric!=='age') delete q.age_bucket;
    if(q.metric!=='monthly') delete q.month;
    const limit=100;
    const offset=Number.isSafeInteger(Number(params.offset)) && Number(params.offset)>0 ? Number(params.offset) : 0;
    const [records,users] = await Promise.all([api('/api/reports/records?'+new URLSearchParams({...q,offset,limit})),api('/api/users')]);
    if(!node.isConnected) return;
    const formControl = '<div class="mg-report-fields">'+field('Metric',sel('metric',Object.entries(metrics).map(([k,v])=>[k,v[0]]),q.metric))+field('Date basis',sel('basis',[['lead','Lead created'],['proposal','Proposal sent'],['closure','Deal closed']],q.basis||'lead'))+field('From',inp('from',q.from,'date'))+field('Through',inp('to',q.to,'date'))+
      field('Category',sel('category',[['','All categories'],...groups],q.category||''))+field('Priority',sel('priority',[['','All priorities'],'High','Medium','Low'],q.priority||''))+field('Representative',sel('owner_id',[['','All representatives'],...users.users.map(u=>[u.id,u.name])],q.owner_id||''))+field('Sales stage',sel('status',[['','All stages'],...statuses],q.status||''))+
      '<div data-age-filter>'+field('Age at report time',sel('age_bucket',[['','All ages'],'0–7 days','8–30 days','31+ days'],q.age_bucket||''))+'</div>'+
      '<div data-month-filter>'+field('Close month',inp('month',q.month,'month'))+'</div></div>';
    const link=(fmt)=>'<a class="wf-btn" href="/api/reports/export?'+esc(new URLSearchParams({...q,format:fmt}).toString())+'">Export '+fmt.toUpperCase()+'</a>';
    const unit=q.metric==='age'?'days':q.metric==='response'?'hours':null;
    const moneyMetric=['monthly','confirmed_value','pipeline_value','total_value','won','open','total','high','proposals','awaiting','lost','conversion'].includes(q.metric);
    const valueLabel=['won','confirmed_value','monthly'].includes(q.metric) ? 'Confirmed (PKR)' :
      ['proposals','awaiting'].includes(q.metric) ? 'Proposed (PKR)' : 'Estimate (PKR)';
    const amount=v=>v==null?'—':moneyMetric?sky().money(v):unit?Number(v).toLocaleString(undefined,{maximumFractionDigits:2})+' '+unit:String(v);
    const rows=records.items.map(r=>'<tr><td><button class="wf-text" data-record="'+Number(r.lead_id)+'">'+esc(r.name)+'</button><small>'+esc([r.company,r.representative].filter(Boolean).join(' · '))+'</small></td><td>'+esc(r.category)+'<small>'+esc(r.priority)+' · '+esc(r.score)+'/100</small></td><td>'+esc(r.status)+'</td><td>'+esc(format(r.event_at))+'</td>'+((moneyMetric||unit)?'<td>'+esc(amount(r.value))+'</td>':'')+'</tr>');
    const pageControls='<div class="mg-footer mg-section">'+
      '<span>'+ (rows.length ? (offset+1)+'–'+(offset+rows.length)+' of ' : '')+Number(records.total)+' records</span>'+
      '<div class="wf-actions">'+(offset ? '<button class="wf-btn" data-offset="'+Math.max(0,offset-limit)+'">Previous</button>' : '')+
      (records.more ? '<button class="wf-btn" data-offset="'+(offset+limit)+'">Next</button>' : '')+'</div></div>';
    node.innerHTML=heading('Reports','Filter operational records and export the selected report.')+'<form class="wf-card mg-section" data-filters>'+formControl+'<div class="mg-footer"><span role="alert" class="mg-error"></span><button class="wf-btn wf-primary">Apply filters</button></div></form>'+
      '<section class="wf-card"><div class="wf-panel-head"><div><h2>'+esc(metrics[q.metric][0])+'</h2><p class="wf-form-note">'+esc(records.definition || metrics[q.metric][1])+'</p></div><div class="wf-actions">'+link('csv')+link('xlsx')+'</div></div>'+
      (rows.length?table(['Customer / rep','Category / priority','Status','Event time ('+zone()+')',...(moneyMetric?[valueLabel]:unit?[unit[0].toUpperCase()+unit.slice(1)]:[])],rows):'<div class="wf-empty"><strong>No matching records</strong><p>Adjust the filters to explore another cohort.</p></div>')+pageControls+'</section>';
    const form=node.querySelector('[data-filters]');
    node.querySelectorAll('[data-offset]').forEach(b=>b.onclick=()=>sky().navigate('reports',{...q,offset:b.dataset.offset}));
    const showDetails=()=>{
      const metric=form.elements.metric.value;
      form.querySelector('[data-age-filter]').hidden=form.elements.age_bucket.disabled=metric!=='age';
      form.querySelector('[data-month-filter]').hidden=form.elements.month.disabled=metric!=='monthly';
    };
    form.elements.metric.onchange=showDetails;
    showDetails();
    form.onsubmit=e=>{e.preventDefault();const f=Object.fromEntries([...new FormData(form)].filter(([,v])=>v));if(f.from&&f.to&&f.from>f.to){form.querySelector('[role=alert]').textContent='The end date must follow the start date.';return;} sky().navigate('reports',f);};
    node.querySelectorAll('[data-record]').forEach(b=>b.onclick=()=>sky().navigate('leads',{id:b.dataset.record}));
  }
  async function lists(node,view) {
    if(view==='imports') {
      const history=await api('/api/import/history'); if(!node.isConnected) return;
      const rows=history.imports.map(h=>'<tr><td>'+esc(h.filename)+'</td><td>'+esc(format(h.created_at))+'</td><td>'+Number(h.imported)+'</td><td>'+Number(h.duplicates)+'</td><td>'+Number(h.invalid)+'</td><td>'+((h.invalid || h.duplicates)?'<a class="wf-text" href="/api/import/'+Number(h.id)+'/rejected.csv">Rejected rows</a>':'—')+'</td></tr>');
      node.innerHTML=heading('Spreadsheet import','Preview, map, and validate marketing leads before importing them.')+'<div class="wf-actions"><button class="wf-btn wf-primary" data-import>Import spreadsheet</button></div>'+section('Import history',rows.length?table(['File','Imported at','Imported','Duplicates','Invalid','Report'],rows):'<p class="wf-form-note">No spreadsheets have been imported.</p>');
      node.querySelector('[data-import]').onclick=()=>sky().navigate('leads',{action:'import'});return;
    }
    const review=view==='review';
    const list=(await api('/api/leads'+(review?'?review=1':''))).leads;
    if(!node.isConnected)return;
    const label=review?'Classification review':view==='assistant'?'Communication assistant':'Conversations';
    const subtitle=review?'Resolve leads with low rule-based classification confidence.':view==='assistant'?'Select a customer to review their intent, conversation summary, and suggested response.':'Open a customer conversation to review messages, replies, consent, and delivery.';
    node.innerHTML=heading(label,subtitle)+'<section class="wf-card"><div class="wf-toolbar"><label class="wf-search"><input type="search" aria-label="Find a customer" placeholder="Find a customer"></label></div><div data-list></div></section>';
    function draw(){
      const term=node.querySelector('[type=search]').value.toLowerCase();
      const filtered=list.filter(l=>[l.name,l.company].join(' ').toLowerCase().includes(term));
      const rows=filtered.map(l=>'<tr><td><button type="button" class="wf-text" data-id="'+Number(l.id)+'">'+esc(l.name)+'</button><small>'+esc(l.company)+'</small></td><td>'+esc(l.category)+'</td><td>'+esc(review?l.classification_reason:l.status)+'</td><td>'+esc(review?l.classification_confidence:l.owner_name)+'</td></tr>');
      node.querySelector('[data-list]').innerHTML=rows.length?table(['Customer','Category',review?'Rule evidence':'Stage',review?'Confidence':'Representative'],rows):'<div class="wf-empty"><strong>'+esc(review?'No classifications awaiting review':'No matching customers')+'</strong></div>';
    }
    node.querySelector('[type=search]').oninput=draw;
    node.onclick=event=>{const button=event.target.closest('[data-id]');if(button)sky().navigate('leads',review?{id:button.dataset.id}:{id:button.dataset.id,tab:'Conversation',...(view==='assistant'?{insights:1}:{})});};
    draw();
  }
  async function render(view,host,params) {
    const node=document.createElement('div');node.className='wf mg-workspace';host.replaceChildren(node);
    node.innerHTML='<div role="status" class="wf-loading">Loading workspace…</div>';
    if(view==='settings') return settings(node);
    if(view==='reports') return reports(node,params);
    return lists(node,view);
  }
  window.Management={render};
})();
