"use strict";
// Explicit local calculation, no network, no query history or eval.
window.localSearchTools={
 calc(text){
  if(text.length>80)return null;
  const m=text.match(/^\s*(-?\d{1,12}(?:\.\d{1,8})?)\s*([+*/-])\s*(-?\d{1,12}(?:\.\d{1,8})?)\s*$/);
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
 suggestions(prefix,items){
  const q=prefix.trim().toLocaleLowerCase();if(q.length<2||q.length>100)return [];
  return [...new Set(items.map(i=>i.title).filter(t=>typeof t==="string"&&t.length<=100&&t.toLocaleLowerCase().startsWith(q)))].slice(0,5);
 }
};
