'use strict';

const el = id => document.getElementById(id);
const rules = el('rules');
const form = rules.elements;
const labels = {game:'Game server',addon:'Role Weaver',redis:'Redis',tries:'Crash retries',
  frequency:'Repeat',target:'Services',weekday:'Day',at:'Time',zone:'Time zone'};
let saved, pending, fetching = false, submitting = false, conflict = false;

function notice(text, problem = false) {
  el('notice').textContent = text;
  el('notice').hidden = !text;
  el('notice').classList.toggle('error',problem);
}

function edits() {
  if (!saved) return [];
  return Object.keys(labels).filter(key => form[key].value !== saved.values[key]);
}

function update() {
  const changed = edits();
  el('day').hidden = form.weekday.disabled = form.frequency.value !== 'weekly';
  for (const k of ['at','zone','target']) form[k].disabled = form.frequency.value === 'off';
  for (const key in labels) form[key].closest('label').classList.toggle('changed',changed.includes(key));
  el('changes').textContent = changed.length ? changed.length+' unsaved change'+(changed.length===1?'':'s') : 'Rules are up to date';
  el('save').disabled = !changed.length || conflict;
  el('reset').disabled = !changed.length && !conflict;
  el('skip').disabled = !!changed.length || conflict;
  if (el('alerts')) el('enable').disabled = el('remove').disabled = !!changed.length || conflict;
}

