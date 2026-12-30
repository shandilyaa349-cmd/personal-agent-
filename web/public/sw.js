// Public offline fallback only. Never store private responses, headers, tokens or API traffic.
const CACHE = "personal-agent-public-offline-v1";
self.addEventListener("install", event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.add(new Request("/offline.html",{credentials:"omit",cache:"reload"}))).then(()=>self.skipWaiting()));
});
self.addEventListener("activate", event => event.waitUntil(
  caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith("personal-agent-public-offline-")&&k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim())
));
self.addEventListener("fetch", event => {
  const request=event.request;
  const url=new URL(request.url);
  if(request.method!=="GET"||request.headers.has("authorization")||url.origin!==self.location.origin||url.pathname!=="/"||request.mode!=="navigate")return;
  event.respondWith(fetch(new Request(request,{cache:"no-store"})).catch(()=>caches.open(CACHE).then(cache=>cache.match("/offline.html")).then(response=>response||Response.error())));
});
