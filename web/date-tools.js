"use strict";
window.dateCalculate=function(expression){
  if(typeof expression!=="string"||expression.length>80)return null;
  const text=expression.trim();
  const diff=text.match(/^days between ([0-9]{4}-[0-9]{2}-[0-9]{2}) and ([0-9]{4}-[0-9]{2}-[0-9]{2})$/i);
  const add=text.match(/^([0-9]{4}-[0-9]{2}-[0-9]{2}) ([+-]) ([0-9]{1,5}) days?$/i);
  const day=86400000;
  function parse(s){
    const [y,m,d]=s.split("-").map(Number);
    if(y<1)return null;
    const date=new Date(0);date.setUTCFullYear(y,m-1,d);
    return date.getUTCFullYear()===y&&date.getUTCMonth()===m-1&&date.getUTCDate()===d?date.getTime():null;
  }
  if(diff){const a=parse(diff[1]),b=parse(diff[2]);if(a===null||b===null)return null;return {expression:text,result:String((b-a)/day),unit:"days"}}
  if(add){const a=parse(add[1]),n=Number(add[3]);if(a===null||n>36600)return null;
    const date=new Date(a+(add[2]==="+"?n:-n)*day);
    if(date.getUTCFullYear()<1||date.getUTCFullYear()>9999)return null;
    return {expression:text,result:date.toISOString().slice(0,10),unit:"date"};
  }
  return null;
};
