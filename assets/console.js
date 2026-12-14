"use strict";
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '—').replace(/[&<>"']/g, c => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
}[c]));
const paths = {
  players: 'M16 20v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2 M13 7a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0 M17 4a3 3 0 0 1 0 6 M18 14q4 0 4 5',
  cpu: 'M5 5h14v14H5z M9 9h6v6H9z M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
  memory: 'M2 6h20v11H2z M5 10v3m4-3v3m5-3v3m4-3v3M6 17v2m4-2v2m4-2v2m4-2v2',
  heartbeat: 'M2 12h5l3-9 4 18 3-9h5',
  latency: 'M12 2a10 10 0 1 0 .01 0M12 6v6l4 2',
  game: 'M3 4h18v6H3zM3 14h18v6H3zM7 7h.2M7 17h.2',
  addon: 'M12 2 2 7l10 5 10-5zM2 12l10 5 10-5M2 17l10 5 10-5',
  redis: 'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0 M4 6v12a8 3 0 1 0 16 0V6M4 12a8 3 0 1 0 16 0',
  disk: 'M3 13 6 5h12l3 8v6H3z M3 13h18M7 16h.5m3 0h.5'
};
const icon = name => '<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" stroke="currentColor" fill="none" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="' + paths[name] + '"/></svg>';
const titles = {overview:'Server overview', players:'Players', roleweaver:'Role Weaver', activity:'Player activity'};
const labels = {players:'Players online',cpu:'Host CPU',memory:'Host memory',heartbeat:'Game heartbeat',latency:'Mean AI time'};
const colors = {players:'#0b8883',cpu:'#3978c8',memory:'#7b64c6',heartbeat:'#c57728',latency:'#c57728'};
const spans = {'1h':3600,'6h':21600,'24h':86400,'7d':604800};
const units = {players:'',cpu:'%',memory:'%',heartbeat:'s',latency:'ms'};
const fmt = n => n == null ? '—' : Number(n.toFixed(1)).toLocaleString();
const clock = (v, date=false) => new Date(v*1000).toLocaleString(undefined,{
  ...(date ? {month:'short',day:'numeric'} : {}), hour:'2-digit', minute:'2-digit',hour12:false
});
function duration(seconds) {
  if (seconds == null) return '—';
  const m = Math.max(0, Math.floor(seconds/60)), h = Math.floor(m/60);
  if (h>=24) return Math.floor(h/24)+'d '+h%24+'h';
  return h ? h+'h '+m%60+'m' : m ? m+'m' : '<1m';
}
let data, tab, metric='players', period='1h', fetchId=0, disconnected=false;
const isOld = () => disconnected || data.stale;
const line = (name, value) => '<div class="line"><span>'+name+'</span><strong>'+value+'</strong></div>';
const badge = (name, kind='') => '<span class="badge '+kind+'">'+esc(name)+'</span>';
const panel = (name,html) => '<section class="panel"><h3>'+name+'</h3>'+html+'</section>';
const stat = (name,n,note) => '<div class="panel stat"><div class="label">'+name+'</div><strong>'+fmt(n)+'</strong><small>'+note+'</small></div>';
function statePill(value) {
  const valueText = value || 'unknown';
  const level = ['running','healthy','online','ready'].includes(valueText) ? 'good' :
    ['offline','dead','exited','unhealthy','failed','error'].includes(valueText) ? 'bad' :
    ['disabled','unknown'].includes(valueText) ? '' : 'warn';
  return badge(valueText[0].toUpperCase()+valueText.slice(1),level);
}
function service(name,key,glyph) {
  const item=data.services[key];
  return line('<span class="service">'+icon(glyph)+name+'</span>',statePill(item.health || item.status));
}
function services() {
  const h=data.host, rw=data.rw || {};
  $('services').innerHTML='<h3>Service health</h3>'+
    service('NWN server','nwserver','game')+service('Role Weaver','roleweaver','addon')+
    service('Redis','redis','redis')+
    line('<span class="service">'+icon('heartbeat')+'Game bridge</span>',statePill(rw.states?.bridge))+
    '<div class="line"><span class="service">'+icon('disk')+'Host disk</span><strong>'+fmt(h.disk)+'% used</strong></div>'+
    '<progress max="100" value="'+Number(h.disk)+'" aria-label="Host disk usage"></progress>'+
    '<div class="hint">'+fmt(h.free_gb)+' GiB free</div>';
}
function series(key) {
  const index=data.fields.indexOf(key);
  return data.points.filter(row=>row[index]!=null).map(row=>[row[0],row[index]]);
}
function graphGeometry(points,w,h,x0,y0,low,high,start,end,id,key) {
  const maxGap=data.step*1.7*(id==='history'?1:Math.ceil(points.length ? series(key).length/44 : 1))+2;
  const x=t=>x0+w*(t-start)/(end-start), y=v=>y0+h-h*(v-low)/(high-low);
  const color=colors[key];
  let out='<defs><linearGradient id="'+id+'" x2="0" y2="1"><stop stop-color="'+color+'" stop-opacity=".22"/><stop offset="1" stop-color="'+color+'" stop-opacity=".01"/></linearGradient></defs>';
  const parts=[];
  for (const [t,v] of points) {
    if (!parts.length || t-parts.at(-1).at(-1).t>maxGap) parts.push([]);
    parts.at(-1).push({t,x:x(t),y:y(v)});
  }
  for (const part of parts) {
    const path='M'+part.map(p=>p.x.toFixed(2)+' '+p.y.toFixed(2)).join('L');
    const last=part.at(-1);
    if (part.length>1) {
      out+='<path fill="url(#'+id+')" d="'+path+'V'+(y0+h)+'H'+part[0].x+'Z"/>';
      out+='<path fill="none" stroke="'+color+'" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="'+path+'"/>';
    }
    if (part.length===1 || part===parts.at(-1)) out+='<circle cx="'+last.x+'" cy="'+last.y+'" r="3" fill="'+color+'"/>';
  }
  return {out,x,y};
}
function mini(key) {
  const all=series(key);
  if (all.length<2) return '';
  const pts=[];
  const stride=Math.ceil(all.length/44);
  for(let i=0;i<all.length;i+=stride){
    const group=all.slice(i,i+stride);
    pts.push([group.at(-1)[0],group.reduce((v,p)=>v+p[1],0)/group.length]);
  }
  const ns=pts.map(p=>p[1]), high=Math.max(...ns), low=Math.min(...ns);
  const geom=graphGeometry(pts,94,28,3,3,low,Math.max(low+1,high),pts[0][0],pts.at(-1)[0],'small'+key,key);
  return '<svg class="mini" aria-hidden="true" viewBox="0 0 100 36">'+geom.out+'</svg>';
}
function cards() {
  const h=data.host,rw=data.rw || {};
  const notes={players:data.coverage==='partial'?'Partial roster':(data.counts.joined||0)+' joins in '+period,
    cpu:'Load average '+fmt(h.load), memory:fmt(h.ram_gb)+' GiB total', heartbeat:'Time since last beat',latency:'Last hour'};
  const values={players:data.players,cpu:h.cpu,memory:h.memory,heartbeat:rw.heartbeat,latency:rw.latency};
  const keys=['players','cpu','memory',tab==='roleweaver'?'latency':'heartbeat'];
  const active=document.activeElement?.dataset.metric;
  $('cards').innerHTML=keys.map(key=>'<button class="card '+key+'" data-metric="'+key+'" aria-pressed="'+(metric===key)+'"><div class="label"><i>'+icon(key)+'</i>'+labels[key]+'</div><strong>'+fmt(values[key])+'<span>'+(values[key]==null?'':units[key])+'</span></strong><small>'+notes[key]+'</small>'+mini(key)+'</button>').join('');
  if(active) $('cards').querySelector('[data-metric="'+active+'"]')?.focus({preventScroll:true});
}
function chart() {
  const box=$('chart'), pts=series(metric), w=box.clientWidth;
  if (!w) return;
  const unit=units[metric];
  $('metric').textContent=labels[metric]+' · '+period;
  $('stats').textContent='';
  box.onpointermove=box.onpointerleave=box.onkeydown=box.onblur=null;
  if(!pts.length) {
    box.innerHTML='<div class="empty"><strong>No samples in this range</strong>'+(metric==='latency'?'Waiting for AI requests.':'The graph fills as measurements arrive.')+'</div>';
    return;
  }
  const vals=pts.map(p=>p[1]), peak=Math.max(...vals), avg=vals.reduce((a,b)=>a+b,0)/vals.length;
  $('stats').textContent='Peak '+fmt(peak)+unit+'   ·   '+(metric==='players' ? 'Current '+fmt(data.players) : 'Average '+fmt(avg)+unit);
  const top=unit==='%' ? 100 : Math.max(4,Math.ceil(peak/4)*4);
  const start=data.now-spans[period], left=unit==='ms'?54:39;
  const geo=graphGeometry(pts,w-left-18,177,left,14,0,top,start,data.now,'history',metric);
  let svg='<svg viewBox="0 0 '+w+' 228" role="img" aria-label="'+esc(labels[metric]+' over '+period+'. Peak '+fmt(peak)+unit)+'">';
  for(let i=0;i<=4;i++){
    const v=top*i/4,y=geo.y(v);
    svg+='<path d="M'+left+' '+y+'H'+(w-18)+'" stroke="#dfe8ed" stroke-dasharray="4 4"/>';
    svg+='<text x="'+(left-10)+'" y="'+(y+4)+'" text-anchor="end">'+fmt(v)+(unit==='%'?'%':'')+'</text>';
  }
  const ticks=w<420?3:w<660?4:6;
  for(let i=0;i<=ticks;i++) {
    const t=start+i*spans[period]/ticks;
    const label=period==='7d'?new Date(t*1000).toLocaleDateString(undefined,{month:'short',day:'numeric'}):clock(t);
    svg+='<text x="'+geo.x(t)+'" y="216" text-anchor="'+(i===0?'start':i===ticks?'end':'middle')+'">'+esc(label)+'</text>';
  }
  box.innerHTML=svg+geo.out+'<g class="tooltip" visibility="hidden"><path stroke="#94a9bb" stroke-dasharray="4 4"/><circle r="4" fill="'+colors[metric]+'"/><g><rect width="164" height="30" rx="5" fill="#102f46"/><text x="10" y="20"></text></g></g></svg>';
  const tip=box.querySelector('.tooltip');
  let selected=pts.length-1;
  function inspect(i) {
    selected=i;
    const [t,v]=pts[i],x=geo.x(t),y=geo.y(v);
    tip.setAttribute('visibility','visible');
    tip.children[0].setAttribute('d','M'+x+' 14V191');
    tip.children[1].setAttribute('cx',x);
    tip.children[1].setAttribute('cy',y);
    tip.children[2].setAttribute('transform','translate('+Math.max(0,Math.min(w-165,x-80))+' '+(y<50?y+12:y-40)+')');
    tip.querySelector('text').textContent=clock(t,true)+' · '+fmt(v)+unit;
  }
  box.onpointermove=e=>{
    const x=e.clientX-box.getBoundingClientRect().left;
    inspect(pts.reduce((best,p,i)=>Math.abs(geo.x(p[0])-x)<Math.abs(geo.x(pts[best][0])-x)?i:best,0));
  };
  box.onpointerleave=box.onblur=()=>tip.setAttribute('visibility','hidden');
  box.onkeydown=e=>{
    if(!['ArrowRight','ArrowLeft'].includes(e.key))return;
    e.preventDefault();
    inspect(Math.min(pts.length-1,Math.max(0,selected+(e.key==='ArrowRight'?1:-1))));
  };
}
function details() {
  const rw=data.rw;
  if(tab==='roleweaver') {
    if(!rw) return '<div class="panel pair">The add-on health report is unavailable.</div>';
    return '<div class="quad">'+stat('AI requests',rw.attempts,'Last hour')+stat('Failed requests',rw.failures,'Last hour')+
      stat('Active replies',rw.active,'Capacity '+fmt(rw.capacity))+stat('Pending commands',rw.queue,'Current queue')+'</div>'+
      '<div class="pair">'+panel('Role Weaver '+esc(rw.version),
        Object.entries(rw.states).map(([k,v])=>line(esc(k[0].toUpperCase()+k.slice(1)),statePill(v))).join('')+
        line('Translation queue',fmt(rw.translations))+line('Bridge protocols',rw.protocols==null?'—':rw.protocols?'Match':'Mismatch'))+
      panel('NWNX plugins',Object.entries(rw.plugins).map(([k,v])=>line(esc(k),badge(v?'Loaded':'Missing',v?'good':'warn'))).join('')||'<p class="empty">No plugin report</p>')+'</div>';
  }
  if (tab==='activity'||tab==='players') {
    const pts=series('players');
    return '<div class="quad">'+stat('Online',data.players,'Last sample')+stat('Joins',data.counts.joined||0,period)+
      stat('Departures',data.counts.left||0,period)+stat('Peak online',pts.length?Math.max(...pts.map(p=>p[1])):null,period)+'</div>';
  }
  return '';
}
function table() {
  const players=tab==='players', overview=tab==='overview';
  const q=overview?'':$('search').value.trim().toLowerCase();
  const kind=tab==='activity'?$('kind').value:'';
  const items=(players?data.roster:data.events).filter(item=>
    (!kind||item.kind===kind) && (item.character+' '+item.account).toLowerCase().includes(q));
  $('search').hidden=overview;
  $('kind').hidden=tab!=='activity';
  $('viewall').hidden=!overview;
  $('listtitle').textContent=players?'Current roster':overview?'Recent player activity':'Session events · '+period;
  const heads=players?['Character','Account','Role','Joined','Time online']:['Character','Account','Event','Time','Session'];
  let html='<table><thead><tr>'+heads.map(s=>'<th>'+s+'</th>').join('')+'</tr></thead><tbody>';
  for(const item of items.slice(0,overview?5:250)) {
    html+='<tr><td class="name"><span class="avatar">'+esc(item.character.slice(0,1).toUpperCase())+'</span>'+esc(item.character)+'</td><td>'+esc(item.account)+'</td><td>'+
      (players?esc(item.role):item.kind==='joined'?badge('Joined','good'):badge('Left'))+'</td><td>'+
      esc(clock(item.joined||item.at,true))+'</td><td>'+esc(duration(players?data.at-item.joined:item.duration))+'</td></tr>';
  }
  html+='</tbody></table>';
  const empty=q||kind?'No matching records':players?(data.players===0?'No players online':'Roster unavailable'):'No player activity in this range';
  $('table').innerHTML=items.length?html+(tab==='activity'&&data.events.length===250?'<p class="empty">Showing the latest 250 events in this range.</p>':''):
    '<div class="empty"><strong>'+empty+'</strong>'+(players?'Based on NWN server join and departure records.':'Try a different time range or filter.')+'</div>';
}
function notice(message) {
  $('notice').textContent=message;
  $('notice').hidden=!message;
}
function render() {
  if(!data)return;
  $('content').hidden=false;
  const game=data.services.nwserver;
  const running=game.status==='running', old=isOld();
  const problems=[];
  if(old)problems.push('Live updates unavailable. Showing the last sample from '+clock(data.at,true)+'.');
  if(data.coverage==='partial')problems.push('Incomplete game log. Only observed sessions are listed. The full player count is unknown.');
  if(data.coverage==='unavailable')problems.push('No live roster from NWN.');
  if (!data.rw) problems.push('Role Weaver health report unavailable.');
  notice(problems.join(' '));
  $('sample').className=old?'':'live';
  $('sample').textContent=(old?'Last ':'Updated ')+clock(data.at);
  const s=$('status'), bridge=data.rw?.states.bridge;
  const healthy=running && bridge==='healthy' && !['unhealthy','starting'].includes(game.health);
  const unknown=game.status==='unknown';
  s.textContent=old?'Stale':unknown?'Unknown':healthy?'Online':running?'Check health':'Offline';
  s.className='badge '+(old||unknown?'':healthy?'good':running?'warn':'bad');
  const uptime=running?'Uptime '+duration(data.at-Date.parse(game.started)/1000)+'   ·   ':'';
  $('uptime').textContent=uptime+(game.restarts!=null?game.restarts+' container restarts   ·   ':'')+'Sampling every 15 seconds';
  const charts=tab==='overview'||tab==='roleweaver';
  $('cards').hidden=$('mainrow').hidden=!charts;
  $('listing').hidden=tab==='roleweaver';
  if(charts) {cards();services();chart();}
  $('more').innerHTML=details();
  if(tab!=='roleweaver') table();
}
async function refresh() {
  const id=++fetchId;
  $('refresh').disabled=true;
  try {
    const r=await fetch('/api/snapshot/?range='+period,{cache:'no-store',signal:AbortSignal.timeout(10000)});
    if(id!==fetchId)return;
    if (r.status===401){location.replace('/login/');return;}
    if (!r.ok) throw Error();
    const next=await r.json();
    if(id!==fetchId)return;
    data=next;
    disconnected=false;
  } catch {
    if(id!==fetchId)return;
    disconnected=true;
    if(!data){
      $('status').textContent='Waiting';
      $('uptime').textContent='No current sample';
      notice('Waiting for the collector. Check the SSH tunnel and monitoring service. Retrying every 15 seconds.');
    }
  } finally {
    if(id===fetchId)$('refresh').disabled=false;
  }
  if(id===fetchId) render();
}
function selectTab(){
  tab=location.hash.slice(1);
  if(!Object.hasOwn(titles,tab)) tab='overview';
  metric=tab==='roleweaver'?'latency':'players';
  $('title').textContent=titles[tab];
  $('search').value=$('kind').value='';
  document.querySelectorAll('nav a').forEach(a=>{
    if(a.dataset.tab===tab)a.setAttribute('aria-current','page');
    else a.removeAttribute('aria-current');
  });
  render();
}
function selectPeriod(value) {
  period=value;
  for(const b of $('ranges').children)b.setAttribute('aria-pressed',b.textContent===value);
  data=null;
  $('content').hidden=true;
  refresh();
}
$('ranges').onclick=e=>{if(e.target.tagName==='BUTTON')selectPeriod(e.target.textContent);};
$('cards').onclick=e=>{
  const btn=e.target.closest('button');
  if(btn){metric=btn.dataset.metric;cards();chart();}
};
$('refresh').onclick=refresh;
$('search').oninput=$('kind').onchange=table;
window.onhashchange=selectTab;
new ResizeObserver(()=>{if(data)chart();}).observe($('chart'));
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
selectTab();
selectPeriod('1h');
setInterval(()=>{if(!document.hidden)refresh();},15000);
