"use strict";
// Only these explicitly opted-in settings may persist. Never store query, key or consent.
window.searchPrefs={
 read(){try{const x=JSON.parse(localStorage.getItem("gc-search-preferences")||"null");
   if(x&&["light","dark"].includes(x.theme)&&[1,2].includes(x.safe)&&["web","news","images","videos","library","all"].includes(x.scope))return x
 }catch{}return null},
 save(theme,safe,scope){try{localStorage.setItem("gc-search-preferences",JSON.stringify({theme,safe,scope}));return true}catch{return false}},
 clear(){try{localStorage.removeItem("gc-search-preferences");return true}catch{return false}}
};
