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

const original=parse(bundle([{url:"https://example.org/a",title:"Original title"}]));
const merged=context.mergeSearchCollection(original,[{url:"https://example.org/a",title:"Different title"},{url:"https://example.net/b",title:"New title"}]);
assert.equal(original.size,1);
assert.equal(merged.size,2);
assert.equal(merged.get("https://example.org/a").title,"Original title");
assert.equal(context.searchCollectionText(merged),"Original title\nhttps://example.org/a\n\nNew title\nhttps://example.net/b\n");
const full=parse(bundle(Array.from({length:50},(_,i)=>({url:"https://example.org/"+i,title:"Public result "+i}))));
assert.throws(()=>context.mergeSearchCollection(full,[{url:"https://example.net/extra",title:"Extra"}]));
assert.equal(full.size,50);
assert.throws(()=>context.mergeSearchCollection(original,[{url:"javascript:alert(1)",title:"Invalid"}]));
assert.equal(original.size,1);
assert.throws(()=>context.mergeSearchCollection(original,[{url:"https://example.net/b",title:"Bad\nTitle"}]));
console.log("Atomic collection merge, overflow rejection and plain text export PASS");

const view=parse(bundle([{url:"https://example.org/a",title:"Zebra"},{url:"https://example.net/b",title:"Apple"},{url:"https://example.org/c",title:"Beta"}]));
const titles=rows=>Array.from(rows,([,item])=>item.title);
assert.deepEqual(titles(context.filterSavedCollection(view,"example.org","title")),["Beta","Zebra"]);
assert.deepEqual(titles(context.filterSavedCollection(view,"APPLE","added")),["Apple"]);
assert.deepEqual(titles(context.filterSavedCollection(view,"missing","added")),[]);
assert.deepEqual(titles(context.filterSavedCollection(view,"","domain")),["Apple","Beta","Zebra"]);
assert.deepEqual(titles(view),["Zebra","Apple","Beta"]);
console.log("Saved-link view filtering and nonmutating ordering PASS");

const annotation=context.researchAnnotation("important","  Review this source  ");
assert.equal(annotation.note,"Review this source");
assert.equal(annotation.category,"important");
assert.throws(()=>context.researchAnnotation("unknown","note"));
assert.throws(()=>context.researchAnnotation("reference","x".repeat(501)));
assert.throws(()=>context.researchAnnotation("reference","\u202ehidden"));
const annotations=new Map([["https://example.org/a",annotation]]);
assert.deepEqual(titles(context.filterSavedCollection(view,"review this","added",annotations,"important")),["Zebra"]);
assert.deepEqual(titles(context.filterSavedCollection(view,"","added",annotations,"untagged")),["Apple","Beta"]);
assert(!context.searchCollectionText(view).includes(annotation.note));
console.log("Annotation validation, category and note filtering, export exclusion PASS");
