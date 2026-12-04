"use strict";
const el=id=>document.getElementById(id);
let scope="web",page=1,active=null,controller=null,last=[],accessKey="";
const savedItems=new Map();
const annotations=new Map();
let annotationKey="";
const categoryLabels={reference:"Reference",review:"To review",important:"Important",completed:"Completed"};
const compareItems=new Map();
const MAX_COMPARE=3;
const MAX_SAVED=50;
let collectionEpoch=0;
let defaultSort="rank";
let detailHost="";
let recentEnabled=false,recentEntries=[],recentEpoch=0;
const recentScopeLabels={web:"Web",news:"News",images:"Images",videos:"Videos",library:"Public library",all:"Web and library"};
function renderRecent(){
  const open=el("recent-dialog").open,container=el("recent-list");container.replaceChildren();
  el("recent-enabled").checked=recentEnabled;el("recent-clear").disabled=!recentEntries.length;
  el("recent-open").textContent=recentEnabled?"Recent searches ("+recentEntries.length+")":"Recent searches";
  el("recent-status").textContent=recentEnabled?(recentEntries.length?recentEntries.length+" recent searches":"No recent searches yet."):"History is off.";
  if(!open)return;
  for(const item of recentEntries){
    const row=document.createElement("div");row.className="recent-row";
    const revisit=document.createElement("button");revisit.type="button";revisit.className="recent-revisit";
    const query=document.createElement("span");query.textContent=item.q;
    const label=document.createElement("small");label.textContent=recentScopeLabels[item.scope]+" · Revisit";
    revisit.append(query,label);
    revisit.addEventListener("click",()=>{
      el("recent-dialog").close();buttons.find(b=>b.dataset.scope===item.scope).click();
      el("q").value=item.q;el("q").dispatchEvent(new Event("input"));el("q").focus();
    });
    const remove=document.createElement("button");remove.type="button";remove.textContent="Remove";
    remove.setAttribute("aria-label","Remove recent search: "+item.q);
    remove.addEventListener("click",()=>{recentEntries=recentEntries.filter(x=>x!==item);renderRecent();el("recent-enabled").focus()});
    row.append(revisit,remove);container.append(row);
  }
}
function clearRecent(disable=false){
  recentEpoch++;recentEntries=[];if(disable)recentEnabled=false;renderRecent();
}
el("recent-open").addEventListener("click",()=>{el("recent-dialog").showModal();renderRecent()});
el("recent-close").addEventListener("click",()=>el("recent-dialog").close());
el("recent-dialog").addEventListener("close",()=>{if(!el("recent-dialog").open)el("recent-list").replaceChildren()});
el("recent-enabled").addEventListener("change",()=>{recentEnabled=el("recent-enabled").checked;clearRecent()});
el("recent-clear").addEventListener("click",()=>{clearRecent();el("recent-enabled").focus()});
function localTools(){
  const date=dateCalculate(el("q").value);el("date-answer").hidden=!date;el("date-result").textContent="";
  const unit=convertLocal(el("q").value);el("conversion").hidden=!unit;el("conversion-result").textContent="";
  const answer=localSearchTools.calc(el("q").value);el("calculator").hidden=!answer;el("calc-result").textContent="";el("calculation").textContent=answer?"Local calculation available":"";
  const options=el("show-suggestions").checked?localSearchTools.suggestions(el("q").value,last,scope):[];const list=el("suggestions");list.replaceChildren();list.hidden=!options.length;
  for(const option of options){const b=document.createElement("button");b.type="button";b.textContent=option;b.addEventListener("click",()=>{el("q").value=option;el("q").dispatchEvent(new Event("input"));el("q").focus()});list.append(b)}
}
function clearOfflineTools(){
  el("offline-expression").value="";el("offline-result").textContent="";el("offline-text").value="";
  for(const name of ["words","characters","lines","bytes"])el("stat-"+name).textContent="0";
}
el("tools-open").addEventListener("click",()=>{clearOfflineTools();el("tools-dialog").showModal()});
el("tools-close").addEventListener("click",()=>el("tools-dialog").close());
el("tools-dialog").addEventListener("close",()=>{if(!el("tools-dialog").open)clearOfflineTools()});
el("tools-clear").addEventListener("click",clearOfflineTools);
el("offline-expression").addEventListener("input",()=>el("offline-result").textContent="");
el("offline-calculate").addEventListener("click",()=>{
  const r=localSearchTools.calc(el("offline-expression").value);
  el("offline-result").textContent=r?(r.approximate?"≈ ":"")+r.result:"Use a binary operation or percentage of a number.";
});
el("offline-text").addEventListener("input",()=>{
  const stats=localSearchTools.textStats(el("offline-text").value);
  for(const name of ["words","characters","lines","bytes"])el("stat-"+name).textContent=stats?String(stats[name]):"—";
});
function invalidateSearch(){if(controller){controller.abort();controller=null}active=null;el("pages").hidden=true;el("consent").checked=false;if(last.length)el("status").textContent="Previous results · Search again to update.";else el("status").textContent=""}
el("q").addEventListener("input",()=>{invalidateSearch();localTools()});
for(const id of ["safe","period","language"])el(id).addEventListener("change",invalidateSearch);el("calculate").addEventListener("click",()=>{const answer=localSearchTools.calc(el("q").value);if(answer){el("calculation").textContent=answer.expression;el("calc-result").textContent=(answer.approximate?"≈ ":"")+answer.result}});
el("convert").addEventListener("click",()=>{const r=convertLocal(el("q").value);if(r)el("conversion-result").textContent=(r.approximate?"≈ ":"")+r.result+" "+r.unit});
el("date-calculate").addEventListener("click",()=>{const r=dateCalculate(el("q").value);if(r)el("date-result").textContent=r.result+(r.unit==="days"?" days":"")});
const advancedIds=["exact-phrase","site-domain","exclude-word","file-type"];
function clearAdvanced(){for(const id of advancedIds)el(id).value="";el("advanced-status").textContent="";el("advanced").open=false}
el("apply-advanced").addEventListener("click",()=>{
  const phrase=el("exact-phrase").value.trim(),site=el("site-domain").value.trim().toLowerCase(),exclude=el("exclude-word").value.trim(),type=el("file-type").value;
  if(scope==="library"||scope==="all"){el("advanced-status").textContent="Choose a web-only scope.";return}
  if((phrase&&/["\\\u0000-\u001f]/.test(phrase))||(site&&!/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(site))||(exclude&&!/^[a-zA-Z0-9_-]{1,40}$/.test(exclude))||(type&&!["pdf","docx","xlsx","pptx","txt"].includes(type))){el("advanced-status").textContent="Check the phrase, plain domain or excluded word.";return}
  const query=[el("q").value.trim(),phrase?'"'+phrase+'"':"",site?"site:"+site:"",exclude?"-"+exclude:"",type?"filetype:"+type:""].filter(Boolean).join(" ");
  if(!query||query.length>400){el("advanced-status").textContent="Query must contain 1–400 characters.";return}
  el("q").value=query;el("q").dispatchEvent(new Event("input"));clearAdvanced();el("q").focus();
});
const buttons=[...document.querySelectorAll("[data-scope]")];
function theme(dark){document.body.dataset.gcTheme=dark?"dark":"light";el("brand").src=dark?"/logo-dark.svg":"/logo.svg";el("theme").setAttribute("aria-pressed",String(dark))}
el("theme").addEventListener("click",()=>theme(document.body.dataset.gcTheme!=="dark"));
el("settings").addEventListener("click",()=>el("settings-dialog").showModal());
el("settings-close").addEventListener("click",()=>el("settings-dialog").close());
el("show-suggestions").addEventListener("change",localTools);
function currentPreferences(){return {theme:document.body.dataset.gcTheme,safe:Number(el("safe").value),scope,layout:el("result-layout").value,sort:el("result-sort").value,language:el("language").value,period:el("period").value,suggestions:el("show-suggestions").checked}}
el("save-prefs").addEventListener("click",()=>{const value=currentPreferences();const saved=searchPrefs.save(value);if(saved)defaultSort=value.sort;el("prefs-status").textContent=saved?"Settings saved.":"Storage unavailable."});
el("clear-prefs").addEventListener("click",()=>{const cleared=searchPrefs.clear();if(cleared){theme(false);el("safe").value="2";buttons.find(b=>b.dataset.scope==="web").click();el("period").value="";el("language").value="";el("result-layout").value="standard";el("result-sort").value=defaultSort="rank";el("show-suggestions").checked=true;localTools();render()}el("prefs-status").textContent=cleared?"Preferences reset.":"Storage unavailable."});
el("access").addEventListener("click",()=>el("access-dialog").showModal());
el("access-close").addEventListener("click",()=>{el("access-key").value="";el("access-dialog").close()});
el("access-dialog").addEventListener("close",()=>{el("access-key").value=""});
el("access-form").addEventListener("submit",e=>{e.preventDefault();if(!window.isSecureContext){el("access-key").value="";el("access-dialog").close();el("status").textContent="Preview key requires HTTPS or a trusted loopback context.";return}accessKey=el("access-key").value;el("access-key").value="";el("access-dialog").close();el("access").textContent="Lock / change key";});
function resetSession(message){
  clearRecent(true);clearOfflineTools();
  collectionEpoch++;accessKey="";if(controller)controller.abort();controller=null;active=null;last=[];savedItems.clear();annotations.clear();clearAnnotation();resetSavedView();renderSaved();clearComparison();
  el("results").replaceChildren();clearAdvanced();el("q").value="";el("access-key").value="";el("language").value="";localTools();el("consent").checked=false;
  el("pages").hidden=true;el("filter-label").hidden=true;el("result-controls").hidden=true;el("result-find").value="";el("visible-count").textContent="";resetResultOptions();
  clearDetail();el("status").textContent=message;el("access").textContent="Preview access";
  for(const id of ["access-dialog","saved-dialog","settings-dialog","shortcuts-dialog","detail-dialog","compare-dialog","annotation-dialog","tools-dialog","sources-dialog","recent-dialog"])if(el(id).open)el(id).close();
}
el("lock").addEventListener("click",()=>resetSession("Preview locked."));
window.addEventListener("pagehide",()=>resetSession("Session cleared."));
function safeLink(item){
  try{const url=new URL(item.url);return ["http:","https:"].includes(url.protocol)&&!url.username&&!url.password?url:null}catch{return null}
}
function resetSavedView(){el("saved-filters").open=false;el("saved-find").value="";el("saved-sort").value="added";el("saved-category").value=""}
function clearAnnotation(){
  annotationKey="";el("annotation-title").textContent="";el("annotation-category").value="";el("annotation-note").value="";el("annotation-status").textContent="";
  if(el("annotation-dialog").open)el("annotation-dialog").close();
}
function removeSaved(url){savedItems.delete(url);annotations.delete(url);if(annotationKey===url)clearAnnotation()}
function openAnnotation(key){
  if(!savedItems.has(key))return;
  clearAnnotation();annotationKey=key;
  const value=annotations.get(key)||{category:"",note:""};
  el("annotation-title").textContent=savedItems.get(key).title;
  el("annotation-category").value=value.category;el("annotation-note").value=value.note;
  el("annotation-remove").disabled=!annotations.has(key);
  el("annotation-dialog").showModal();
}
el("annotation-dialog").addEventListener("close",()=>{if(!el("annotation-dialog").open){clearAnnotation();if(el("saved-dialog").open)el("saved-filters").querySelector("summary").focus()}});
el("annotation-cancel").addEventListener("click",clearAnnotation);
el("annotation-remove").addEventListener("click",()=>{if(savedItems.has(annotationKey))annotations.delete(annotationKey);clearAnnotation();renderSaved()});
el("annotation-form").addEventListener("submit",e=>{
  e.preventDefault();if(!savedItems.has(annotationKey)){clearAnnotation();return}
  try{
    const value=researchAnnotation(el("annotation-category").value,el("annotation-note").value);
    if(value.category||value.note)annotations.set(annotationKey,value);else annotations.delete(annotationKey);
    clearAnnotation();renderSaved();el("saved-status").textContent="Research annotation updated.";
  }catch{el("annotation-status").textContent="Use a valid category and a note of up to 500 characters."}
});
function renderSaved(){
  el("saved").textContent="Saved ("+savedItems.size+")";
  const container=el("saved-items");container.replaceChildren();
  const rows=filterSavedCollection(savedItems,el("saved-find").value,el("saved-sort").value,annotations,el("saved-category").value);
  el("saved-count").textContent=savedItems.size?rows.length+" of "+savedItems.size+" saved links":"";
  if(!rows.length){const p=document.createElement("p");p.textContent=savedItems.size?"No saved links match.":"No saved results.";container.append(p)}
  for(const [key,item] of rows){
    const row=document.createElement("div");row.className="saved-item";
    const a=document.createElement("a");a.href=key;a.target="_blank";a.rel="noopener noreferrer";a.textContent=item.title;
    const remove=document.createElement("button");remove.type="button";remove.textContent="Remove";remove.setAttribute("aria-label","Remove "+item.title);
    remove.addEventListener("click",()=>{removeSaved(key);renderSaved();render();el("saved-status").textContent="Result removed.";el("saved-close").focus()});
    const content=document.createElement("div");content.className="saved-content";content.append(a);
    const annotation=annotations.get(key);
    if(annotation?.category){const tag=document.createElement("p");tag.className="saved-category-label";tag.textContent=categoryLabels[annotation.category];content.append(tag)}
    if(annotation?.note){const note=document.createElement("p");note.className="saved-note";note.textContent=annotation.note;content.append(note)}
    const actions=document.createElement("div");actions.className="saved-row-actions";
    const edit=document.createElement("button");edit.type="button";edit.textContent=annotation?"Edit note":"Annotate";edit.setAttribute("aria-label","Annotate "+item.title);edit.addEventListener("click",()=>openAnnotation(key));
    actions.append(remove,edit);row.append(content,actions);container.append(row);
  }
  el("saved-clear").disabled=!savedItems.size;el("saved-export").disabled=!savedItems.size;el("saved-export-text").disabled=!savedItems.size;
}
el("saved-find").addEventListener("input",renderSaved);
el("saved-sort").addEventListener("change",renderSaved);
el("saved-category").addEventListener("change",renderSaved);
el("saved-dialog").addEventListener("close",()=>{if(!el("saved-dialog").open){resetSavedView();renderSaved()}});
el("saved").addEventListener("click",()=>{resetSavedView();renderSaved();el("saved-status").textContent="";el("saved-dialog").showModal()});
el("saved-export").addEventListener("click",()=>{
  if(!savedItems.size)return;
  // Explicit user download only. No query, access key, timestamps, snippets or network.
  const payload={format:"goreecloud-search-collection-v1",results:[...savedItems].map(([url,item])=>({url,title:item.title}))};
  const uri=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)+"\n"],{type:"application/json"}));
  const a=document.createElement("a");a.href=uri;a.download="goreecloud-search-collection.json";document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(uri),1000);el("saved-status").textContent="Export requested. Keep the downloaded file private.";
});
el("saved-export-text").addEventListener("click",()=>{
  if(!savedItems.size)return;
  try{
    const payload=searchCollectionText(savedItems);
    const uri=URL.createObjectURL(new Blob([payload],{type:"text/plain;charset=utf-8"}));
    const a=document.createElement("a");a.href=uri;a.download="goreecloud-search-links.txt";document.body.append(a);a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(uri),1000);el("saved-status").textContent="Text export requested. Keep exported links private.";
  }catch{el("saved-status").textContent="Text export unavailable. Review collection entries."}
});
el("saved-import").addEventListener("click",()=>el("saved-file").click());
el("saved-file").addEventListener("change",async()=>{
  const file=el("saved-file").files?.[0];el("saved-file").value="";
  const epoch=++collectionEpoch;
  if(!file)return;
  try{
    if(file.size>262144)throw Error("Collection too large.");
    const items=parseSearchCollection(await file.text());
    if(epoch!==collectionEpoch||!el("saved-dialog").open)return;
    const merged=new Map(savedItems);
    for(const [url,item] of items)if(!merged.has(url))merged.set(url,item);
    if(merged.size>MAX_SAVED)throw Error("Collection limit reached.");
    const added=merged.size-savedItems.size;
    savedItems.clear();for(const [url,item] of merged)savedItems.set(url,item);
    renderSaved();render();el("saved-status").textContent=added+" links imported into this tab.";
  }catch{if(epoch===collectionEpoch&&el("saved-dialog").open)el("saved-status").textContent="Import rejected. Use a valid collection of up to 50 safe links (256 KiB maximum).";}
});
el("shortcuts").addEventListener("click",()=>el("shortcuts-dialog").showModal());
el("shortcuts-close").addEventListener("click",()=>el("shortcuts-dialog").close());
el("saved-close").addEventListener("click",()=>el("saved-dialog").close());
el("saved-clear").addEventListener("click",()=>{collectionEpoch++;savedItems.clear();annotations.clear();clearAnnotation();resetSavedView();renderSaved();render();el("saved-status").textContent="Collection cleared.";el("saved-close").focus()});
fetch("/api/v1/capabilities",{cache:"no-store"}).then(r=>r.json()).then(x=>{el("access").hidden=!x.preview_auth_required}).catch(()=>{});

