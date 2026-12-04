"use strict";
// Explicit local calculation, no network, no query history or eval.
window.localSearchTools={
 calc(text){
  if(typeof text!=="string"||text.length>80)return null;
  const m=text.match(/^[ \t]*(-?[0-9]{1,12}(?:\.[0-9]{1,8})?)[ \t]*([+*/-])[ \t]*(-?[0-9]{1,12}(?:\.[0-9]{1,8})?)[ \t]*$(?![\s\S])/);
  const percent=text.match(/^[ \t]*(-?[0-9]{1,12}(?:\.[0-9]{1,8})?)[ \t]*%[ \t]+of[ \t]+(-?[0-9]{1,12}(?:\.[0-9]{1,8})?)[ \t]*$(?![\s\S])/i);
  if(!m&&!percent)return null;
  const scale=100000000n;
  const parse=s=>{const neg=s.startsWith("-");const [a,b=""]=s.replace(/^-/,"").split(".");return (BigInt(a)*scale+BigInt(b.padEnd(8,"0")))*(neg?-1n:1n)};
  let n,den;
  if(percent){n=parse(percent[1])*parse(percent[2]);den=100n*scale*scale}
  else{
    const a=parse(m[1]),b=parse(m[3]);
    if(m[2]==="+"){n=a+b;den=scale}
    else if(m[2]==="-"){n=a-b;den=scale}
    else if(m[2]==="*"){n=a*b;den=scale*scale}
    else {if(b===0n)return null;n=a;den=b}
  }
  const neg=(n<0n)!==(den<0n);n=n<0n?-n:n;den=den<0n?-den:den;
  let out=String(n/den),rem=n%den,frac="";
  for(let i=0;i<16&&rem;i++){rem*=10n;frac+=String(rem/den);rem%=den}
  return {expression:text.trim(),result:(neg&&(out!=="0"||/[1-9]/.test(frac))?"-":"")+out+(frac.replace(/0+$/,"")?"."+frac.replace(/0+$/,""):""),approximate:rem!==0n};
 },
 suggestions(prefix,items,scope="web"){
  const q=prefix.trim().toLocaleLowerCase();if(q.length<2||q.length>100)return [];
  if(q.startsWith("site:")&&!["library","all"].includes(scope)){
    const needle=q.slice(5);
    if(!/^[a-z0-9.-]*$/.test(needle))return [];
    return [...new Set(items.filter(i=>(i.sources||[i.source]).includes("web")).map(i=>i.domain).filter(d=>typeof d==="string"&&d.length<=95&&/^(?:[a-z0-9-]+\.)+[a-z]{2,63}$/.test(d)&&d.startsWith(needle)))].slice(0,5).map(d=>"site:"+d);
  }
  const seen=new Set(),result=[];
  for(const item of items){
    const title=item.title;if(typeof title!=="string"||title.length>100)continue;
    const key=title.toLocaleLowerCase();if(seen.has(key)||!key.startsWith(q))continue;
    seen.add(key);result.push(title);if(result.length===5)break;
  }
  return result;
 }
};


// Offline-only analysis. Words are whitespace-delimited tokens, not linguistic
// segmentation; characters count Unicode code points rather than graphemes.
window.localSearchTools.textStats=function(text){
  if(typeof text!=="string"||text.length>8192)return null;
  const normalized=text.replace(/\r\n?/g,"\n");
  return {characters:[...normalized].length,words:normalized.trim()?normalized.trim().split(/\s+/u).length:0,lines:normalized?normalized.split("\n").length:0,bytes:new TextEncoder().encode(normalized).length};
};


// Summarize only already loaded HTTP(S) destinations, never retrieve them.
window.localSearchTools.sourceSummary=function(items){
  const hosts=new Map();
  for(const item of items){
    let url;try{url=new URL(item.url)}catch{continue}
    if(!["http:","https:"].includes(url.protocol)||url.username||url.password)continue;
    const host=url.hostname,entry=hosts.get(host)||{host,total:0,web:0,library:0};
    const sources=item.sources||[item.source];
    entry.total++;if(sources.includes("web"))entry.web++;if(sources.includes("library"))entry.library++;
    hosts.set(host,entry);
  }
  return [...hosts.values()].sort((a,b)=>b.total-a.total||a.host.localeCompare(b.host));
};
// Explicit site draft: replace no arbitrary operators and never submit.
window.localSearchTools.siteDraft=function(host,query=""){
  if(typeof host!=="string"||host.length>100||!/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(host))return null;
  if(typeof query!=="string"||/[\p{Cc}\p{Cf}\p{Cs}]/u.test(query)||/(?:^|\s|["'])-?site:/i.test(query))return null;
  const draft="site:"+host+(query.trim()?" "+query.trim():" ");
  return draft.length<=400?draft:null;
};


// Only an explicit successful search submission is eligible for the recent list.
// Query and scope only: no credentials, consent, results, timestamps or filters.
window.localSearchTools.rememberRecent=function(entries,query,scope){
  if(typeof query!=="string"||query.length>400||!query.trim()||/[\p{Cc}\p{Cf}\p{Cs}]/u.test(query)||!["web","news","images","videos","library","all"].includes(scope))return entries.slice();
  const q=query.trim();
  return [{q,scope},...entries.filter(item=>item.q!==q||item.scope!==scope)].slice(0,20);
};
