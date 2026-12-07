/* Station status Web Push service worker. */
self.addEventListener('push', (event) => {
  let payload = {};
  try { payload = event.data ? event.data.json() : {}; } catch { payload = { body: event.data?.text?.() ?? '' }; }
  const title = payload.title || 'IIoT Station Status';
  const options = {
    body: payload.body || 'A station status has changed.',
    icon: '/favicon.ico',
    badge: '/favicon.ico',
    data: { url: payload.url || '/overview', stationId: payload.station_id ?? null },
    tag: payload.station_id ? `station-${payload.station_id}` : 'iiot-station-status',
    renotify: true,
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const target = new URL(event.notification.data?.url || '/overview', self.location.origin).href;
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    for (const client of windows) {
      if (client.url.startsWith(self.location.origin) && 'focus' in client) {
        await client.navigate(target);
        return client.focus();
      }
    }
    return self.clients.openWindow(target);
  })());
});
