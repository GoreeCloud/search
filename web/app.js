"use strict";
const el=id=>document.getElementById(id);
let page=1,active=null,controller=null;
el("theme").addEventListener("click",()=>{document.body.dataset.gcTheme=document.body.dataset.gcTheme==="dark"?"light":"dark"});
el("scope").addEventListener("change",()=>{el("privacy").textContent=el("scope").value==="library"?"Library searches stay within the configured public index. Private family content is not enabled.":"Web searches send your query to external search providers. No search history is stored by this app."});
function showResult(item){
  let url;try{url=new URL(item.url)}catch{return}
  if(!["http:","https:"].includes(url.protocol)||url.username||url.password)return;
  const article=document.createElement("article");article.className="result";
  const domain=document.createElement("div");domain.className="domain";domain.textContent=item.domain+(item.source==="library"?" · Public library":"");
  const a=document.createElement("a");a.href=url.href;a.textContent=item.title;a.rel="noopener noreferrer";a.target="_blank";
  const p=document.createElement("p");p.textContent=item.snippet;
  article.append(domain,a,p);el("results").append(article);
}
async function run(params){
  if(controller)controller.abort();
  const current=new AbortController();controller=current;
  document.body.dataset.results="true";el("status").textContent="Searching…";el("results").replaceChildren();el("pages").hidden=true;
  try{
    const response=await fetch("/api/v1/search",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(params),signal:current.signal,cache:"no-store"});
    const data=await response.json();if(controller!==current)return;
    if(!data.sources){el("status").textContent=data.error||"Search unavailable.";return}
    const unavailable=Object.entries(data.sources).filter(([,s])=>s!=="ok").map(([s])=>s==="library"?"Public library":"Web");
    for(const item of data.results)showResult(item);
    el("status").textContent=(data.results.length?data.results.length+" results":"No results")+(unavailable.length?" · Limited availability: "+unavailable.join(", "):"");
    if(data.results.length||params.page>1){el("pages").hidden=false;el("page").textContent="Page "+params.page;el("prev").disabled=params.page===1;el("next").disabled=params.page===10||!data.results.length}
  }catch(e){if(e.name!=="AbortError"&&controller===current)el("status").textContent="Search unavailable. Try again."}
}
el("search").addEventListener("submit",e=>{e.preventDefault();page=1;active={q:el("q").value.trim(),scope:el("scope").value,safe:Number(el("safe").value),page};run(active)});
for(const [id,delta] of [["prev",-1],["next",1]])el(id).addEventListener("click",()=>{if(active){page=Math.max(1,Math.min(10,page+delta));active={...active,page};run(active)}});
document.addEventListener("keydown",e=>{if(e.key==="/"&&!["INPUT","SELECT","TEXTAREA"].includes(document.activeElement.tagName)){e.preventDefault();el("q").focus()}});
