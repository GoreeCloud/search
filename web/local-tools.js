"use strict";
// Explicit local calculation, no network, no query history or eval.
window.localSearchTools={
 calc(text){
  if(typeof text!=="string"||text.length>80)return null;
  const m=text.match(/^[ \t]*(-?[0-9]{1,12}(?:\.[0-9]{1,8})?)[ \t]*([+*/-])[ \t]*(-?[0-9]{1,12}(?:\.[0-9]{1,8})?)[ \t]*$(?![\s\S])/);
  if(!m)return null;
  // Use BigInt scaled integers for exact finite decimal +, -, *.
  const scale=100000000n;
  const parse=s=>{const neg=s.startsWith("-");const [a,b=""]=s.replace(/^-/,"").split(".");return (BigInt(a)*scale+BigInt(b.padEnd(8,"0")))*(neg?-1n:1n)};
  const a=parse(m[1]),b=parse(m[3]);let n,den;
  if(m[2]==="+"){n=a+b;den=scale}
  else if(m[2]==="-"){n=a-b;den=scale}
  else if(m[2]==="*"){n=a*b;den=scale*scale}
  else {if(b===0n)return null;n=a;den=b}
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
