import {spawn} from "node:child_process";
import {mkdtempSync,rmSync,writeFileSync,readFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import assert from "node:assert/strict";
const pause=ms=>new Promise(r=>setTimeout(r,ms));
const profile=mkdtempSync(join(tmpdir(),"gc-search-chrome-"));
let fixture,browser,ws;
function line(stream,regex,stage){
  return new Promise((resolve,reject)=>{
    let buffer="";
    const timeout=setTimeout(()=>{stream.off("data",listen);reject(Error(stage+" startup timeout"))},30000);
    function listen(chunk){buffer+=String(chunk);const m=buffer.match(regex);if(m){clearTimeout(timeout);stream.off("data",listen);resolve(m[1])}}
    stream.on("data",listen)
  })
}
try{
  fixture=spawn("python3",["-u","tests/browser_fixture.py"],{env:{...process.env,PYTHONPATH:".",PYTHONDONTWRITEBYTECODE:"1"},stdio:["ignore","pipe","pipe"]});
  const port=await line(fixture.stdout,/^(\d+)\s*$/m,"Python fixture");
  const args=["--headless","--disable-gpu","--no-first-run","--no-default-browser-check","--disable-background-networking","--disable-sync","--disable-component-update","--remote-debugging-address=127.0.0.1","--remote-debugging-port=0","--user-data-dir="+profile,"about:blank"];
  browser=process.env.CHROME_FLATPAK==="1"?spawn("flatpak",["run","com.google.Chrome",...args],{stdio:["ignore","ignore","pipe"]}):spawn(process.env.CHROME_BIN||"google-chrome",args,{stdio:["ignore","ignore","pipe"]});
  const dev=await line(browser.stderr,/DevTools listening on ws:\/\/127\.0\.0\.1:(\d+)\//,"Chrome");
  const targets=await (await fetch("http://127.0.0.1:"+dev+"/json/list")).json();
  const target=targets.find(x=>x.type==="page");assert(target);
  ws=new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{ws.addEventListener("open",resolve,{once:true});ws.addEventListener("error",reject,{once:true})});
  let id=0;
  const pending=new Map();
  ws.addEventListener("message",e=>{const m=JSON.parse(e.data);if(pending.has(m.id)){const [res,rej]=pending.get(m.id);pending.delete(m.id);m.error?rej(Error(m.error.message)):res(m.result)}});
  function cdp(method,params={}){return new Promise((resolve,reject)=>{const n=++id;pending.set(n,[resolve,reject]);ws.send(JSON.stringify({id:n,method,params}))})}
  async function evaluate(expression){const r=await cdp("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error("browser evaluation failed");return r.result.value}
  async function wait(expression){for(let i=0;i<50;i++){if(await evaluate(expression))return;await pause(100)}throw Error("UI condition not reached: "+expression)}
  const baseline=readFileSync(join(process.env.W,"baseline.css"),"utf8"),candidate=readFileSync("web/app.css","utf8");
  await cdp("DOM.enable");await cdp("CSS.enable");
  let styleId;
  ws.addEventListener("message",e=>{const m=JSON.parse(e.data);if(m.method==="CSS.styleSheetAdded"&&m.params.header.sourceURL.endsWith("/app.css"))styleId=m.params.header.styleSheetId});
  const measure=()=>evaluate(`Array.from(document.querySelectorAll("*")).filter(e=>e.getClientRects().length).map(e=>{const s=getComputedStyle(e),r=e.getBoundingClientRect();return [e.tagName,e.id,e.className?.baseVal??e.className,[r.x,r.y,r.width,r.height],Array.from(s).map(k=>[k,s.getPropertyValue(k)])]})`);
  let checks=0;
  async function capture(name,width,height){
    await cdp("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:width<600});
    await pause(120);assert(styleId);
    await cdp("CSS.setStyleSheetText",{styleSheetId:styleId,text:baseline});
    await pause(450);const before=await measure();
    const original=await cdp("Page.captureScreenshot",{format:"png",captureBeyondViewport:false});
    await cdp("CSS.setStyleSheetText",{styleSheetId:styleId,text:candidate});
    await pause(450);const after=await measure();
    const png=await cdp("Page.captureScreenshot",{format:"png",captureBeyondViewport:false});
    assert.equal(after.length,before.length,name+" node count");
    for(let i=0;i<after.length;i++)if(JSON.stringify(after[i])!==JSON.stringify(before[i])){
      const differences=after[i][4].filter((v,j)=>JSON.stringify(v)!==JSON.stringify(before[i][4][j]));
      throw Error(name+" "+JSON.stringify(after[i].slice(0,4))+" vs "+JSON.stringify(before[i].slice(0,4))+" changed: "+JSON.stringify(differences.slice(0,12)));
    }
    if(png.data!==original.data){
      writeFileSync(join(process.env.W,name+"-baseline.png"),Buffer.from(original.data,"base64"));
      writeFileSync(join(process.env.W,name+"-candidate.png"),Buffer.from(png.data,"base64"));
      console.log("PIXEL DIFFERENCE",name);
    }
    assert(await evaluate("document.documentElement.scrollWidth<=innerWidth"));
    writeFileSync(join(process.env.W,name+".png"),Buffer.from(png.data,"base64"));
    checks+=after.length;console.log("MATCH",name,after.length,"visible nodes",width,height);
  }
  await cdp("Page.navigate",{url:"http://127.0.0.1:"+port});
  await wait('document.readyState==="complete" && !!document.getElementById("q") && !document.getElementById("access").hidden');
  await capture("home-desktop",1440,900);await capture("home-mobile",390,844);await capture("home-narrow",320,568);
  await evaluate('document.getElementById("q").value="synthetic-density";document.querySelector("[data-scope=all]").click();document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("access-dialog").open');
  await capture("access-narrow",320,568);
  await evaluate('document.getElementById("access-key").value="synthetic-browser-fixture-key-not-secret";document.querySelector("#access-form button[type=submit]").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("results").children.length===20');
  await capture("results-desktop",1440,900);await capture("results-mobile",390,844);
  await evaluate('document.getElementById("result-controls").open=true');
  await capture("options-narrow",320,568);
  await evaluate('document.getElementById("sources-open").click()');await capture("sources-narrow",320,568);
  await evaluate('document.getElementById("sources-close").click();Array.from(document.querySelectorAll(".compare-toggle")).slice(0,3).forEach(b=>b.click());document.getElementById("compare-ready").click()');
  await capture("compare-desktop",1440,900);await capture("compare-mobile",390,844);
  await evaluate('document.getElementById("compare-close").click();document.getElementById("save-visible").click();document.getElementById("saved").click()');
  await capture("saved-mobile",390,844);
  await evaluate('document.querySelector(".saved-row-actions button:last-child").click();document.getElementById("annotation-note").value="Synthetic research note"');
  await capture("annotation-narrow",320,568);
  await evaluate('document.querySelector("#annotation-form button[type=submit]").click();document.getElementById("saved-close").click();document.getElementById("tools-open").click()');
  await capture("offline-mobile",390,844);
  await evaluate('document.getElementById("tools-close").click();document.getElementById("recent-open").click()');
  await capture("recent-off-mobile",390,844);
  await evaluate('document.getElementById("recent-enabled").click();document.getElementById("recent-close").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("recent-open").textContent==="Recent searches (1)"');
  await evaluate('document.getElementById("theme").click();document.getElementById("recent-open").click()');
  await capture("recent-dark-narrow",320,568);
  await evaluate('document.getElementById("recent-close").click();document.getElementById("settings").click()');
  await capture("settings-dark",390,844);
  console.log("PASS",checks,"visible node style and geometry comparisons; 16 captures compared");

}finally{
  if(ws?.readyState===WebSocket.OPEN){try{ws.send(JSON.stringify({id:999999,method:"Browser.close"}));await pause(500)}catch{}}
  ws?.close();browser?.kill();fixture?.kill();
  await pause(500);
  try{rmSync(profile,{recursive:true,force:true})}catch{}
}
