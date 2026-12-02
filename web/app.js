"use strict";
const el=id=>document.getElementById(id);
let scope="web",page=1,active=null,controller=null,last=[],accessKey="";
function localTools(){
  const answer=localSearchTools.calc(el("q").value);el("calculator").hidden=!answer;el("calc-result").textContent="";el("calculation").textContent=answer?"Local calculation available":"";
  const options=localSearchTools.suggestions(el("q").value,last);const list=el("suggestions");list.replaceChildren();list.hidden=!options.length;
  for(const option of options){const b=document.createElement("button");b.type="button";b.textContent=option;b.addEventListener("click",()=>{el("q").value=option;el("q").dispatchEvent(new Event("input"));el("q").focus()});list.append(b)}
}
function invalidateSearch(){if(controller){controller.abort();controller=null}active=null;el("pages").hidden=true;el("consent").checked=false}
el("q").addEventListener("input",()=>{invalidateSearch();localTools()});
for(const id of ["safe","period"])el(id).addEventListener("change",invalidateSearch);el("calculate").addEventListener("click",()=>{const answer=localSearchTools.calc(el("q").value);if(answer){el("calculation").textContent=answer.expression;el("calc-result").textContent=(answer.approximate?"≈ ":"")+answer.result}});
const buttons=[...document.querySelectorAll("[data-scope]")];
function theme(dark){document.body.dataset.gcTheme=dark?"dark":"light";el("brand").src=dark?"/logo-dark.svg":"/logo.svg";el("theme").setAttribute("aria-pressed",String(dark))}
el("theme").addEventListener("click",()=>theme(document.body.dataset.gcTheme!=="dark"));
el("settings").addEventListener("click",()=>el("settings-dialog").showModal());
el("settings-close").addEventListener("click",()=>el("settings-dialog").close());
el("save-prefs").addEventListener("click",()=>{el("prefs-status").textContent=searchPrefs.save(document.body.dataset.gcTheme,Number(el("safe").value),scope)?"Settings saved.":"Storage unavailable."});
el("clear-prefs").addEventListener("click",()=>{el("prefs-status").textContent=searchPrefs.clear()?"Saved settings cleared.":"Storage unavailable."});
el("access").addEventListener("click",()=>el("access-dialog").showModal());
el("access-close").addEventListener("click",()=>{el("access-key").value="";el("access-dialog").close()});
el("access-dialog").addEventListener("close",()=>{el("access-key").value=""});
el("access-form").addEventListener("submit",e=>{e.preventDefault();if(!window.isSecureContext){el("access-key").value="";el("access-dialog").close();el("status").textContent="Preview key requires HTTPS or a trusted loopback context.";return}accessKey=el("access-key").value;el("access-key").value="";el("access-dialog").close();el("access").textContent="Lock / change key";});
el("lock").addEventListener("click",()=>{accessKey="";if(controller)controller.abort();controller=null;active=null;last=[];el("results").replaceChildren();el("q").value="";localTools();el("consent").checked=false;el("pages").hidden=true;el("filter-label").hidden=true;el("status").textContent="Preview locked.";el("access").textContent="Preview access";el("access-dialog").close()});
fetch("/api/v1/capabilities",{cache:"no-store"}).then(r=>r.json()).then(x=>{el("access").hidden=!x.preview_auth_required}).catch(()=>{});

