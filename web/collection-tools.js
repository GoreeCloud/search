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
