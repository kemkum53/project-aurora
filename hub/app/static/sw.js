// Aurora's service worker: notifications from the hub (Web Push). Nothing is cached.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("push", (e) => {
  let m = {};
  try { m = e.data ? e.data.json() : {}; } catch (_) { m = { body: e.data ? e.data.text() : "" }; }
  e.waitUntil(self.registration.showNotification(m.title || "Aurora", {
    body: m.body || "",
    icon: "/static/aurora-192.png",
    badge: "/static/aurora-192.png",
    tag: m.tag || undefined,
    data: { url: m.url || "/aurora" },
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || "/aurora";
  e.waitUntil((async () => {
    const open = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of open) {
      if (new URL(c.url).pathname.startsWith("/aurora") && "focus" in c) return c.focus();
    }
    return self.clients.openWindow(url);
  })());
});
