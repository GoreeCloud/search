import vm from "node:vm";
import {readFileSync} from "node:fs";
import {execFileSync} from "node:child_process";
import assert from "node:assert/strict";
const context=vm.createContext({TextEncoder});context.window=context;
vm.runInContext(readFileSync("web/local-tools.js","utf8"),context);
const values=["0","-0","1","-1","0.00000001","-0.00000001","999999999999.99999999","-999999999999.99999999","3","0.1","0.2"];
const expressions=values.flatMap(a=>values.flatMap(b=>["+","-","*","/"].map(op=>a+" "+op+" "+b))).concat(values.flatMap(a=>values.map(b=>a+"% of "+b)),["15 % OF 240","1% of 2\n","1% of 2 + 3","١ + ٢","1 + 2\n","1 + 2\u00a0",null]);
const expected=JSON.parse(execFileSync("python3",["-c","import json,sys;from search_features import calculate;print(json.dumps([calculate(x) for x in json.loads(sys.argv[1])]))",JSON.stringify(expressions)],{encoding:"utf8"}));
assert.deepEqual(JSON.parse(JSON.stringify(expressions.map(x=>context.localSearchTools.calc(x)))),expected);
console.log("Browser/Python exact arithmetic parity PASS ("+expressions.length+" cases)");

const stats=context.localSearchTools.textStats;
assert.deepEqual(JSON.parse(JSON.stringify(stats("one two\r\n🙂"))),{characters:9,words:3,lines:2,bytes:12});
assert.deepEqual(JSON.parse(JSON.stringify(stats(""))),{characters:0,words:0,lines:0,bytes:0});
assert.equal(stats("x".repeat(8193)),null);
assert.equal(stats(null),null);
console.log("Offline Unicode text statistics and bounds PASS");