function format(stamp, zone) {
  const date = new Date(stamp*1000);
  try {
    return date.toLocaleString(undefined,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',timeZone:zone});
  } catch {
    return date.toISOString();
  }
}

function populate(data) {
  saved = data;
  conflict = false;
  for (const key in labels) form[key].value = data.values[key];
  update();
}

function render(data, force = false) {
  const stale = stamp => !stamp || Date.now()/1000-stamp>150;
  if (force || !saved || (!edits().length && saved.revision!==data.revision)) populate(data);
  else if (data.revision!==saved.revision) conflict = true;
  else saved = data;
  update();
  el('content').hidden = false;
  el('sample').textContent = data.checked ? 'Checked '+new Date(1000*data.checked).toLocaleTimeString() : 'Checking services…';
  const watch = data.watchdog;
  const late = stale(watch.checked);
  el('worker').textContent = data.failed ? 'Needs attention' : data.busy ? 'Checking services' :
    !data.checked ? 'Starting' : stale(data.checked) ? 'Check delayed' : 'Controller online';
  el('watch').textContent = late ? 'No recent watchdog check' :
    !watch.collector || !watch.controller ? 'Watchdog reported an error' : 'Watchdog checked '+format(watch.checked);
  el('watch').classList.toggle('warn',late || !watch.controller || !watch.collector);
  const skip = data.next && data.skip===data.next;
  el('when').textContent = data.next ? (skip?'Skipping ':'')+format(data.next,data.values.zone) : 'Off';
  el('what').textContent = data.next ? ({game:'Game server',addon:'Role Weaver',both:'Game & Role Weaver'}[data.values.target]+' · '+data.values.zone+(data.countdown?' · Countdown active':'')) : 'No planned maintenance';
  el('skip').hidden = !data.next;
  el('skip').textContent = skip ? 'Restore restart' : 'Skip next';
  let count = 0;
  for (const k of ['game','addon','redis']) {
    const info = data.services[k];
    if (!info) continue;
    count += info.restarts;
    const row = el('state-'+k);
    row.textContent = info.status+(info.health==='unhealthy'?' · unhealthy':'')+' · '+info.policy+' · '+info.restarts+' retries';
    row.classList.toggle('warn',info.status!=='running'||info.health==='unhealthy');
  }
  el('count').textContent = data.checked ? count : '—';
  el('enabled').textContent = data.alerts ? 'Enabled' : 'Off';
  if (el('alerts')) {
    el('enable').textContent = data.alerts ? 'Replace webhook' : 'Enable alerts';
    el('remove').hidden = !data.alerts;
  }
  const rows = data.events.map(item => {
    const row = document.createElement('div');
    row.className = 'entry '+item.level;
    const text = document.createElement('span');
    text.textContent = item.message+(item.actor?' · '+item.actor:'');
    const at = document.createElement('small');
    at.textContent = format(item.at);
    row.append(text,at);
    return row;
  });
  el('history').replaceChildren(...(rows.length?rows:['No recovery events yet.']));
  if (conflict) notice('Another operator saved changes. Discard your edits to load the new rules.',true);
  else if (data.failed) notice('Recovery needs attention. Review the history and server controls.',true);
  else if (stale(data.checked) && data.checked) notice('Status is out of date. Check the controller before making changes.',true);
  else if (el('notice').classList.contains('error')) notice('');
}

async function request(url,options) {
  const response = await fetch(url,{cache:'no-store',...options});
  if (response.status===401 || response.redirected) throw new Error('Sign in again to continue.');
  const data = await response.json().catch(()=>null);
  if (!response.ok || !data) throw new Error(data?.error || 'Could not read the controller response. Refresh and retry.');
  return data;
}

async function refresh(force=false) {
  if (fetching || submitting || el('review').open) return;
  fetching = true;
  try {
    const result = await request('/api/recovery/');
    if (!submitting && !el('review').open) render(result,force);
  } catch (err) {
    el('sample').textContent = 'Status unavailable';
    notice(err.message+(err.message.includes('Controller unavailable')?' If the host just restarted, allow two minutes. Otherwise run python3 -B app/deploy.py monitor from the installation directory.':''),true);
  } finally { fetching = false; }
}

function review(op,values,description) {
  if (!saved || conflict || submitting) return;
  pending = new URLSearchParams({...values,op,revision:saved.revision,confirm:'YES'});
  if (op==='skip' || op==='resume') pending.set('slot',saved.next);
  el('issue').hidden = true;
  el('summary').textContent = description;
  el('review').showModal();
  el('password').focus();
}

rules.addEventListener('input',update);
rules.addEventListener('submit',event=>{
  event.preventDefault();
  if (!edits().length) return;
  const changes = edits().map(k=>labels[k]+' → '+(form[k].selectedOptions?.[0]?.textContent || form[k].value));
  const values = Object.fromEntries(Object.keys(labels).map(k=>[k,form[k].value]));
  review('save',values,changes.join('\n')+'\n\nService rules apply on the next check. A scheduled game restart disconnects all players.');
});
el('skip').onclick = ()=>{
  const skip = saved.skip!==saved.next;
  review(skip?'skip':'resume',{},(skip?'Skip':'Restore')+' the restart on '+format(saved.next,saved.values.zone)+' · '+saved.values.zone+'?');
};
if (el('alerts')) {
  el('alerts').onsubmit = event=>{
    event.preventDefault();
    const webhook = el('alerts').elements.webhook.value.trim();
    if (!webhook) return;
    review('alerts',{webhook},'Send future recovery notifications to this Discord webhook?');
  };
  el('remove').onclick = ()=>review('alerts',{webhook:''},'Disable alerts and remove this webhook?');
}
el('cancel').onclick = ()=>el('review').close();
el('review').oncancel = event=>{ if (submitting) event.preventDefault(); };
el('review').onclose = ()=>{
  el('confirm').reset();
  if (el('alerts')) el('alerts').reset();
  pending = null;
};
el('confirm').onsubmit = async event=>{
  event.preventDefault();
  if (!pending || submitting) return;
  submitting = el('apply').disabled = el('cancel').disabled = true;
  const body = new URLSearchParams(pending);
  body.set('current_password',el('password').value);
  el('password').value = '';
  try {
    const data = await request('/api/recovery/change/',{method:'POST',headers:{'X-CSRFToken':el('confirm').elements.csrfmiddlewaretoken.value},body});
    el('review').close();
    render(data,true);
    notice(data.events[0].message);
  } catch (err) {
    el('issue').textContent = err.message;
    el('issue').hidden = false;
  } finally { submitting = el('apply').disabled = el('cancel').disabled = false; }
};
el('refresh').onclick = ()=>refresh();
el('reset').onclick = ()=>{ populate(saved); notice(''); refresh(true); };
refresh();
setInterval(()=>{ if (!document.hidden) refresh(); },15000);
