import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
const listeners={};const stored=[];
const fakeCache={add:async request=>{stored.push(request)},match:async()=>new Response("offline")};
const self={location:{origin:"https://localhost"},addEventListener:(key, fn)=>listeners[key]=fn,skipWaiting:async()=>{},clients:{claim:async()=>{}}};
const caches={open:async()=>fakeCache,keys:async()=>[],delete:async()=>true};
vm.runInNewContext(fs.readFileSync(new URL("../public/sw.js",import.meta.url),"utf8"),{self,caches,Request:class extends Request{constructor(path,opts){super(new URL(path,self.location.origin),opts)}},Response,URL,Promise,fetch:async()=>{throw new Error("offline")}});
test("installer caches only anonymous public offline page",async()=>{
 let promise;listeners.install({waitUntil:p=>promise=p});await promise;
 assert.equal(stored.length,1);assert.equal(stored[0].url,"https://localhost/offline.html");assert.equal(stored[0].credentials,"omit");
});
test("API, private Authorization, non-GET and other origins are not intercepted",()=>{
 for(const request of [new Request("https://localhost/api/dashboard"),new Request("https://localhost/",{headers:{Authorization:"Bearer synthetic"}}),new Request("https://localhost/api/task",{method:"POST"}),new Request("https://example.org/")]){
  let called=false;listeners.fetch({request,respondWith:()=>called=true});assert.equal(called,false)
 }
});
