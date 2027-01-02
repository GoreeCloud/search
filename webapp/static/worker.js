// Keeps the files of Search for use without a connection, and nothing else: no words, results,
// saved pages, accounts or sign-in pages. webapp/offline.py fills in the first two lines.
const CACHE = "search-$VERSION";
const FILES = $FILES;
const PAGE = Object.keys(FILES)[0];
const own = (address) => new URL(address, location.origin).href;

// All files or none, and each exactly the file of this version.
self.addEventListener("install", (event) => event.waitUntil((async () => {
  const replies = await Promise.all(Object.entries(FILES).map(async ([address, integrity]) => {
    const reply = await fetch(own(address), { cache: "no-store", credentials: "omit", integrity });
    if (!reply.ok || reply.redirected) throw new Error("This version is not complete.");
    return [own(address), reply];
  }));
  try {
    const cache = await caches.open(CACHE);
    await Promise.all(replies.map(([address, reply]) => cache.put(address, reply)));
  } catch (error) {
    await caches.delete(CACHE);
    throw error;
  }
  await self.skipWaiting();  // Open pages lose nothing: this only steps in when the network fails.
})()));

self.addEventListener("activate", (event) => event.waitUntil((async () => {
  for (const name of await caches.keys()) {
    if (name.startsWith("search-") && name !== CACHE) await caches.delete(name);
  }
  await self.clients.claim();
})()));

self.addEventListener("fetch", (event) => {
  const { request } = event, address = new URL(request.url);
  if (address.origin !== location.origin || address.pathname.startsWith("/sign-in/")) return;
  if (request.mode !== "navigate") {
    if (request.method === "GET" && address.pathname + address.search in FILES) {
      event.respondWith(fetch(request).then((reply) => reply.ok ? reply : kept(request.url),
        () => kept(request.url)));
    }
    return;
  }
  // Only forms of Search itself pass through here. One of another website goes straight to the
  // server, so that this worker can never make it look like one of our own.
  if (request.method === "GET" || (request.method === "POST" && isOurs(request.referrer))) {
    event.respondWith(openPage(request, address));
  }
});

const kept = async (address) =>
  (await (await caches.open(CACHE)).match(address)) ?? Response.error();

function isOurs(referrer) {
  try { return new URL(referrer).origin === location.origin; } catch { return false; }
}

async function openPage(request, address) {
  const copy = request.method === "POST" ? request.clone() : null;
  try {
    const reply = await fetch(request);
    // The web server in front says so when Search itself is not running.
    if (reply.status !== 502 && reply.status !== 504) return reply;
  } catch { /* There is no connection. */ }
  const page = await kept(own(PAGE));
  if (!page.ok) return page;
  const about = new Set([navigator.onLine ? "silent" : "offline"]);
  let asked = address.searchParams;
  if (copy) asked = new URLSearchParams(await copy.text().catch(() => ""));
  const isSearch = ["/", "/search"].includes(address.pathname) && asked.has("q");
  about.add(isSearch ? "search" : copy ? "change" : "page");
  // Without this, the next try would send words to the web that were meant for own pages only.
  if (isSearch && asked.get("where") === "own") about.add("own");
  const filled = { WORDS: isSearch ? asked.get("q").slice(0, 512) : "", ADDRESS: address.href };
  const html = (await page.text())
    .replace(/<!--if ([a-z]+)-->([^]*?)<!--end-->/g, (_, name, part) => about.has(name) ? part : "")
    .replace(/%(WORDS|ADDRESS)%/g, (_, name) => asText(filled[name]));
  const headers = new Headers(page.headers);
  headers.set("Content-Type", "text/html; charset=utf-8");
  headers.set("Cache-Control", "no-store");
  return new Response(html, { status: 503, headers });
}

// The words come from a person or from an address that anybody can write.
function asText(value) {
  return value.replace(/[&<>"'\p{C}]/gu, (char) =>
    /\p{C}/u.test(char) ? " " : `&#${char.codePointAt(0)};`);
}
