"use strict";
const el=id=>document.getElementById(id);
let scope="web",page=1,active=null,controller=null,last=[];
const buttons=[...document.querySelectorAll("[data-scope]")];
el("theme").addEventListener("click",()=>{const dark=document.body.dataset.gcTheme!=="dark";document.body.dataset.gcTheme=dark?"dark":"light";el("theme").setAttribute("aria-pressed",String(dark))});
for(const b of buttons)b.addEventListener("click",()=>{
  scope=b.dataset.scope;for(const c of buttons)c.setAttribute("aria-pressed",String(c===b));
  el("consent-label").hidden=scope==="library";el("consent").required=scope!=="library";
  el("consent").checked=false;
  el("q").placeholder=scope==="library"?"Search public library":"Search "+(scope==="all"?"web and library":scope);
  el("privacy").textContent=scope==="library"?"Search stays within the public library. Private family content is not indexed.":"External providers receive web queries. This app stores no search history.";
});
function render(){
  el("results").replaceChildren();
  for(const item of last){
    if(el("filter").value!=="all"&&item.source!==el("filter").value)continue;
    let url;try{url=new URL(item.url)}catch{continue}
    if(!["http:","https:"].includes(url.protocol)||url.username||url.password)continue;
    const article=document.createElement("article");article.className="result";
    const domain=document.createElement("div");domain.className="domain";domain.textContent=item.domain+(item.source==="library"?" · Public library":"");
    const a=document.createElement("a");a.href=url.href;a.textContent=item.title;a.rel="noopener noreferrer";a.target="_blank";
    const p=document.createElement("p");p.textContent=item.snippet;
    article.append(domain,a,p);el("results").append(article);
  }
  if(last.length&&!el("results").children.length){const p=document.createElement("p");p.textContent="No results in this filter.";el("results").append(p)}
}
el("filter").addEventListener("change",render);
async function run(params){
  if(controller)controller.abort();
  const current=new AbortController();controller=current;
  document.body.dataset.results="true";el("status").textContent="Searching…";el("results").replaceChildren();el("pages").hidden=true;el("filter-label").hidden=true;last=[];
  try{
    const response=await fetch("/api/v1/search",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(params),signal:current.signal,cache:"no-store"});
    const data=await response.json();if(controller!==current)return;
    if(!data.sources){el("status").textContent=data.error||"Search unavailable.";return}
    const unavailable=Object.entries(data.sources).filter(([,s])=>s!=="ok").map(([s])=>s==="library"?"Public library":"Web");
    last=data.results;el("filter").value="all";el("filter-label").hidden=params.scope!=="all"||!last.length;render();
    el("status").textContent=(last.length?last.length+" results":"No results")+(unavailable.length?" · Limited availability: "+unavailable.join(", "):"");
    if(last.length||params.page>1){el("pages").hidden=false;el("page").textContent="Page "+params.page;el("prev").disabled=params.page===1;el("next").disabled=params.page===10||!last.length}
  }catch(e){if(e.name!=="AbortError"&&controller===current)el("status").textContent="Search unavailable. Try again."}
}
el("search").addEventListener("submit",e=>{e.preventDefault();page=1;active={q:el("q").value.trim(),scope,safe:Number(el("safe").value),page,confirm_upstream:scope!=="library"&&el("consent").checked};run(active)});
for(const [id,delta] of [["prev",-1],["next",1]])el(id).addEventListener("click",()=>{if(active){page=Math.max(1,Math.min(10,page+delta));active={...active,page};run(active)}});
document.addEventListener("keydown",e=>{if(e.key==="/"&&!["INPUT","SELECT","TEXTAREA"].includes(document.activeElement.tagName)){e.preventDefault();el("q").focus()}});
