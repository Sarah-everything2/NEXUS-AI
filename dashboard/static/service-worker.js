"use strict";
const CACHE = "nexus-dashboard-shell-v1";
const SHELL = ["/", "/manifest.webmanifest", "/pwa-icon.svg"];

self.addEventListener("install", event => {
    event.waitUntil(
        caches.open(CACHE).then(cache => cache.addAll(SHELL))
    );
    self.skipWaiting();
});

self.addEventListener("activate", event => {
    event.waitUntil(
        caches.keys().then(keys =>
            Promise.all(
                keys.filter(key => key !== CACHE)
                    .map(key => caches.delete(key))
            )
        )
    );
    self.clients.claim();
});

/* NEXUS_NOTIFICATION_PUSH */
self.addEventListener("push", event => {
    let payload = {};

    try {
        payload = event.data ? event.data.json() : {};
    } catch (_) {
        payload = { body: event.data ? event.data.text() : "" };
    }

    const title = String(payload.title || "NEXUS AI").slice(0, 120);
    const body = String(payload.message || payload.body || "").slice(0, 1000);

    event.waitUntil(
        self.registration.showNotification(title, {
            body,
            icon: "/pwa-icon.svg",
            data: { url: "/" }
        })
    );
});

self.addEventListener("notificationclick", event => {
    event.notification.close();

    event.waitUntil((async () => {
        const target = new URL("/", self.location.origin).href;
        const windows = await self.clients.matchAll({
            type: "window",
            includeUncontrolled: true
        });

        for (const client of windows) {
            if (client.url.startsWith(self.location.origin)) {
                await client.focus();
                return;
            }
        }

        await self.clients.openWindow(target);
    })());
});
self.addEventListener("fetch", event => {
    const request = event.request;
    const url = new URL(request.url);

    if (
        request.method !== "GET" ||
        url.origin !== self.location.origin ||
        url.pathname.startsWith("/api/")
    ) return;

    if (!SHELL.includes(url.pathname)) return;

    event.respondWith(
        fetch(request).then(response => {
            if (response.ok) {
                const copy = response.clone();
                caches.open(CACHE).then(cache => cache.put(request, copy));
            }
            return response;
        }).catch(() => caches.match(request))
    );
});
