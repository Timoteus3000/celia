// Offline support. Always asks the network first, so corrections to a recipe
// arrive as soon as possible; the saved copy is only used when that fails.
const CACHE = "celia-v1";
const TIMEOUT_MS = 5000;
const FILES = [
  "./", "style.css", "theme.js", "app.js", "manifest.webmanifest", "recipes.json",
  "icons/icon.svg", "icons/icon-192.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(FILES.map((file) => new Request(file, { cache: "reload" }))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  // Other sites on the same github.io address share this storage: only touch our own.
  event.waitUntil(
    caches.keys()
      .then((keys) => keys.filter((key) => key.startsWith("celia-") && key !== CACHE))
      .then((old) => Promise.all(old.map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

async function fromNetwork(request) {
  const response = await fetch(request.url, { cache: "no-cache" });
  if (response.ok) {
    const cache = await caches.open(CACHE);
    await cache.put(request.url, response.clone());
  }
  return response;
}

async function fromCache(request) {
  const cache = await caches.open(CACHE);
  const cached =
    (await cache.match(request.url, { ignoreSearch: true })) ??
    (request.mode === "navigate" ? await cache.match("./") : undefined);
  if (!cached) return undefined;
  const headers = new Headers(cached.headers);
  headers.set("X-From-Cache", "1");
  return new Response(cached.body, { status: cached.status, headers });
}

async function respond(request, network) {
  const timeout = new Promise((resolve) => setTimeout(resolve, TIMEOUT_MS));
  const response = await Promise.race([network.catch(() => undefined), timeout]);
  if (response?.ok) return response;
  return (await fromCache(request)) ?? response ?? network;
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET" || !request.url.startsWith(self.registration.scope)) return;
  const network = fromNetwork(request);
  event.respondWith(respond(request, network));
  event.waitUntil(network.catch(() => {}));
});
