"use strict";
// Same rational constants as the CLI and MCP; no evaluation or network.
window.convertLocal=function(expression){
  if(typeof expression!=="string"||expression.length>80)return null;
  const match=expression.match(/^\s*(-?[0-9]{1,12}(?:\.[0-9]{1,8})?)\s+([a-z_]{1,8})\s+(?:to|in)\s+([a-z_]{1,8})\s*$/i);
  if(!match)return null;
  const source=match[2].toLowerCase(),target=match[3].toLowerCase();
  const a=Object.hasOwn(localUnitDefinitions,source)?localUnitDefinitions[source]:null;
  const b=Object.hasOwn(localUnitDefinitions,target)?localUnitDefinitions[target]:null;
  if(!a||!b||a[0]!==b[0])return null;
  function rational(s){
    if(s.includes("/"))return s.split("/").map(BigInt);
    const negative=s.startsWith("-"),[whole,frac=""]=s.replace(/^-/,"").split(".");
    return [BigInt(whole+frac)*(negative?-1n:1n),10n**BigInt(frac.length)];
  }
  const add=(x,y)=>[x[0]*y[1]+y[0]*x[1],x[1]*y[1]];
  const mul=(x,y)=>[x[0]*y[0],x[1]*y[1]];
  const negate=x=>[-x[0],x[1]];
  const base=add(mul(rational(match[1]),rational(a[1])),rational(a[2]));
  if(a[0]==="temperature"&&add(base,rational("273.15"))[0]<0n)return null;
  const scale=rational(b[1]),value=mul(add(base,negate(rational(b[2]))),[scale[1],scale[0]]);
  const precision=1000000000000n,n=value[0]*precision/value[1],abs=n<0n?-n:n;
  const fraction=String(abs%precision).padStart(12,"0").replace(/0+$/,"");
  return {expression:expression.trim(),result:(n<0n?"-":"")+String(abs/precision)+(fraction?"."+fraction:""),unit:target,approximate:n*value[1]!==value[0]*precision};
};
