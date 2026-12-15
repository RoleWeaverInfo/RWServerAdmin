"use strict";
const $ = id => document.getElementById(id);
const context=document.querySelector('.control').dataset;
const sharedRedis=context.sharedRedis==='true';
const managedServices=sharedRedis?['game','addon']:['game','addon','redis'];
const names={game:context.world||"Game server", addon:"Role Weaver Server Addon", all:"All services",
  player:"Player",dm:"Dungeon Master",dashboard:"Role Weaver dashboard"};
const descriptions={game:"NWN persistent world",addon:"AI replies, companions and the add-on dashboard",all:sharedRedis?"Game and add-on; shared Redis is monitored only":"Game, add-on and Redis together"};
const fields={name:"Server name",public:"Listing",slots:"Player slots",min:"Minimum level",max:"Maximum level",difficulty:"Difficulty",pvp:"PvP",autosave:"Autosave minutes",pause:"Players may pause"};
const verbs={start:"Start",stop:"Stop",restart:"Restart",password:"Change password",settings:"Update game settings",backup:"Full backup"};
let state, original, pending, fetching=false, submitting=false, connected=false, currentJob;
let population="Player count unavailable", sampleTime=0;
function elem(tag,text,style) {
  const e=document.createElement(tag);
  if(text!=null)e.textContent=text;
  if(style)e.className=style;
  return e;
}
function show(id,message,kind="") {
  $(id).textContent=message;
  $(id).hidden=!message;
  if(id==="job")$(id).className="job "+kind;
}
function title(action,target) {
  if(["kick","ban","unban"].includes(action)) return action[0].toUpperCase()+action.slice(1)+" player";
  if(action==="password") return target==="all"?"Change all three passwords":"Change "+names[target].toLowerCase()+" password";
  if(action==="settings"||action==="backup")return verbs[action];
  return verbs[action]+" "+(target==="all"?"all services":names[target]);
}
function badge(status) {
  return elem("span",status[0].toUpperCase()+status.slice(1),
    "badge "+(["done","running"].includes(status)?"good":["failed","dead","declined"].includes(status)?"bad":""));
}
function services() {
  const list=$("servicesList");
  for(const key of ["game","addon","all"]) {
    const row=elem("div",null,"serviceRow"),info=elem("div",null,"info");
    info.append(elem("h3",names[key]),elem("small",descriptions[key]));
    const buttons=elem("div",null,"buttons");
    row.append(info,elem("span"),buttons);
    for(const action of ["start","stop","restart"]) {
      const button=elem("button",verbs[action],"soft action "+action);
      Object.assign(button.dataset,{target:key,action});
      button.setAttribute("aria-label",title(action,key));
      button.onclick=()=>review(action,key);
      buttons.append(button);
    }
    list.append(row);
  }
}
function locks() {
  const disabled=!connected||!state||state.busy||submitting;
  document.querySelectorAll(".action").forEach(b=>{
    b.disabled=disabled;
    if(!state||!b.dataset.action)return;
    const statuses=b.dataset.target==="all"?managedServices.map(k=>state.services[k]):[state.services[b.dataset.target]];
    if(b.dataset.action==="start"&&statuses.every(x=>x==="running"))b.disabled=true;
    if(b.dataset.action==="stop"&&statuses.every(x=>["absent","exited","created","dead"].includes(x)))b.disabled=true;
  });
  if(!original)return;
  const keys=Object.keys(diff());
  const stale=Object.keys(fields).some(k=>original[k]!==state.settings[k]);
  $("diff").textContent=stale?"The server settings changed elsewhere. Reset the form to reload them.":
    keys.length?keys.length+" unsaved "+(keys.length===1?"change":"changes"):"Settings are up to date.";
  $("save").disabled=disabled||!keys.length||stale;
  $("submit").disabled=disabled;
  for(const k of Object.keys(fields))
    $("settings").elements.namedItem(k).parentElement.classList.toggle("changed",keys.includes(k));
}
function diff() {
  if(!original)return {};
  return Object.fromEntries([...new FormData($("settings"))].filter(([k,v])=>original[k]!==v));
}
function resetForm(){
  original={...state.settings};
  for(const k of Object.keys(fields))$("settings").elements.namedItem(k).value=original[k];
  locks();
}
function passwords(){
  const target=$("target").value;
  const box=$("secrets");
  box.replaceChildren();
  for(const k of target==="all"?["player","dm","dashboard"]:[target]){
    for(const repeat of [false,true]){
      const label=elem("label",(repeat?"Repeat ":"New ")+names[k]+" password");
      const input=elem("input");
      Object.assign(input,{type:"password",name:(repeat?"repeat_":"")+k,required:true,
        minLength:k==="dashboard"?8:1,maxLength:k==="dashboard"?256:32,autocomplete:"new-password"});
      input.oninput=()=>box.querySelector('[name="repeat_'+k+'"]').setCustomValidity("");
      label.append(input);
      box.append(label);
    }
  }
  box.append(elem("small",target==="dashboard"?"8–256 characters. This signs out add-on dashboard users.":
    "Game passwords allow 1–32 ASCII characters without spaces, quotes or backslashes."+
    (target==="all"?" The add-on dashboard needs 8–256 characters.":"")));
}
function render(){
  $("body").hidden=false;
  $("sample").className="live";
  $("sample").textContent="Checked "+new Date(state.checked*1000).toLocaleTimeString();
  const all=managedServices.map(k=>state.services[k]);
  for(const [i,k] of ["game","addon","all"].entries()){
    const status=k==="all"?(all.every(x=>x===all[0])?all[0]:"mixed"):state.services[k];
    const row=$("servicesList").children[i];
    row.children[1].replaceWith(badge(status));
    if(k==="all")row.querySelector("small").textContent=descriptions.all+" · Redis "+state.services.redis;
  }
  if(!original||!Object.keys(diff()).length)resetForm();
  const list=$("history");
  list.replaceChildren();
  if(!state.history.length)list.append(elem("p","No dashboard operations yet."));
  for(const job of state.history){
    const row=elem("div",null,"record"),info=elem("div");
    const extra=job.action==="settings"?" · "+job.fields.map(k=>fields[k]).join(", "):"";
    info.append(elem("strong",title(job.action,job.target)+extra),
      elem("small",job.actor+" · "+new Date(job.started*1000).toLocaleString()+" · "+job.message));
    row.append(info,badge(job.state));
    list.append(row);
  }
  const j=state.busy?state.history[0]:state.history.find(item=>item.id===currentJob);
  if(j)show("job",title(j.action,j.target)+" · "+j.message,["running","done"].includes(j.state)?"":"error");
  else show("job","");
  locks();
}
async function refresh() {
  if(fetching||submitting)return;
  fetching=true;
  try {
    const response=await fetch("/api/controls/",{signal:AbortSignal.timeout(16000)});
    if(response.status===401){location.replace("/login/");return;}
    const result=await response.json();
    if(!response.ok||!result.settings)throw Error(result.error||"Server settings unavailable.");
    if(submitting)return;
    connected=true;
    state=result;
    show("notice","");
    render();
    try{
      const r=await fetch("/api/snapshot/",{signal:AbortSignal.timeout(5000)});
      if(!r.ok)throw Error();
      const sample=await r.json();
      if(sample.stale||sample.players==null)throw Error();
      population=sample.players===1?"1 player online":sample.players+" players online";
      sampleTime=Date.now()-sample.age*1000;
    }catch{sampleTime=0;}
    $("population").textContent=players();
  }catch(e){
    connected=false;
    $("sample").className="";
    $("sample").textContent="Unavailable";
    show("notice",e.message+" Refresh to check the current state before retrying.");
    locks();
  }finally{fetching=false;}
}
function players(){
  return Date.now()-sampleTime<60000?population:"Player count unavailable";
}
function display(k,v) {
  const field=$("settings").elements.namedItem(k);
  return field.tagName==="SELECT"?[...field.options].find(o=>o.value===v)?.text||v:v;
}
function review(action,target) {
  if(!connected||state.busy||submitting)return;
  const heading=title(action,target);
  const summary=$("summary");
  summary.replaceChildren();
  const values=action==="settings"?diff():{};
  const game=target==="game"||target==="all"||["dm","player"].includes(target);
  const live=state.services.game==="running";
  const warnings=[];
  if(action==="settings"){
    for(const [k,v] of Object.entries(values))
      summary.append(elem("div",fields[k]+" · "+display(k,original[k])+" → "+display(k,v)));
    if(values.public==="1")warnings.push("Request a public NWN listing. Dashboard access settings stay the same.");
  }
  if(action==="backup")warnings.push("Managed game services will stop while creating a private backup. Previously running services will start again."+(sharedRedis?" Shared Redis stays online.":""));
  else if(action==="start")warnings.push(sharedRedis?"Starts the selected service. Shared Redis must already be available.":"Starts the selected service and Redis if needed. Running services stay online.");
  else if(action==="settings"||action==="password"){
    if(game)warnings.push(live?"Saving restarts the game.":"The new game configuration applies at the next start.");
    if(target==="dashboard"||target==="all")warnings.push("Current Role Weaver Addon dashboard sessions will end. Your RWServerAdmin login stays the same.");
  }else{
    if(game)warnings.push(action==="restart"?"The game will restart.":"The game will stay offline until started.");
    if(target==="addon"||target==="all")warnings.push("AI replies will pause and add-on dashboard sessions will end.");
  }
  if(game&&live&&action!=="start")warnings.unshift(players()+". Players will be disconnected. Ask them to save and leave first.");
  pending={action,target,values,revision:state.revision,id:crypto.randomUUID().replaceAll("-","")};
  $("heading").textContent=heading;
  $("submit").textContent="Confirm "+(action==="settings"||action==="password"?"change":action);
  $("impact").textContent=warnings.join(" ");
  $("confirm").reset();
  show("issue","");
  $("review").showModal();
}
$("confirm").onsubmit=async event=>{
  event.preventDefault();
  if(!pending||submitting||!connected||state.busy)return;
  if(pending.revision!==state.revision){show("issue","Server state changed. Cancel and review the operation again.");return;}
  const body=new FormData($("confirm"));
  for(const k of ["action","target","id","revision"])body.set(k,pending[k]);
  for(const [k,v] of Object.entries(pending.values))body.set(k,v);
  if(pending.action==="password")for(const [k,v] of new FormData($("passwords")))body.set(k,v);
  submitting=true;
  $("cancel").disabled=true;
  $("confirm").elements.current_password.value="";
  locks();
  try{
    const r=await fetch("/api/controls/change/",{method:"POST",body,signal:AbortSignal.timeout(20000)});
    if(r.status===401){location.replace("/login/");return;}
    if(!r.headers.get("content-type")?.includes("application/json"))throw Error();
    const result=await r.json();
    if(!r.ok){show("issue",result.error);return;}
    currentJob=result.accepted;
    if(pending.action==="password")passwords();
    if(pending.action==="settings")resetForm();
    show("job","Submitted. Checking server…");
    state.busy=true;
    $("review").close();
  }catch{
    show("issue","Result unknown. Check recent operations before submitting again.");
  }finally{
    submitting=false;
    $("cancel").disabled=false;
    locks();
    refresh();
  }
};
$("review").onclose=()=>{pending=null;$("confirm").reset();};
$("review").oncancel=e=>{if(submitting)e.preventDefault();};
$("cancel").onclick=()=>$("review").close();
$("target").onchange=passwords;
$("passwords").onsubmit=e=>{
  e.preventDefault();
  for(const input of $("secrets").querySelectorAll('[name^="repeat_"]')){
    const other=$("passwords").elements.namedItem(input.name.slice(7));
    if(input.value!==other.value){input.setCustomValidity("Passwords must match.");input.reportValidity();return;}
  }
  review("password",$("target").value);
};
$("settings").oninput=locks;
$("settings").onsubmit=e=>{e.preventDefault();if(!$("save").disabled)review("settings","game");};
$("backup").onclick=()=>review("backup","all");
$("refresh").onclick=refresh;
$("reset").onclick=resetForm;
services();
passwords();
refresh();
setInterval(()=>{if(!document.hidden)refresh();},6000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)refresh();});
