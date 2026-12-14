"use strict";
const el=id=>document.getElementById(id);
const form=el("confirm"), dialog=el("review");
const warnings={
  kick:"End this login now. The player can reconnect.",
  ban:"Block future connections with this NWN account name. Use Kick separately to disconnect the current login. Other accounts sharing the IP are unaffected.",
  unban:"Remove the exact account-name ban. Other NWN restrictions still apply.",
  invite:"The code is shown once. Share it privately with the intended user.",
  role:"This ends the user's current dashboard sessions and revokes pending invitations they issued.",
  disable:"The user will be signed out and cannot sign in again until re-enabled. Their invitations will be revoked.",
  enable:"The account can sign in again with its previous role.",
  cancel:"This code will no longer work."
};
const grants={
  Viewer:"Monitoring access only.",
  Moderator:"Can kick, ban and unban players. IP addresses stay hidden.",
  Operator:"Can control services, edit settings, change passwords and create backups.",
  Administrator:"Full access, including account management, server controls, player moderation and IP addresses."
};
function impact(){
  const task=form.elements.namedItem("action").value;
  el("impact").textContent=warnings[task]+(["invite","role"].includes(task)?"\n"+grants[form.elements.level.value]:"");
}
document.querySelectorAll("[data-task]").forEach(button=>{
  button.addEventListener("click",()=>{
    const {task,label,name,target,level}=button.dataset;
    form.reset();
    el("heading").textContent=label+(name?" · "+name:"");
    form.elements.namedItem("action").value=task;
    form.elements.namedItem("target").value=target||"";
    if(el("roles")){
      el("roles").hidden=!["invite","role"].includes(task);
      el("newuser").hidden=task!=="invite";
      form.elements.username.disabled=task!=="invite";
      form.elements.level.value=level||"Viewer";
      form.elements.level.onchange=impact;
    }
    el("submit").textContent=label;
    impact();
    dialog.showModal();
  });
});
if(dialog){
  el("cancel").onclick=()=>dialog.close();
  dialog.onclose=()=>form.reset();
  form.onsubmit=()=>{el("submit").disabled=true;};
}
if(el("copy"))el("copy").onclick=async()=>{
  try{await navigator.clipboard.writeText(document.querySelector(".invitation code").textContent);el("copy").textContent="Copied";}
  catch{el("copy").textContent="Select and copy the code";}
};
if(location.pathname==="/players/"&&!document.querySelector('[role="alert"]')){
  const tab=new URLSearchParams(location.search).get("view")||"online";
  if(tab==="online"||el("running"))setInterval(()=>{
    if(document.hidden||dialog?.open||document.querySelector("details[open]")||document.activeElement?.matches("input,button"))return;
    location.replace(location.href);
  },el("running")?5000:30000);
}