for(const b of buttons)b.addEventListener("click",()=>{
  scope=b.dataset.scope;for(const c of buttons)c.setAttribute("aria-pressed",String(c===b));
  el("consent-label").hidden=scope==="library";el("consent").required=scope!=="library";
  invalidateSearch();el("period-label").hidden=scope==="library";if(scope==="library")el("period").value="";
  el("q").placeholder=scope==="library"?"Search public library":"Search "+(scope==="all"?"web and library":scope);
  el("privacy").textContent=scope==="library"?"Search stays within the public library. Private family content is not indexed.":"External providers receive web queries. This app stores no search history.";
});
const prefs=searchPrefs.read();if(prefs){theme(prefs.theme==="dark");el("safe").value=String(prefs.safe);buttons.find(b=>b.dataset.scope===prefs.scope)?.click()}
function render(){
  el("results").replaceChildren();
  for(const item of last){
    if(el("filter").value!=="all"&&!(item.sources||[item.source]).includes(el("filter").value))continue;
    let url;try{url=new URL(item.url)}catch{continue}
    if(!["http:","https:"].includes(url.protocol)||url.username||url.password)continue;
    const article=document.createElement("article");article.className="result";
    const domain=document.createElement("div");domain.className="domain";domain.textContent=item.domain+((item.sources||[item.source]).includes("library")?" · Public library":"");
    const a=document.createElement("a");a.href=url.href;a.textContent=item.title;a.rel="noopener noreferrer";a.target="_blank";
    const p=document.createElement("p");p.textContent=item.snippet;
    article.append(domain,a,p);
    if(item.media&&["images","videos","news"].includes(item.media.kind)){
      const meta=document.createElement("p");meta.className="media-meta";
      const fields=[{images:"Image",videos:"Video",news:"News"}[item.media.kind],item.media.resolution,item.media.img_format,item.media.author,item.media.pubdate].filter(x=>typeof x==="string"&&x.length);
      meta.textContent=fields.join(" · ");article.append(meta);
    }
    el("results").append(article);
  }
  if(last.length&&!el("results").children.length){const p=document.createElement("p");p.textContent="No results in this filter.";el("results").append(p)}
}
el("filter").addEventListener("change",render);
async function run(params){
  if(controller)controller.abort();
  const current=new AbortController();controller=current;
  document.body.dataset.results="true";el("status").textContent="Searching…";el("results").replaceChildren();el("pages").hidden=true;el("filter-label").hidden=true;last=[];el("suggestions").replaceChildren();el("suggestions").hidden=true;
  try{
    const response=await fetch("/api/v1/search",{method:"POST",headers:{"Content-Type":"application/json",...(accessKey?{"Authorization":"Bearer "+accessKey}:{})},body:JSON.stringify(params),signal:current.signal,cache:"no-store"});
    const data=await response.json();if(controller!==current)return;
    if(response.status===401){accessKey="";el("access").hidden=false;el("access").textContent="Preview access";el("status").textContent="Enter the preview access key, then search again.";el("access-dialog").showModal();return}
    if(!data.sources){el("status").textContent=data.error||"Search unavailable.";return}
    const unavailable=Object.entries(data.sources).filter(([,s])=>s!=="ok").map(([s])=>s==="library"?"Public library":"Web");
    if(response.status===503){el("status").textContent="Search unavailable. Try again."+(unavailable.length?" Unavailable sources: "+unavailable.join(", ")+".":"");return}
    last=data.results;el("filter").value="all";el("filter-label").hidden=params.scope!=="all"||!last.length;render();
    el("status").textContent=(last.length?last.length+" results":"No results")+(unavailable.length?" · Limited availability: "+unavailable.join(", "):"");
    if(last.length||params.page>1){el("pages").hidden=false;el("page").textContent="Page "+params.page;el("prev").disabled=params.page===1;el("next").disabled=params.page===10||!last.length}
  }catch(e){if(e.name!=="AbortError"&&controller===current)el("status").textContent="Search unavailable. Try again."}
}
el("search").addEventListener("submit",e=>{e.preventDefault();page=1;active={q:el("q").value.trim(),scope,safe:Number(el("safe").value),page,confirm_upstream:scope!=="library"&&el("consent").checked,...(el("period").value?{time_range:el("period").value}:{})};run(active)});
for(const [id,delta] of [["prev",-1],["next",1]])el(id).addEventListener("click",()=>{if(active){page=Math.max(1,Math.min(10,page+delta));active={...active,page};run(active)}});
document.addEventListener("keydown",e=>{if(e.key==="/"&&!["INPUT","SELECT","TEXTAREA"].includes(document.activeElement.tagName)){e.preventDefault();el("q").focus()}});
