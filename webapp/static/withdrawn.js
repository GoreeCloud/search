// Served in place of worker.js, this takes a faulty version off every device that opens Search.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil((async () => {
  for (const name of await caches.keys()) {
    if (name.startsWith("search-")) await caches.delete(name);
  }
  await self.registration.unregister();
})()));
