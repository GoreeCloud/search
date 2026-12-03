import {spawn} from "node:child_process";
import {mkdtempSync,rmSync} from "node:fs";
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
  await cdp("Emulation.setDeviceMetricsOverride",{width:390,height:844,deviceScaleFactor:1,mobile:true});
  await cdp("Page.navigate",{url:"http://127.0.0.1:"+port});
  await wait('document.readyState==="complete" && !!document.getElementById("q")');
  assert.equal(await evaluate('document.title'),"GoreeCloud Search");
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'),true);
  await evaluate('document.getElementById("q").value="fixture";document.querySelector("#search button[type=submit]").click()');
  assert.equal(await evaluate('document.getElementById("consent").validity.valueMissing'),true);
  assert.equal(await evaluate('document.getElementById("results").children.length'),0);
  await evaluate('document.querySelector("[data-scope=all]").click();document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("access-dialog").open');
  assert.match(await evaluate('document.getElementById("status").textContent'),/preview access key/);
  await evaluate('document.getElementById("access-key").value="synthetic-browser-fixture-key-not-secret";document.querySelector("#access-form button[type=submit]").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("results").children.length===2');
  assert.match(await evaluate('document.getElementById("status").textContent'),/Limited availability/);
  const resourceCount=await evaluate('performance.getEntriesByType("resource").length');
  await evaluate('document.querySelector(".result-actions button").click()');
  assert.equal(await evaluate('document.getElementById("saved").textContent'),"Saved (1)");
  await evaluate('document.getElementById("saved").click()');
  assert.equal(await evaluate('document.getElementById("saved-dialog").open'),true);
  assert.match(await evaluate('document.getElementById("saved-items").textContent'),/Synthetic web result/);
  // Intercept only the local download boundary; inspect exact generated Blob.
  const exported=await evaluate('(async()=>{let blob;const old=URL.createObjectURL,click=HTMLAnchorElement.prototype.click;try{URL.createObjectURL=b=>{blob=b;return "blob:fixture"};HTMLAnchorElement.prototype.click=function(){};document.getElementById("saved-export").click();return JSON.parse(await blob.text())}finally{URL.createObjectURL=old;HTMLAnchorElement.prototype.click=click}})()');
  assert.deepEqual(exported,{format:"goreecloud-search-collection-v1",results:[{url:"https://example.org/fixture",title:"Synthetic web result"}]});
  const importCount=await evaluate('performance.getEntriesByType("resource").length');
  await evaluate('(()=>{const dt=new DataTransfer();dt.items.add(new File([JSON.stringify({format:"goreecloud-search-collection-v1",results:[{url:"https://example.org/fixture",title:"Duplicate"},{url:"https://example.org/imported",title:"Imported link"}]})],"fixture.json",{type:"application/json"}));const f=document.getElementById("saved-file");f.files=dt.files;f.dispatchEvent(new Event("change"))})()');
  await wait('document.getElementById("saved").textContent==="Saved (2)"');
  assert.match(await evaluate('document.getElementById("saved-items").textContent'),/Imported link/);
  assert.match(await evaluate('document.getElementById("saved-items").textContent'),/Synthetic web result/);
  await evaluate('(()=>{const dt=new DataTransfer();dt.items.add(new File([JSON.stringify({format:"goreecloud-search-collection-v1",results:[{url:"javascript:alert(1)",title:"Unsafe"}]})],"bad.json"));const f=document.getElementById("saved-file");f.files=dt.files;f.dispatchEvent(new Event("change"))})()');
  await wait('/Import rejected/.test(document.getElementById("saved-status").textContent)');
  assert.equal(await evaluate('document.getElementById("saved").textContent'),"Saved (2)");
  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),importCount);


  await evaluate('document.getElementById("saved-close").click();document.getElementById("result-find").value="example.net";document.getElementById("result-find").dispatchEvent(new Event("input"))');
  assert.equal(await evaluate('document.querySelectorAll(".result").length'),1);
  assert.match(await evaluate('document.getElementById("results").textContent'),/Synthetic library result/);
  await evaluate('document.getElementById("result-find").value="";document.getElementById("result-find").dispatchEvent(new Event("input"));document.getElementById("result-sort").value="title";document.getElementById("result-sort").dispatchEvent(new Event("change"))');
  assert.match(await evaluate('document.querySelector(".result a").textContent'),/library/);
  await evaluate('document.getElementById("result-layout").value="compact";document.getElementById("result-layout").dispatchEvent(new Event("change"))');
  assert.equal(await evaluate('getComputedStyle(document.querySelector(".result>p")).display'),"none");
  await evaluate('document.querySelector(".result-actions button:last-child").click()');
  assert.equal(await evaluate('document.getElementById("detail-dialog").open'),true);
  assert.match(await evaluate('document.getElementById("detail-snippet").textContent'),/Public fixture/);
  assert.equal(await evaluate('document.getElementById("detail-open").rel'),"noopener noreferrer");
  await evaluate('document.getElementById("detail-close").click();document.getElementById("result-layout").value="standard";document.getElementById("result-layout").dispatchEvent(new Event("change"))');

  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),resourceCount);
  assert.equal(await evaluate('sessionStorage.length'),0);
  assert.equal(await evaluate('localStorage.length'),0);
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'),true);

  await evaluate('document.getElementById("filter").value="library";document.getElementById("filter").dispatchEvent(new Event("change"))');
  assert.equal(await evaluate('document.getElementById("results").children.length'),1);
  assert.match(await evaluate('document.getElementById("results").textContent'),/Synthetic library result/);
  await evaluate('document.getElementById("theme").click()');
  assert.equal(await evaluate('document.body.dataset.gcTheme'),"dark");
  assert.equal(await evaluate('document.getElementById("brand").getAttribute("src")'),"/logo-dark.svg");
  await evaluate('document.getElementById("settings").click();document.getElementById("save-prefs").click()');
  assert.deepEqual(await evaluate('JSON.parse(localStorage.getItem("gc-search-preferences"))'),{theme:"dark",safe:2,scope:"all",layout:"standard",sort:"title",language:"",period:"",suggestions:true});
  await evaluate('document.getElementById("settings-close").click();document.getElementById("access").click();document.getElementById("lock").click()');
  assert.equal(await evaluate('document.getElementById("results").children.length'),0);
  assert.equal(await evaluate('document.getElementById("q").value'),"");
  assert.equal(await evaluate('document.getElementById("saved").textContent'),"Saved (0)");
  await evaluate('document.getElementById("q").value="fixture";document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("access-dialog").open');
  await evaluate('document.getElementById("access-key").value="synthetic-browser-fixture-key-not-secret";document.querySelector("#access-form button[type=submit]").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("results").children.length===2');
  await evaluate('document.getElementById("q").value="Synthetic";document.getElementById("q").dispatchEvent(new Event("input"))');
  assert.equal(await evaluate('document.getElementById("suggestions").children.length'),2);
  assert.equal(await evaluate('document.getElementById("consent").checked'),false);
  assert.equal(await evaluate('document.getElementById("pages").hidden'),true);
  await evaluate('document.getElementById("q").value="0.1 + 0.2";document.getElementById("q").dispatchEvent(new Event("input"));document.getElementById("calculate").click()');
  assert.equal(await evaluate('document.getElementById("calc-result").textContent'),"0.3");
  await evaluate('document.getElementById("q").value="1/3";document.getElementById("q").dispatchEvent(new Event("input"));document.getElementById("calculate").click()');
  assert.match(await evaluate('document.getElementById("calc-result").textContent'),/^≈ /);
  const localCount=await evaluate('performance.getEntriesByType("resource").length');
  await evaluate('document.getElementById("q").value="1 mi to km";document.getElementById("q").dispatchEvent(new Event("input"));document.getElementById("convert").click()');
  assert.equal(await evaluate('document.getElementById("conversion-result").textContent'),"1.609344 km");
  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),localCount);

  await cdp("Emulation.setDeviceMetricsOverride",{width:1280,height:800,deviceScaleFactor:1,mobile:false});
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'),true);
  assert.equal(await evaluate('document.querySelector(".result a").rel'),"noopener noreferrer");
  await evaluate('document.getElementById("q").value="synthetic-outage";document.getElementById("q").dispatchEvent(new Event("input"));document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  await wait('/Search unavailable/.test(document.getElementById("status").textContent)');
  assert.match(await evaluate('document.getElementById("status").textContent'),/Unavailable sources: Web, Public library/);
  assert.equal(await evaluate('document.getElementById("results").children.length'),0);
  assert.equal(await evaluate('document.getElementById("pages").hidden'),true);
  await evaluate('document.getElementById("q").value="fixture";document.getElementById("q").dispatchEvent(new Event("input"));document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.querySelectorAll(".result").length===2');
  await evaluate('document.querySelector(".result-actions button").click();window.dispatchEvent(new Event("pagehide"))');
  assert.equal(await evaluate('document.getElementById("saved").textContent'),"Saved (0)");
  assert.equal(await evaluate('document.getElementById("q").value'),"");
  assert.equal(await evaluate('document.querySelectorAll(".result").length'),0);
  await evaluate('document.getElementById("q").value="fixture";document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("access-dialog").open');
  await evaluate('document.getElementById("access-close").click();document.querySelector("[data-scope=web]").click();document.getElementById("q").value="research";document.getElementById("advanced").open=true;document.getElementById("exact-phrase").value="public records";document.getElementById("site-domain").value="example.org";document.getElementById("exclude-word").value="advertising";document.getElementById("file-type").value="pdf";document.getElementById("consent").checked=true');
  const advancedCount=await evaluate('performance.getEntriesByType("resource").length');
  await evaluate('document.getElementById("apply-advanced").click()');
  assert.equal(await evaluate('document.getElementById("q").value'),'research "public records" site:example.org -advertising filetype:pdf');
  assert.equal(await evaluate('document.getElementById("consent").checked'),false);
  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),advancedCount);
  await evaluate('document.querySelector("[data-scope=library]").click()');
  assert.equal(await evaluate('document.getElementById("advanced").hidden'),true);
  await evaluate('document.getElementById("q").blur();document.body.dispatchEvent(new KeyboardEvent("keydown",{key:"?",bubbles:true}))');
  assert.equal(await evaluate('document.getElementById("shortcuts-dialog").open'),true);
  await evaluate('document.getElementById("shortcuts-close").click();document.body.dispatchEvent(new KeyboardEvent("keydown",{key:"w",altKey:true,bubbles:true}))');
  assert.equal(await evaluate('document.querySelector("[data-scope=web]").getAttribute("aria-pressed")'),"true");
  assert.equal(await evaluate('document.getElementById("consent").checked'),false);
  await evaluate('document.body.dispatchEvent(new KeyboardEvent("keydown",{key:"/",bubbles:true}))');
  assert.equal(await evaluate('document.activeElement.id'),"q");
  await evaluate('document.querySelector("[data-scope=images]").click();document.getElementById("q").value="synthetic-locale";document.getElementById("q").dispatchEvent(new Event("input"));document.getElementById("consent").checked=true;document.getElementById("language").value="fr-CA";document.getElementById("language").dispatchEvent(new Event("change"))');
  assert.equal(await evaluate('document.getElementById("consent").checked'),false);
  await evaluate('document.getElementById("access").click();document.getElementById("access-key").value="synthetic-browser-fixture-key-not-secret";document.querySelector("#access-form button[type=submit]").click();document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.querySelectorAll(".result").length===1');
  const mediaCount=await evaluate('performance.getEntriesByType("resource").length');
  await evaluate('document.querySelector(".result-actions button:last-child").click()');
  assert.match(await evaluate('document.getElementById("detail-meta").textContent'),/1200x800/);
  assert.match(await evaluate('document.getElementById("detail-meta").textContent'),/Synthetic author/);
  assert.equal(await evaluate('document.querySelectorAll("#detail-dialog img,#detail-dialog iframe").length'),0);
  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),mediaCount);
  assert.equal(await evaluate('performance.getEntriesByType("resource").some(x=>x.name.includes("example.invalid"))'),false);
  await evaluate('document.getElementById("detail-close").click();document.getElementById("q").value="site:exa";document.getElementById("q").dispatchEvent(new Event("input"))');
  assert.equal(await evaluate('document.getElementById("suggestions").textContent'),"site:example.org");
  await evaluate('document.querySelector("[data-scope=library]").click()');
  assert.equal(await evaluate('document.getElementById("language").value'),"");
  assert.equal(await evaluate('document.getElementById("language-label").hidden'),true);
  assert.equal(await evaluate('document.getElementById("suggestions").hidden'),true);
  const datesCount=await evaluate('performance.getEntriesByType("resource").length');
  await evaluate('document.getElementById("q").value="2024-02-28 + 1 day";document.getElementById("q").dispatchEvent(new Event("input"));document.getElementById("date-calculate").click()');
  assert.equal(await evaluate('document.getElementById("date-result").textContent'),"2024-02-29");
  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),datesCount);
  await evaluate('document.querySelector("[data-scope=videos]").click();document.getElementById("q").value="fixture";document.getElementById("q").dispatchEvent(new Event("input"));document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.querySelectorAll(".result").length===1');
  const galleryCount=await evaluate('performance.getEntriesByType("resource").length');
  await evaluate('document.getElementById("result-layout").value="gallery";document.getElementById("result-layout").dispatchEvent(new Event("change"))');
  assert.equal(await evaluate('getComputedStyle(document.getElementById("results")).display'),"grid");
  assert.match(await evaluate('document.querySelector(".media-tile").textContent'),/1:01:01/);
  await evaluate('document.querySelector(".media-tile").click()');
  assert.match(await evaluate('document.getElementById("detail-meta").textContent'),/Duration1:01:01/);
  assert.equal(await evaluate('document.querySelectorAll("#results img,#results iframe,#detail-dialog img,#detail-dialog iframe").length'),0);
  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),galleryCount);
  await evaluate('document.getElementById("detail-close").click()');
  await cdp("Emulation.setDeviceMetricsOverride",{width:390,height:844,deviceScaleFactor:1,mobile:true});
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'),true);
  await evaluate('document.querySelector("[data-scope=news]").click();document.getElementById("q").value="synthetic-news";document.getElementById("q").dispatchEvent(new Event("input"));document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.querySelectorAll(".result").length===3');
  await evaluate('document.getElementById("result-sort").value="newest";document.getElementById("result-sort").dispatchEvent(new Event("change"))');
  assert.deepEqual(await evaluate('[...document.querySelectorAll(".result>a")].map(x=>x.textContent)'),["Newer news","Older news","Undated news"]);
  const siteCount=await evaluate('performance.getEntriesByType("resource").length');
  await evaluate('document.querySelector(".result-actions button:last-child").click();document.getElementById("detail-site").click()');
  assert.equal(await evaluate('document.getElementById("q").value'),"site:example.org ");
  assert.equal(await evaluate('document.getElementById("consent").checked'),false);
  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),siteCount);
  await evaluate('document.getElementById("settings").click();document.getElementById("show-suggestions").click();document.getElementById("save-prefs").click()');
  assert.equal(await evaluate('JSON.parse(localStorage.getItem("gc-search-preferences")).suggestions'),false);
  assert.equal(await evaluate('JSON.parse(localStorage.getItem("gc-search-preferences")).sort'),"newest");
  await evaluate('document.getElementById("clear-prefs").click()');
  assert.equal(await evaluate('localStorage.getItem("gc-search-preferences")'),null);
  assert.equal(await evaluate('document.getElementById("show-suggestions").checked'),true);
  assert.equal(await evaluate('document.getElementById("result-layout").value'),"standard");
  ws.send(JSON.stringify({id:++id,method:"Browser.close"}));
  await pause(500);
  console.log("Browser smoke passed: mobile/desktop overflow, bearer admission and lock, consent, combined results, source filter, theme, saved settings, safe links, local filter/sort, session collection, export payload, bounded import, shortcuts, offline conversion, advanced query, locale, compact details, no remote media, site suggestions, local dates, media gallery, news date sorting, site search, preference reset and pagehide cleanup");
}finally{
  if(ws?.readyState===WebSocket.OPEN){try{ws.send(JSON.stringify({id:999999,method:"Browser.close"}));await pause(500)}catch{}}
  ws?.close();browser?.kill();fixture?.kill();
  await pause(500);
  try{rmSync(profile,{recursive:true,force:true})}catch{}
}
