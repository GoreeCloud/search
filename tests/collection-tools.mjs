import vm from "node:vm";
import {readFileSync} from "node:fs";
import assert from "node:assert/strict";
const context=vm.createContext({URL,TextEncoder});
context.window=context;
vm.runInContext(readFileSync("web/collection-tools.js","utf8"),context);
const parse=context.parseSearchCollection;
const bundle=results=>JSON.stringify({format:"goreecloud-search-collection-v1",results});
assert.equal(parse(bundle([{url:"https://example.org/a",title:"One"},{url:"https://example.org/a",title:"Two"}])).size,1);
for(const url of ["javascript:alert(1)","https://user:pass@example.org","file:///tmp/a","https://example.org/\n","https://example.org/\\a"]){
  assert.throws(()=>parse(bundle([{url,title:"Fixture"}])));
}
assert.throws(()=>parse(bundle([{url:"https://example.org",title:"\u202ehidden"}])));
assert.throws(()=>parse(bundle([{url:"https://example.org",title:"x",secret:"x"}])));
assert.throws(()=>parse(bundle(Array.from({length:51},(_,i)=>({url:"https://example.org/"+i,title:"x"})))));
assert.throws(()=>parse(" ".repeat(262145)));
console.log("Collection import bounds and inert link validation PASS");
