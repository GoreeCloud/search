"use strict";
// Only explicitly opted-in, fixed-choice settings may persist.
window.searchPrefs={
 normalize(x){
   if(!x||typeof x!=="object"||!["light","dark"].includes(x.theme)||![1,2].includes(x.safe)||!["web","news","images","videos","library","all"].includes(x.scope))return null;
   const result={theme:x.theme,safe:x.safe,scope:x.scope};
   const layouts=["standard","compact","gallery"],sorts=["rank","title","domain","newest"];
   const languages=["","all","en","en-US","en-GB","en-CA","en-AU","es","es-ES","es-MX","fr","fr-CA","de","it","pt","pt-BR","ja","ko","zh-CN","zh-TW"];
   result.layout=layouts.includes(x.layout)?x.layout:"standard";
   result.sort=sorts.includes(x.sort)?x.sort:"rank";
   result.language=result.scope!=="library"&&languages.includes(x.language)?x.language:"";
   result.period=result.scope!=="library"&&["","day","month","year"].includes(x.period)?x.period:"";
   result.suggestions=typeof x.suggestions==="boolean"?x.suggestions:true;
   return result;
 },
 read(){try{return this.normalize(JSON.parse(localStorage.getItem("gc-search-preferences")||"null"))}catch{return null}},
 save(value){try{const x=this.normalize(value);if(!x)return false;localStorage.setItem("gc-search-preferences",JSON.stringify(x));return true}catch{return false}},
 clear(){try{localStorage.removeItem("gc-search-preferences");return true}catch{return false}}
};
