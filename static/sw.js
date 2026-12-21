const CACHE_NAME = "matrix-forge-shell-v1";
const SHELL_ASSETS = [
    "/static/manifest.json",
    "/static/Images/icon-192.png",
    "/static/Images/icon-512.png",
    "/static/notifications.js"
];

self.addEventListener("install", (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS)).catch(() => {})
    );
    self.skipWaiting();
});

self.addEventListener("activate", (event) => {
    event.waitUntil(
        caches.keys().then((keys) =>
            Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
        )
    );
    self.clients.claim();
});

self.addEventListener("fetch", (event) => {
    const req = event.request;
    if (req.method !== "GET") return;
    const url = new URL(req.url);
    // Always fetch dynamic routes, APIs, auth, chat, and downloads live from network
    if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/chat/") || url.pathname.startsWith("/download/") || url.pathname.startsWith("/static/downloads/")) {
        event.respondWith(fetch(req));
        return;
    }
    // Network-first so accounts, messages, and purchases stay synced live
    event.respondWith(
        fetch(req).catch(() => caches.match(req))
    );
});
