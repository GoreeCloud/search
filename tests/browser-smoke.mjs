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
  assert.match(await evaluate('document.getElementById("fixture-note").innerText'),/Sample results only/);
  await cdp("Emulation.setDeviceMetricsOverride",{width:320,height:568,deviceScaleFactor:1,mobile:true});
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 320 && innerWidth === 320'),true,"320 CSS pixel initial reflow");
  await cdp("Emulation.setDeviceMetricsOverride",{width:390,height:844,deviceScaleFactor:1,mobile:true});
  const key=async(key,code,virtualKey)=>{for(const type of ["keyDown","keyUp"])await cdp("Input.dispatchKeyEvent",{type,key,code,windowsVirtualKeyCode:virtualKey})};
  await key("Tab","Tab",9);
  assert.equal(await evaluate('document.activeElement.className'),"skip-link");
  await key("Enter","Enter",13);
  assert.equal(await evaluate('document.activeElement.id'),"q");
  await cdp("Accessibility.enable");
  for(const [id,name] of [["settings","Search settings"],["shortcuts","Keyboard shortcuts"],["saved","Saved results"]]){
    await evaluate('document.getElementById('+JSON.stringify(id)+').focus();document.getElementById('+JSON.stringify(id)+').click()');
    const ax=await cdp("Accessibility.getFullAXTree");
    assert(ax.nodes.some(n=>!n.ignored&&n.role?.value==="dialog"&&n.name?.value===name),"named dialog "+name);
    await key("Tab","Tab",9);
    assert.equal(await evaluate('!!document.activeElement.closest("dialog[open]")'),true);
    await key("Escape","Escape",27);
    assert.equal(await evaluate('document.querySelector("dialog[open]")===null'),true);
    assert.equal(await evaluate('document.activeElement.id'),id);
  }
  await evaluate('document.getElementById("q").focus()');
  assert.equal(await evaluate('document.getElementById("search-filters").open'),false);
  assert.equal(await evaluate('document.getElementById("consent").closest("details")===null'),true);
  await evaluate('document.querySelector("#search-filters summary").focus()');
  assert.equal(await evaluate('document.activeElement.matches("#search-filters summary")'),true);
  await key(" ","Space",32);
  await wait('document.getElementById("search-filters").open');
  await key(" ","Space",32);
  await wait('!document.getElementById("search-filters").open');
  await evaluate('document.getElementById("q").focus()');
  const contrastChecks=await evaluate(`(()=>{
    const rgb=s=>s.match(/[0-9.]+/g).slice(0,3).map(Number).map(v=>v/255).map(v=>v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4);
    const lum=s=>rgb(s).reduce((r,v,i)=>r+v*[0.2126,0.7152,0.0722][i],0);
    const ratio=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
    const result=[];
    for(const theme of ["light","dark"]){
      document.body.dataset.gcTheme=theme;
      const style=getComputedStyle(document.body),c=style.getPropertyValue("--gc-canvas"),surface=style.getPropertyValue("--gc-surface");
      // Resolve the actual computed CSS colors (tokens may be hex).
      const probe=document.createElement("span");document.body.append(probe);
      const color=v=>{probe.style.color=v;return getComputedStyle(probe).color};
      for(const bg of [c,surface]){
        for(const fg of ["--gc-text","--gc-text-soft"])result.push({theme,kind:fg,ratio:ratio(color(style.getPropertyValue(fg)),color(bg)),min:4.5});
        for(const fg of ["--gc-outline","--gc-focus-ring"])result.push({theme,kind:fg,ratio:ratio(color(style.getPropertyValue(fg)),color(bg)),min:3});
      }
      probe.remove();
    }
    document.body.dataset.gcTheme="light";return result;
  })()`);
  assert.equal(contrastChecks.length,16);
  for(const check of contrastChecks)assert(check.ratio>=check.min,JSON.stringify(check));
  console.log("Accessibility: skip link, named dialogs, keyboard focus, Escape restoration and 16 token contrast checks PASS");

  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'),true);
  await evaluate('document.getElementById("q").value="fixture";document.querySelector("#search button[type=submit]").click()');
  assert.equal(await evaluate('document.getElementById("consent").validity.valueMissing'),true);
  assert.equal(await evaluate('document.getElementById("results").children.length'),0);
  await evaluate('document.querySelector("[data-scope=all]").click();document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("access-dialog").open');
  assert.match(await evaluate('document.getElementById("status").textContent'),/preview access key/);
  const accessAX=await cdp("Accessibility.getFullAXTree");
  assert(accessAX.nodes.some(n=>!n.ignored&&n.role?.value==="dialog"&&n.name?.value==="Preview access"));
  assert(accessAX.nodes.some(n=>!n.ignored&&n.name?.value==="Access key"));
  await cdp("Emulation.setDeviceMetricsOverride",{width:320,height:568,deviceScaleFactor:1,mobile:true});
  assert.equal(await evaluate('(()=>{const r=document.getElementById("access-dialog").getBoundingClientRect();return r.left>=0&&r.right<=320&&r.top>=0&&r.bottom<=568})()'),true);
  await cdp("Emulation.setDeviceMetricsOverride",{width:390,height:844,deviceScaleFactor:1,mobile:true});
  await evaluate('document.getElementById("access-key").value="synthetic-browser-fixture-key-not-secret";document.querySelector("#access-form button[type=submit]").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("results").children.length===2');
  assert.match(await evaluate('document.getElementById("status").textContent'),/Limited availability/);
  assert.equal(await evaluate('document.getElementById("recent-open").textContent'),"Recent searches");
  assert.equal(await evaluate('document.getElementById("recent-enabled").checked'),false);

  assert.equal(await evaluate('document.getElementById("result-controls").open'),false);
  await evaluate('document.querySelector("#result-controls summary").focus()');
  await key(" ","Space",32);
  await wait('document.getElementById("result-controls").open');
  assert.equal(await evaluate('document.getElementById("result-find").getClientRects().length>0'),true);

  await cdp("Emulation.setDeviceMetricsOverride",{width:320,height:568,deviceScaleFactor:1,mobile:true});
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 320 && innerWidth === 320'),true,"320 CSS pixel results reflow");
  const resultAX=await cdp("Accessibility.getFullAXTree");
  assert(resultAX.nodes.some(n=>!n.ignored&&n.role?.value==="status"));
  assert(resultAX.nodes.some(n=>!n.ignored&&n.name?.value==="Synthetic web result"&&n.role?.value==="link"));
  await cdp("Emulation.setDeviceMetricsOverride",{width:390,height:844,deviceScaleFactor:1,mobile:true});
  const resourceCount=await evaluate('performance.getEntriesByType("resource").length');
  await evaluate('document.getElementById("result-controls").open=true;document.getElementById("sources-open").click()');
  const sourcesAX=await cdp("Accessibility.getFullAXTree");
  assert(sourcesAX.nodes.some(n=>!n.ignored&&n.role?.value==="dialog"&&n.name?.value==="Websites in results"));
  assert.equal(await evaluate('document.getElementById("sources-count").textContent'),"2 websites · 2 results");
  assert.equal(await evaluate('document.querySelectorAll("#source-list .source-row").length'),2);
  assert.equal(await evaluate('document.querySelectorAll("#source-list button[aria-label^=Draft]").length'),1);
  await evaluate('Array.from(document.querySelectorAll("#source-list button")).find(b=>b.getAttribute("aria-label")==="Filter results from example.net").click()');
  assert.equal(await evaluate('document.getElementById("result-domain").value'),"example.net");
  assert.equal(await evaluate('document.querySelectorAll(".result").length'),1);
  await evaluate('document.getElementById("reset-result-filters").click()');
  assert.equal(await evaluate('document.querySelectorAll(".result").length'),2);
  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),resourceCount);

  await evaluate('document.querySelectorAll(".compare-toggle").forEach(b=>b.click())');
  assert.equal(await evaluate('document.getElementById("compare-ready").textContent'),"Compare (2)");
  await evaluate('document.getElementById("compare-ready").click()');
  const compareAX=await cdp("Accessibility.getFullAXTree");
  assert(compareAX.nodes.some(n=>!n.ignored&&n.role?.value==="dialog"&&n.name?.value==="Compare results"));
  assert.equal(await evaluate('document.querySelectorAll("#compare-items .comparison-item").length'),2);
  assert.equal(await evaluate('(()=>{const d=document.getElementById("compare-dialog").getBoundingClientRect(),b=document.getElementById("compare-close").getBoundingClientRect();return b.bottom<=d.bottom})()'),true);
  assert.match(await evaluate('document.getElementById("compare-items").textContent'),/Synthetic library result/);
  assert.equal(await evaluate('document.querySelectorAll("#compare-items img,#compare-items iframe").length'),0);
  assert.equal(await evaluate('document.querySelector("#compare-items a").rel'),"noopener noreferrer");
  await cdp("Emulation.setDeviceMetricsOverride",{width:320,height:568,deviceScaleFactor:1,mobile:true});
  assert.equal(await evaluate('(()=>{const d=document.getElementById("compare-dialog"),r=d.getBoundingClientRect();return r.left>=0&&r.right<=320&&r.top>=0&&r.bottom<=568&&d.scrollWidth<=d.clientWidth})()'),true);
  await cdp("Emulation.setDeviceMetricsOverride",{width:390,height:844,deviceScaleFactor:1,mobile:true});
  await evaluate('document.getElementById("compare-clear").click()');
  assert.equal(await evaluate('document.getElementById("compare-ready").hidden'),true);
  assert.equal(await evaluate('document.getElementById("compare-items").children.length'),0);
  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),resourceCount);

  await evaluate('document.querySelector(".result-actions button").click()');
  assert.equal(await evaluate('document.getElementById("saved").textContent'),"Saved (1)");
  await evaluate('document.getElementById("saved").click()');
  assert.equal(await evaluate('document.getElementById("saved-dialog").open'),true);
  assert.match(await evaluate('document.getElementById("saved-items").textContent'),/Synthetic web result/);
  await evaluate('document.querySelector(".saved-row-actions button:last-child").click()');
  const annotationAX=await cdp("Accessibility.getFullAXTree");
  assert(annotationAX.nodes.some(n=>!n.ignored&&n.role?.value==="dialog"&&n.name?.value==="Research annotation"));
  await evaluate('document.getElementById("annotation-category").value="important";document.getElementById("annotation-note").value="Private synthetic note <b>literal</b>";document.querySelector("#annotation-form button[type=submit]").click()');
  assert.match(await evaluate('document.getElementById("saved-items").textContent'),/Private synthetic note <b>literal<\/b>/);
  assert.equal(await evaluate('document.querySelectorAll(".saved-note b").length'),0);
  await evaluate('document.getElementById("saved-category").value="reference";document.getElementById("saved-category").dispatchEvent(new Event("change"))');
  assert.equal(await evaluate('document.querySelectorAll("#saved-items .saved-item").length'),0);
  await evaluate('document.getElementById("saved-category").value="important";document.getElementById("saved-category").dispatchEvent(new Event("change"));document.getElementById("saved-find").value="synthetic note";document.getElementById("saved-find").dispatchEvent(new Event("input"))');
  assert.equal(await evaluate('document.getElementById("saved-count").textContent'),"1 of 1 saved links");
  await evaluate('document.getElementById("saved-category").value="";document.getElementById("saved-category").dispatchEvent(new Event("change"));document.getElementById("saved-find").value="";document.getElementById("saved-find").dispatchEvent(new Event("input"))');
  assert.equal(await evaluate('localStorage.length'),0);
  assert.equal(await evaluate('sessionStorage.length'),0);
  assert.equal(await evaluate('document.getElementById("annotation-note").value'),"");

  // Intercept only the local download boundary; inspect exact generated Blob.
  const exported=await evaluate('(async()=>{let blob;const old=URL.createObjectURL,click=HTMLAnchorElement.prototype.click;try{URL.createObjectURL=b=>{blob=b;return "blob:fixture"};HTMLAnchorElement.prototype.click=function(){};document.getElementById("saved-export").click();return JSON.parse(await blob.text())}finally{URL.createObjectURL=old;HTMLAnchorElement.prototype.click=click}})()');
  assert.deepEqual(exported,{format:"goreecloud-search-collection-v1",results:[{url:"https://example.org/fixture",title:"Synthetic web result"}]});
  const plain=await evaluate('(async()=>{let blob;const old=URL.createObjectURL,click=HTMLAnchorElement.prototype.click;try{URL.createObjectURL=b=>{blob=b;return "blob:fixture"};HTMLAnchorElement.prototype.click=function(){};document.getElementById("saved-export-text").click();return {text:await blob.text(),type:blob.type}}finally{URL.createObjectURL=old;HTMLAnchorElement.prototype.click=click}})()');
  assert.deepEqual(plain,{text:"Synthetic web result\nhttps://example.org/fixture\n",type:"text/plain;charset=utf-8"});


  // Exact website facets and atomic batch saving do not contact any network.
  await evaluate('document.getElementById("saved-close").click()');
  assert.deepEqual(await evaluate('Array.from(document.getElementById("result-domain").options).map(o=>[o.value,o.textContent])'),[["","All websites"],["example.net","example.net (1)"],["example.org","example.org (1)"]]);
  await evaluate('document.getElementById("result-domain").value="example.net";document.getElementById("result-domain").dispatchEvent(new Event("change"))');
  assert.equal(await evaluate('document.querySelectorAll(".result").length'),1);
  assert.match(await evaluate('document.querySelector(".result a").textContent'),/library/);
  await evaluate('document.getElementById("save-visible").click()');
  assert.equal(await evaluate('document.getElementById("saved").textContent'),"Saved (2)");
  assert.match(await evaluate('document.getElementById("result-action-status").textContent'),/1 visible links saved/);
  await evaluate('document.getElementById("save-visible").click()');
  assert.equal(await evaluate('document.getElementById("saved").textContent'),"Saved (2)");
  await evaluate('document.getElementById("filter").value="web";document.getElementById("filter").dispatchEvent(new Event("change"))');
  assert.equal(await evaluate('document.getElementById("result-domain").value'),"");
  assert.equal(await evaluate('document.getElementById("result-domain").options.length'),2);
  await evaluate('document.getElementById("reset-result-filters").click()');
  assert.equal(await evaluate('document.querySelectorAll(".result").length'),2);
  assert.equal(await evaluate('document.getElementById("filter").value'),"all");
  assert.equal(await evaluate('document.getElementById("result-domain").options.length'),3);
  await evaluate('document.getElementById("result-find").value="unmatched fixture";document.getElementById("result-find").dispatchEvent(new Event("input"))');
  assert.equal(await evaluate('document.getElementById("save-visible").disabled'),true);
  await evaluate('document.getElementById("reset-result-filters").click();document.getElementById("saved").click()');
  await evaluate('Array.from(document.querySelectorAll("#saved-items button")).find(b=>b.getAttribute("aria-label").includes("Synthetic library result")).click()');
  assert.equal(await evaluate('document.getElementById("saved").textContent'),"Saved (1)");
  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),resourceCount);
  const importCount=await evaluate('performance.getEntriesByType("resource").length');
  await evaluate('(()=>{const dt=new DataTransfer();dt.items.add(new File([JSON.stringify({format:"goreecloud-search-collection-v1",results:[{url:"https://example.org/fixture",title:"Duplicate"},{url:"https://example.org/imported",title:"Imported link"}]})],"fixture.json",{type:"application/json"}));const f=document.getElementById("saved-file");f.files=dt.files;f.dispatchEvent(new Event("change"))})()');
  await wait('document.getElementById("saved").textContent==="Saved (2)"');
  assert.match(await evaluate('document.getElementById("saved-items").textContent'),/Imported link/);
  await evaluate('document.getElementById("saved-find").value="imported";document.getElementById("saved-find").dispatchEvent(new Event("input"))');
  assert.equal(await evaluate('document.getElementById("saved-count").textContent'),"1 of 2 saved links");
  assert.equal(await evaluate('document.querySelectorAll("#saved-items .saved-item").length'),1);
  await evaluate('document.getElementById("saved-find").value="";document.getElementById("saved-find").dispatchEvent(new Event("input"));document.getElementById("saved-sort").value="title";document.getElementById("saved-sort").dispatchEvent(new Event("change"))');
  assert.equal(await evaluate('document.querySelector("#saved-items a").textContent'),"Imported link");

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
  const detailAX=await cdp("Accessibility.getFullAXTree");
  assert(detailAX.nodes.some(n=>!n.ignored&&n.role?.value==="dialog"&&n.name?.value==="Synthetic library result"));
  await cdp("Emulation.setDeviceMetricsOverride",{width:320,height:568,deviceScaleFactor:1,mobile:true});
  assert.equal(await evaluate('(()=>{const r=document.getElementById("detail-dialog").getBoundingClientRect();return r.left>=0&&r.right<=320&&r.top>=0&&r.bottom<=568})()'),true);
  await cdp("Emulation.setDeviceMetricsOverride",{width:390,height:844,deviceScaleFactor:1,mobile:true});
  console.log("Accessibility: 320 CSS pixel home/results reflow, access and detail dialog names/bounds PASS");
  assert.equal(await evaluate('document.getElementById("detail-open").rel'),"noopener noreferrer");
  for(const mode of ["light","dark"]){
    const contrast=await evaluate(`(()=>{const b=document.body,previous=b.dataset.gcTheme;b.dataset.gcTheme=${JSON.stringify(mode)};const style=getComputedStyle(document.getElementById("detail-open"));const rgb=v=>v.match(/[0-9.]+/g).slice(0,3).map(Number).map(x=>x/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4);const lum=v=>rgb(v).reduce((a,x,i)=>a+x*[.2126,.7152,.0722][i],0);const a=lum(style.color),c=lum(style.backgroundColor);b.dataset.gcTheme=previous;return (Math.max(a,c)+.05)/(Math.min(a,c)+.05)})()`);
    assert(contrast>=4.5,"detail primary action contrast "+mode+": "+contrast);
  }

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
  assert.equal(await evaluate('document.querySelectorAll(".saved-note,.saved-category-label").length'),0);
  assert.equal(await evaluate('document.getElementById("annotation-note").value'),"");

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
  await evaluate('document.getElementById("tools-open").click()');
  const toolsAX=await cdp("Accessibility.getFullAXTree");
  assert(toolsAX.nodes.some(n=>!n.ignored&&n.role?.value==="dialog"&&n.name?.value==="Offline tools"));
  const previousQuery=await evaluate('document.getElementById("q").value');
  await evaluate('document.getElementById("offline-expression").value="15% of 240";document.getElementById("offline-calculate").click();document.getElementById("offline-text").value="one two"+String.fromCharCode(10)+"three";document.getElementById("offline-text").dispatchEvent(new Event("input"))');
  assert.equal(await evaluate('document.getElementById("offline-result").textContent'),"36");
  assert.equal(await evaluate('document.getElementById("stat-words").textContent'),"3");
  assert.equal(await evaluate('document.getElementById("stat-lines").textContent'),"2");
  await evaluate('document.getElementById("tools-close").click()');
  await wait('document.getElementById("offline-text").value===""');
  assert.equal(await evaluate('document.getElementById("q").value'),previousQuery);
  assert.equal(await evaluate('document.getElementById("offline-expression").value'),"");
  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),localCount);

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
  await evaluate('document.querySelector(".compare-toggle").click();document.querySelector(".result-actions button").click();window.dispatchEvent(new Event("pagehide"))');
  assert.equal(await evaluate('document.getElementById("compare-ready").hidden'),true);
  assert.equal(await evaluate('document.getElementById("compare-status").textContent'),"");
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
  await evaluate('document.getElementById("settings").focus()');
  for(const printable of ["/","?","q","k","w","s","l"]){
    assert.equal(await evaluate(`document.activeElement.dispatchEvent(new KeyboardEvent("keydown",{key:${JSON.stringify(printable)},bubbles:true,cancelable:true}))`),true);
    assert.equal(await evaluate('document.activeElement.id'),"settings");
    assert.equal(await evaluate('document.querySelector("dialog[open]")===null'),true);
  }
  await evaluate('document.activeElement.dispatchEvent(new KeyboardEvent("keydown",{key:"k",altKey:true,bubbles:true,cancelable:true}))');
  assert.equal(await evaluate('document.getElementById("shortcuts-dialog").open'),true);
  assert.equal(await evaluate('document.getElementById("shortcuts").getAttribute("aria-keyshortcuts")'),"Alt+K");
  await evaluate('document.getElementById("shortcuts-close").click();document.body.dispatchEvent(new KeyboardEvent("keydown",{key:"w",altKey:true,bubbles:true}))');
  assert.equal(await evaluate('document.querySelector("[data-scope=web]").getAttribute("aria-pressed")'),"true");
  assert.equal(await evaluate('document.getElementById("consent").checked'),false);
  await evaluate('document.body.dispatchEvent(new KeyboardEvent("keydown",{key:"q",altKey:true,bubbles:true,cancelable:true}))');
  assert.equal(await evaluate('document.activeElement.id'),"q");
  assert.equal(await evaluate('document.getElementById("q").getAttribute("aria-keyshortcuts")'),"Alt+Q");
  assert.equal(await evaluate('document.getElementById("q").dispatchEvent(new KeyboardEvent("keydown",{key:"k",altKey:true,bubbles:true,cancelable:true}))'),true);
  assert.equal(await evaluate('document.getElementById("shortcuts-dialog").open'),false);
  console.log("Accessibility: modifier-only shortcuts, documented bindings, no printable interception PASS");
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
  await evaluate('document.getElementById("settings-close").click();document.querySelector("[data-scope=all]").click();document.getElementById("q").value="synthetic-density";document.getElementById("q").dispatchEvent(new Event("input"));document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  // A previous test may have cleared the preview key.
  for(let attempt=0;attempt<50;attempt++){
    if(await evaluate('document.querySelectorAll(".compare-toggle").length===20'))break;
    if(await evaluate('document.getElementById("access-dialog").open'))await evaluate('document.getElementById("access-key").value="synthetic-browser-fixture-key-not-secret";document.querySelector("#access-form button[type=submit]").click();document.querySelector("#search button[type=submit]").click()');
    await pause(100);
  }
  await wait('document.querySelectorAll(".compare-toggle").length===20');
  await evaluate('Array.from(document.querySelectorAll(".compare-toggle")).slice(0,4).forEach(b=>b.click())');
  assert.equal(await evaluate('document.getElementById("compare-ready").textContent'),"Compare (3)");
  assert.match(await evaluate('document.getElementById("compare-status").textContent'),/up to three/);
  await evaluate('document.getElementById("next").click()');
  await wait('document.getElementById("page").textContent==="Page 2"&&!document.getElementById("pages").hidden');
  assert.equal(await evaluate('document.getElementById("compare-ready").hidden'),true);
  assert.equal(await evaluate('document.querySelectorAll(".compare-toggle[aria-pressed=true]").length'),0);
  await evaluate('document.querySelector(".result-actions button").click();document.getElementById("saved").click();document.querySelector(".saved-row-actions button:last-child").click()');
  await evaluate('document.getElementById("annotation-category").value="review";document.getElementById("annotation-note").value="Temporary draft";document.querySelector("#annotation-form button[type=submit]").click()');
  await evaluate('document.querySelector(".saved-row-actions button:last-child").click();document.getElementById("annotation-note").value="Discarded draft";document.getElementById("annotation-cancel").click()');
  assert.equal(await evaluate('document.querySelector(".saved-note").textContent'),"Temporary draft");
  await evaluate('document.querySelector(".saved-row-actions button:last-child").click();document.getElementById("annotation-remove").click()');
  assert.equal(await evaluate('document.querySelectorAll(".saved-note,.saved-category-label").length'),0);
  await evaluate('document.querySelector(".saved-row-actions button:last-child").click();document.getElementById("annotation-note").value="Remove with link";document.querySelector("#annotation-form button[type=submit]").click();document.querySelector(".saved-row-actions button:first-child").click();document.getElementById("saved-close").click();document.querySelector(".result-actions button").click();document.getElementById("saved").click()');
  assert.equal(await evaluate('document.querySelectorAll(".saved-note,.saved-category-label").length'),0);
  await evaluate('document.getElementById("saved-close").click()');
  await evaluate('document.getElementById("result-controls").open=true;document.getElementById("sources-open").click()');
  const beforeDraft=await evaluate('performance.getEntriesByType("resource").length');
  await evaluate('document.querySelector("#source-list button[aria-label^=Draft]").click()');
  assert.equal(await evaluate('document.getElementById("q").value'),"site:example.org ");
  assert.equal(await evaluate('document.getElementById("consent").checked'),false);
  assert.equal(await evaluate('document.querySelector("[data-scope=web]").getAttribute("aria-pressed")'),"true");
  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),beforeDraft);
  // Opt-in only; no retroactive capture, no replay or storage side effects.
  await evaluate('document.getElementById("recent-open").click()');
  const recentAX=await cdp("Accessibility.getFullAXTree");
  assert(recentAX.nodes.some(n=>!n.ignored&&n.role?.value==="dialog"&&n.name?.value==="Recent searches"));
  assert.equal(await evaluate('document.getElementById("recent-enabled").checked'),false);
  assert.equal(await evaluate('document.querySelectorAll(".recent-row").length'),0);
  await evaluate('document.getElementById("recent-enabled").click();document.getElementById("recent-close").click()');
  await evaluate('document.getElementById("q").value="history fixture A";document.getElementById("q").dispatchEvent(new Event("input"));document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("recent-open").textContent==="Recent searches (1)"');
  await evaluate('document.querySelector("[data-scope=library]").click();document.getElementById("q").value="history fixture B";document.getElementById("q").dispatchEvent(new Event("input"));document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("recent-open").textContent==="Recent searches (2)"');
  await evaluate('document.getElementById("recent-open").click()');
  assert.deepEqual(await evaluate('Array.from(document.querySelectorAll(".recent-revisit span")).map(x=>x.textContent)'),["history fixture B","history fixture A"]);
  const historyResources=await evaluate('performance.getEntriesByType("resource").length');
  await evaluate('document.querySelectorAll(".recent-revisit")[1].click()');
  assert.equal(await evaluate('document.getElementById("q").value'),"history fixture A");
  assert.equal(await evaluate('document.getElementById("consent").checked'),false);
  assert.equal(await evaluate('document.querySelector("[data-scope=web]").getAttribute("aria-pressed")'),"true");
  assert.equal(await evaluate('performance.getEntriesByType("resource").length'),historyResources);
  assert.equal(await evaluate('localStorage.getItem("gc-search-preferences")'),null);
  assert.equal(await evaluate('sessionStorage.length'),0);
  await evaluate('document.getElementById("recent-open").click();document.querySelector(".recent-row button:last-child").click()');
  assert.equal(await evaluate('document.querySelectorAll(".recent-row").length'),1);
  await evaluate('document.getElementById("recent-enabled").click()');
  assert.equal(await evaluate('document.querySelectorAll(".recent-row").length'),0);
  assert.equal(await evaluate('document.getElementById("recent-enabled").checked'),false);
  await evaluate('document.getElementById("recent-enabled").click();document.getElementById("recent-close").click();document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("recent-open").textContent==="Recent searches (1)"');
  await evaluate('document.getElementById("recent-open").click();document.getElementById("recent-clear").click()');
  assert.equal(await evaluate('document.querySelectorAll(".recent-row").length'),0);
  assert.equal(await evaluate('document.getElementById("recent-enabled").checked'),true);
  await evaluate('document.getElementById("recent-close").click();document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("recent-open").textContent==="Recent searches (1)"');
  // Clearing while a synthetic response is pending must not resurrect history.
  await evaluate('window.__historyFetch=window.fetch;window.fetch=async (...args)=>{const result=await window.__historyFetch(...args);await new Promise(resolve=>{window.__releaseHistoryResponse=resolve});return result};document.getElementById("q").value="history pending fixture";document.getElementById("q").dispatchEvent(new Event("input"));document.getElementById("consent").click();document.querySelector("#search button[type=submit]").click()');
  await wait('typeof window.__releaseHistoryResponse==="function"');
  await evaluate('document.getElementById("recent-open").click();document.getElementById("recent-clear").click();document.getElementById("recent-close").click();window.__releaseHistoryResponse();window.fetch=window.__historyFetch;delete window.__historyFetch;delete window.__releaseHistoryResponse');
  await wait('!document.getElementById("pages").hidden');
  assert.equal(await evaluate('document.getElementById("recent-open").textContent'),"Recent searches (0)");
  await evaluate('document.querySelector("#search button[type=submit]").click()');
  await wait('document.getElementById("recent-open").textContent==="Recent searches (1)"');
  await evaluate('window.dispatchEvent(new Event("pagehide"));document.getElementById("recent-open").click()');
  assert.equal(await evaluate('document.getElementById("recent-enabled").checked'),false);
  assert.equal(await evaluate('document.querySelectorAll(".recent-row").length'),0);
  await evaluate('document.getElementById("recent-close").click()');
  console.log("Browser smoke passed: mobile/desktop overflow, bearer admission and lock, consent, combined results, source filter, theme, saved settings, safe links, local filter/sort, session collection, export payload, bounded import, shortcuts, offline conversion, advanced query, locale, compact details, no remote media, site suggestions, local dates, media gallery, news date sorting, site search, preference reset and pagehide cleanup");
}finally{
  if(ws?.readyState===WebSocket.OPEN){try{ws.send(JSON.stringify({id:999999,method:"Browser.close"}));await pause(500)}catch{}}
  ws?.close();browser?.kill();fixture?.kill();
  await pause(500);
  try{rmSync(profile,{recursive:true,force:true})}catch{}
}