for(const b of buttons)b.addEventListener("click",()=>{
  scope=b.dataset.scope;for(const c of buttons)c.setAttribute("aria-pressed",String(c===b));
  el("consent-label").hidden=scope==="library";el("consent").required=scope!=="library";
  clearAdvanced();localTools();el("advanced").hidden=scope==="library"||scope==="all";invalidateSearch();el("period-label").hidden=scope==="library";el("language-label").hidden=scope==="library";if(scope==="library"){el("period").value="";el("language").value=""}
  el("q").placeholder=scope==="library"?"Search public library":"Search "+(scope==="all"?"web and library":scope);
  el("privacy").textContent=scope==="library"?"Search stays within the public library. Private family content is not indexed.":"Web queries are sent to external providers. No persistent search history.";
});
const prefs=searchPrefs.read();if(prefs){theme(prefs.theme==="dark");el("safe").value=String(prefs.safe);buttons.find(b=>b.dataset.scope===prefs.scope)?.click();el("language").value=prefs.language;el("period").value=prefs.period;el("result-layout").value=prefs.layout;el("result-sort").value=defaultSort=prefs.sort;el("show-suggestions").checked=prefs.suggestions;localTools()}
function clearDetail(){
  for(const id of ["detail-title","detail-domain","detail-snippet","detail-status"])el(id).textContent="";
  el("detail-meta").replaceChildren();el("detail-open").removeAttribute("href");detailHost="";el("detail-site").hidden=true;
}
function validSite(host){return typeof host==="string"&&host.length<=100&&/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(host)}
el("detail-site").addEventListener("click",()=>{
  const host=detailHost;if(!validSite(host))return;
  // Open a fresh, reviewable query instead of forwarding the current query or clicking the destination.
  el("detail-dialog").close();buttons.find(b=>b.dataset.scope==="web").click();
  el("q").value="site:"+host+" ";el("q").dispatchEvent(new Event("input"));el("q").focus();
});
function showDetail(item,url){
  clearDetail();el("detail-title").textContent=item.title;el("detail-domain").textContent=item.domain;el("detail-snippet").textContent=item.snippet;
  const fields=[["Source",(item.sources||[item.source]).join(", ")],["Type",item.media?.kind],["Resolution",item.media?.resolution],["Format",item.media?.img_format],["Duration",item.media?.duration],["Author",item.media?.author],["Published",item.media?.pubdate],["Publication day (UTC if timestamp)",item.media?.publication_day]];
  for(const [key,value] of fields)if(typeof value==="string"&&value){const dt=document.createElement("dt"),dd=document.createElement("dd");dt.textContent=key;dd.textContent=value;el("detail-meta").append(dt,dd)}
  el("detail-open").href=url.href;
  if((item.sources||[item.source]).includes("web")&&validSite(url.hostname)){detailHost=url.hostname;el("detail-site").hidden=false}
  el("detail-dialog").showModal()
}
el("detail-close").addEventListener("click",()=>el("detail-dialog").close());
el("detail-dialog").addEventListener("close",()=>{if(!el("detail-dialog").open)clearDetail()});
el("detail-copy").addEventListener("click",async()=>{const link=el("detail-open").getAttribute("href");if(!link)return;try{await navigator.clipboard.writeText(link);if(el("detail-dialog").open)el("detail-status").textContent="Link copied."}catch{if(el("detail-dialog").open)el("detail-status").textContent="Clipboard unavailable. Use the original link."}});
function syncComparison(){
  const count=compareItems.size;
  el("compare-open").textContent="Compare ("+count+")";el("compare-open").disabled=!count;
  el("compare-ready").textContent="Compare ("+count+")";el("compare-ready").hidden=!count;
  for(const button of document.querySelectorAll(".compare-toggle")){
    const selected=compareItems.has(button.dataset.resultUrl);
    button.textContent=selected?"Selected":"Compare";
    button.setAttribute("aria-pressed",String(selected));
  }
}
function clearComparison(){
  compareItems.clear();el("compare-items").replaceChildren();el("compare-status").textContent="";
  if(el("compare-dialog").open)el("compare-dialog").close();
  syncComparison();
}
function renderComparison(){
  const container=el("compare-items");container.replaceChildren();
  if(!compareItems.size){const p=document.createElement("p");p.textContent="No selected results.";container.append(p)}
  for(const [key,item] of compareItems){
    const section=document.createElement("section");section.className="comparison-item";
    const title=document.createElement("h3");const a=document.createElement("a");a.href=key;a.rel="noopener noreferrer";a.target="_blank";a.textContent=item.title;title.append(a);
    const domain=document.createElement("p");domain.className="domain";domain.textContent=item.domain+" · "+item.source;
    const excerpt=document.createElement("p");excerpt.textContent=item.snippet||"No excerpt provided.";
    const remove=document.createElement("button");remove.type="button";remove.textContent="Remove";remove.setAttribute("aria-label","Remove comparison: "+item.title);
    remove.addEventListener("click",()=>{compareItems.delete(key);renderComparison();syncComparison();el("compare-close").focus()});
    section.append(domain,title,excerpt,remove);container.append(section);
  }
  el("compare-clear").disabled=!compareItems.size;
}
function openComparison(){if(compareItems.size){renderComparison();el("compare-dialog").showModal()}}
for(const id of ["compare-open","compare-ready"])el(id).addEventListener("click",openComparison);
el("compare-close").addEventListener("click",()=>el("compare-dialog").close());
el("compare-clear").addEventListener("click",()=>{clearComparison();el("result-controls").querySelector("summary").focus()});
el("compare-dialog").addEventListener("close",()=>{if(!el("compare-dialog").open){el("compare-items").replaceChildren();if(!compareItems.size&&!el("result-controls").hidden)el("result-controls").querySelector("summary").focus()}});
function sourceRows(){
  const source=el("filter").value;
  return last.filter(item=>source==="all"||(item.sources||[item.source]).includes(source))
    .map(item=>source!=="all"&&item.variants?.[source]?{...item.variants[source],sources:[source]}:item)
    .filter(item=>safeLink(item));
}
function refreshDomains(){
  const select=el("result-domain"),previous=select.value,counts=new Map();
  for(const item of sourceRows()){const host=safeLink(item).hostname;counts.set(host,(counts.get(host)||0)+1)}
  const option=document.createElement("option");option.value="";option.textContent="All websites";select.replaceChildren(option);
  for(const [host,count] of [...counts].sort(([a],[b])=>a.localeCompare(b))){
    const opt=document.createElement("option");opt.value=host;opt.textContent=host+" ("+count+")";select.append(opt)
  }
  select.value=counts.has(previous)?previous:"";
}
function clearSources(){
  el("source-list").replaceChildren();el("sources-count").textContent="";
  if(el("sources-dialog").open)el("sources-dialog").close();
}
function prepareSiteDraft(host){
  // A new draft starts without the previous query or any stale operators.
  const draft=localSearchTools.siteDraft(host);
  if(draft===null)return;
  el("sources-dialog").close();buttons.find(b=>b.dataset.scope==="web").click();
  el("q").value=draft;el("q").dispatchEvent(new Event("input"));el("q").focus();
}
function openSources(){
  const rows=localSearchTools.sourceSummary(last);
  if(!rows.length)return;
  const container=el("source-list");container.replaceChildren();
  el("sources-count").textContent=rows.length+" websites · "+rows.reduce((n,x)=>n+x.total,0)+" results";
  for(const item of rows){
    const row=document.createElement("section");row.className="source-row";
    const name=document.createElement("h3");name.textContent=item.host;
    const detail=document.createElement("p");detail.textContent=item.total+" results · Web "+item.web+" · Library "+item.library;
    const actions=document.createElement("div");actions.className="source-actions";
    const filter=document.createElement("button");filter.type="button";filter.textContent="Filter results";filter.setAttribute("aria-label","Filter results from "+item.host);
    filter.addEventListener("click",()=>{
      el("filter").value="all";refreshDomains();el("result-domain").value=item.host;
      el("result-find").value="";el("result-action-status").textContent="";render();el("sources-dialog").close();
      el("result-domain").focus();
    });
    actions.append(filter);
    if(item.web&&localSearchTools.siteDraft(item.host)!==null){
      const draft=document.createElement("button");draft.type="button";draft.textContent="Draft site search";draft.setAttribute("aria-label","Draft search for "+item.host);
      draft.addEventListener("click",()=>prepareSiteDraft(item.host));actions.append(draft);
    }
    row.append(name,detail,actions);container.append(row);
  }
  el("sources-dialog").showModal();
}
el("sources-open").addEventListener("click",openSources);
el("sources-close").addEventListener("click",()=>el("sources-dialog").close());
el("sources-dialog").addEventListener("close",()=>{if(!el("sources-dialog").open)clearSources()});
function resetResultOptions(){
  clearSources();el("sources-open").disabled=true;
  el("result-domain").replaceChildren(new Option("All websites",""));
  el("result-domain").value="";el("result-action-status").textContent="";el("save-visible").disabled=true;
}
function visibleRows(){
  const term=el("result-find").value.trim().toLocaleLowerCase(),host=el("result-domain").value;
  const rows=sourceRows().filter(item=>(!host||safeLink(item).hostname===host)&&(!term||[item.title,item.domain,item.snippet].some(x=>typeof x==="string"&&x.toLocaleLowerCase().includes(term))));

  const order=el("result-sort").value;
  if(order==="title"||order==="domain")rows.sort((a,b)=>String(a[order]||"").localeCompare(String(b[order]||"")));
  if(order==="newest")rows.sort((a,b)=>String(b.media?.publication_day||"").localeCompare(String(a.media?.publication_day||"")));
  return rows;
}
function render(){
  el("results").replaceChildren();el("results").dataset.layout=el("result-layout").value;
  const order=el("result-sort").value,rows=visibleRows();
  let visible=0;
  for(const item of rows){
    const url=safeLink(item);if(!url)continue;visible++;

    const article=document.createElement("article");article.className="result";
    const domain=document.createElement("div");domain.className="domain";domain.textContent=item.domain+((item.sources||[item.source]).includes("library")?" · Public library":"");
    if(item.media&&["images","videos"].includes(item.media.kind)){
      const tile=document.createElement("button");tile.type="button";tile.className="media-tile";
      tile.setAttribute("aria-label","Inspect "+item.media.kind+" result: "+item.title);
      const label=document.createElement("strong");label.textContent=item.media.kind==="images"?"Image":"Video";
      const info=document.createElement("span");info.textContent=item.media.kind==="images"?(item.media.resolution||"Image details"):(item.media.duration||"Video details");
      const note=document.createElement("small");note.textContent="Remote media not loaded";
      tile.append(label,info,note);tile.addEventListener("click",()=>showDetail(item,url));article.append(tile);
    }
    const a=document.createElement("a");a.href=url.href;a.textContent=item.title;a.rel="noopener noreferrer";a.target="_blank";
    const p=document.createElement("p");p.textContent=item.snippet;
    article.append(domain,a,p);
    if(item.media&&["images","videos","news"].includes(item.media.kind)){
      const meta=document.createElement("p");meta.className="media-meta";
      const fields=[{images:"Image",videos:"Video",news:"News"}[item.media.kind],item.media.resolution,item.media.img_format,item.media.duration,item.media.author,item.media.publication_day||item.media.pubdate].filter(x=>typeof x==="string"&&x.length);
      meta.textContent=fields.join(" · ");article.append(meta);
    }
    const actions=document.createElement("div");actions.className="result-actions";
    const save=document.createElement("button");save.type="button";
    function updateSave(){const selected=savedItems.has(url.href);save.textContent=selected?"Saved":"Save";save.setAttribute("aria-pressed",String(selected));save.setAttribute("aria-label",(selected?"Remove saved result: ":"Save result: ")+item.title)}
    updateSave();save.addEventListener("click",()=>{
      if(savedItems.has(url.href))removeSaved(url.href);
      else if(savedItems.size<MAX_SAVED)savedItems.set(url.href,{title:item.title});
      else{el("visible-count").textContent="Collection limit reached (50). Remove a saved result first.";return}
      updateSave();renderSaved();
    });
    const details=document.createElement("button");details.type="button";details.textContent="Details";details.setAttribute("aria-label","Details: "+item.title);details.addEventListener("click",()=>showDetail(item,url));
    const compare=document.createElement("button");compare.type="button";compare.className="compare-toggle";compare.dataset.resultUrl=url.href;
    compare.setAttribute("aria-label","Compare: "+item.title);
    compare.addEventListener("click",()=>{
      if(compareItems.has(url.href))compareItems.delete(url.href);
      else if(compareItems.size>=MAX_COMPARE){el("compare-status").classList.remove("sr");el("compare-status").textContent="Compare up to three results. Remove one first.";return}
      else compareItems.set(url.href,{title:String(item.title||"").slice(0,300),domain:url.hostname,snippet:String(item.snippet||"").slice(0,1000),source:(item.sources||[item.source]).map(s=>s==="library"?"Public library":"Web").join(", ")});
      el("compare-status").classList.add("sr");el("compare-status").textContent=compareItems.size+" results selected for comparison.";syncComparison();
    });
    actions.append(save,compare,details);article.append(actions);el("results").append(article);
  }
  el("visible-count").textContent=last.length?visible+" of "+last.length+" current-page results"+(order==="newest"?" · Dated news first":""):"";
  el("save-visible").disabled=!visible;el("sources-open").disabled=!last.length;syncComparison();
  if(last.length&&!el("results").children.length){const p=document.createElement("p");p.textContent="No results in this filter.";el("results").append(p)}
}
el("filter").addEventListener("change",()=>{refreshDomains();el("result-action-status").textContent="";render()});
el("result-domain").addEventListener("change",()=>{el("result-action-status").textContent="";render()});
el("reset-result-filters").addEventListener("click",()=>{el("filter").value="all";el("result-find").value="";el("result-domain").value="";refreshDomains();el("result-action-status").textContent="";render()});
el("save-visible").addEventListener("click",()=>{
  const items=visibleRows().map(item=>({url:safeLink(item).href,title:item.title}));
  if(!items.length)return;
  try{
    const merged=mergeSearchCollection(savedItems,items),added=merged.size-savedItems.size;
    savedItems.clear();for(const [url,item] of merged)savedItems.set(url,item);
    renderSaved();render();el("result-action-status").textContent=added+" visible links saved.";
  }catch{el("result-action-status").textContent="Cannot save this batch. Collection limit is 50 valid links; nothing added."}
});
el("result-find").addEventListener("input",()=>{el("result-action-status").textContent="";render()});el("result-sort").addEventListener("change",render);el("result-layout").addEventListener("change",render);
async function run(params,remember=false){
  const captureRecent=remember&&recentEnabled,historyGeneration=recentEpoch;
  if(controller)controller.abort();
  const current=new AbortController();controller=current;
  clearComparison();
  document.body.dataset.results="true";el("status").textContent="Searching…";el("results").replaceChildren();el("pages").hidden=true;el("filter-label").hidden=true;el("result-controls").hidden=true;el("result-find").value="";el("result-sort").value=defaultSort;last=[];resetResultOptions();el("suggestions").replaceChildren();el("suggestions").hidden=true;
  try{
    const response=await fetch("/api/v1/search",{method:"POST",headers:{"Content-Type":"application/json",...(accessKey?{"Authorization":"Bearer "+accessKey}:{})},body:JSON.stringify(params),signal:current.signal,cache:"no-store"});
    const data=await response.json();if(controller!==current)return;
    if(response.status===401){clearRecent(true);if(el("recent-dialog").open)el("recent-dialog").close();clearOfflineTools();if(el("tools-dialog").open)el("tools-dialog").close();collectionEpoch++;accessKey="";savedItems.clear();annotations.clear();clearAnnotation();resetSavedView();renderSaved();el("access").hidden=false;el("access").textContent="Preview access";el("status").textContent="Enter the preview access key, then search again.";el("access-dialog").showModal();return}
    if(!data.sources){el("status").textContent=data.error||"Search unavailable.";return}
    const unavailable=Object.entries(data.sources).filter(([,s])=>s!=="ok").map(([s])=>s==="library"?"Public library":"Web");
    if(response.status===503){el("status").textContent="Search unavailable. Try again."+(unavailable.length?" Unavailable sources: "+unavailable.join(", ")+".":"");return}
    last=data.results;
    if(response.ok&&captureRecent&&recentEnabled&&historyGeneration===recentEpoch){recentEntries=localSearchTools.rememberRecent(recentEntries,params.q,params.scope);renderRecent()}
    el("result-controls").hidden=!last.length;el("filter").value="all";el("filter-label").hidden=params.scope!=="all"||!last.length;refreshDomains();render();
    el("status").textContent=(last.length?last.length+" results":"No results")+(unavailable.length?" · Limited availability: "+unavailable.join(", "):"");
    if(last.length||params.page>1){el("pages").hidden=false;el("page").textContent="Page "+params.page;el("prev").disabled=params.page===1;el("next").disabled=params.page===10||!last.length}
  }catch(e){if(e.name!=="AbortError"&&controller===current)el("status").textContent="Search unavailable. Try again."}finally{if(controller===current)controller=null}
}
el("search").addEventListener("submit",e=>{e.preventDefault();page=1;active={q:el("q").value.trim(),scope,safe:Number(el("safe").value),page,confirm_upstream:scope!=="library"&&el("consent").checked,...(el("period").value?{time_range:el("period").value}:{}),...(el("language").value?{language:el("language").value}:{})};run(active,true)});
for(const [id,delta] of [["prev",-1],["next",1]])el(id).addEventListener("click",()=>{if(active){page=Math.max(1,Math.min(10,page+delta));active={...active,page};run(active)}});
// Keep keyboard focus within the active modal. Native Escape closes it.
for(const dialog of document.querySelectorAll("dialog"))dialog.addEventListener("keydown",e=>{
  if(e.key!=="Tab"||e.defaultPrevented||e.ctrlKey||e.altKey||e.metaKey)return;
  const stops=[...dialog.querySelectorAll("button, input, select, textarea, a[href], [tabindex]")]
    .filter(n=>!n.disabled&&n.tabIndex>=0&&n.getClientRects().length>0);
  if(!stops.length)return;
  const first=stops[0],last=stops.at(-1),focused=document.activeElement;
  if(e.shiftKey&&focused===first){e.preventDefault();last.focus()}
  else if(!e.shiftKey&&focused===last){e.preventDefault();first.focus()}
});
document.addEventListener("keydown",e=>{
  const target=e.target;
  if(e.defaultPrevented||e.repeat||e.isComposing||e.ctrlKey||e.metaKey||e.getModifierState("AltGraph")||target?.isContentEditable||["INPUT","SELECT","TEXTAREA"].includes(target?.tagName)||document.querySelector("dialog[open]"))return;
  // No unmodified printable-character shortcuts (WCAG 2.2 SC 2.1.4).
  if(e.altKey&&!e.shiftKey&&["q","k","l","w","s"].includes(e.key.toLowerCase())){
    e.preventDefault();const key=e.key.toLowerCase();
    if(key==="q")el("q").focus();
    else if(key==="k")el("shortcuts").click();
    else if(key==="s")el("saved").click();
    else buttons.find(b=>b.dataset.scope===(key==="l"?"library":"web"))?.click();
  }
});
