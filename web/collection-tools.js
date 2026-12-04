"use strict";
// Imported links are inert until an explicit user click. No fetch or storage.
window.parseSearchCollection=function(text){
  if(typeof text!=="string"||new TextEncoder().encode(text).length>262144)throw Error("Collection too large.");
  const data=JSON.parse(text);
  const exact=(obj,keys)=>obj!==null&&typeof obj==="object"&&!Array.isArray(obj)&&Object.keys(obj).length===keys.length&&keys.every(k=>Object.hasOwn(obj,k));
  if(!exact(data,["format","results"])||data.format!=="goreecloud-search-collection-v1"||!Array.isArray(data.results)||data.results.length>50)throw Error("Invalid collection.");
  const items=new Map();
  for(const item of data.results){
    if(!exact(item,["url","title"])||typeof item.url!=="string"||item.url.length>2048||/[\u0000-\u0020\u007f\\]/.test(item.url)||typeof item.title!=="string"||!item.title.trim()||item.title.length>300||/[\p{Cc}\p{Cf}\p{Cs}]/u.test(item.title))throw Error("Invalid collection entry.");
    const url=new URL(item.url);
    if(!["http:","https:"].includes(url.protocol)||url.username||url.password)throw Error("Unsafe link.");
    if(!items.has(url.href))items.set(url.href,{title:item.title});
  }
  return items;
};

// Atomic local batch addition. Existing titles and order win; reject overflow
// before mutation. Only the versioned title/URL collection fields are accepted.
window.mergeSearchCollection=function(existing, incoming){
  const parsed=window.parseSearchCollection(JSON.stringify({format:"goreecloud-search-collection-v1",results:incoming}));
  const merged=new Map(existing);
  for(const [url,item] of parsed)if(!merged.has(url))merged.set(url,item);
  if(merged.size>50)throw Error("Collection limit reached.");
  return merged;
};
window.searchCollectionText=function(items){
  const parsed=window.parseSearchCollection(JSON.stringify({format:"goreecloud-search-collection-v1",results:[...items].map(([url,item])=>({url,title:item.title}))}));
  return [...parsed].map(([url,item])=>item.title+"\n"+url).join("\n\n")+"\n";
};

// View-only ordering/filtering; original collection and export order remain intact.
window.filterSavedCollection=function(items,term="",order="added"){
  const needle=String(term).slice(0,100).trim().toLocaleLowerCase();
  const rows=[...items].filter(([url,item])=>[item.title,new URL(url).hostname].some(s=>s.toLocaleLowerCase().includes(needle)));
  if(order==="title")rows.sort((a,b)=>a[1].title.localeCompare(b[1].title));
  if(order==="domain")rows.sort((a,b)=>new URL(a[0]).hostname.localeCompare(new URL(b[0]).hostname)||a[1].title.localeCompare(b[1].title));
  return rows;
};
