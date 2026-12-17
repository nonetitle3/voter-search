"use strict";
const $=s=>document.querySelector(s);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const H={"X-Requested-With":"voter"};
async function api(url,opt={}){
  const r=await fetch(url,{...opt,headers:{...H,...(opt.headers||{})}});
  if(r.status===401){location.href="/login";return new Promise(()=>{});}
  const j=await r.json().catch(()=>({}));
  if(!r.ok) throw new Error(j.error||("HTTP "+r.status));
  return j;
}
function toast(m){const el=$("#toast");el.textContent=m;el.classList.add("on");setTimeout(()=>el.classList.remove("on"),2200);}
const bn=n=>Number(n).toLocaleString("bn-BD");
let ME={role:"admin",auth:false};
async function nav(active){
  try{ME=await (await fetch("/api/me")).json();}catch(e){}
  $("#nav").innerHTML=`<a href="/" class="${active==="s"?"on":""}">🔍 অনুসন্ধান</a>`+
    (ME.role==="admin"?`<a href="/upload" class="${active==="u"?"on":""}">📄 PDF আপলোড ও ডেটা</a>`:"")+
    (ME.auth?`<a href="/logout" style="margin-left:auto">🔒 লগআউট${ME.role==="viewer"?" (দর্শক)":""}</a>`:"");
  return ME;
}
function opts(sel,items,label){
  const cur=sel.value;
  sel.innerHTML='<option value="">সব</option>'+items.map(i=>`<option value="${esc(i.v)}">${esc(label?label(i):i.v)} (${bn(i.n)})</option>`).join("");
  sel.value=cur;
}
