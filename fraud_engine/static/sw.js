self.addEventListener('push', function(event) {
    var data = { title: 'Riskora Alert', body: 'You have a new notification.' };
    if (event.data) {
        try { data = event.data.json(); } catch (e) { data.body = event.data.text(); }
    }
    event.waitUntil(
        self.registration.showNotification(data.title, {
            body: data.body,
            icon: '/static/favicon.png',
            badge: '/static/favicon.png',
            data: data.url || '/dashboard/'
        })
    );
});

self.addEventListener('notificationclick', function(event) {
    event.notification.close();
    event.waitUntil(clients.openWindow(event.notification.data || '/dashboard/'));
});
