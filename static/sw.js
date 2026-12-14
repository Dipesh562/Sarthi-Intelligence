// static/sw.js — Versioned App-Shell Precache & Offline Strategy (Phase 8 / P8-1)
const CACHE_NAME = 'vyapar-saarthi-shell-v2';
const APP_SHELL_URLS = [
    '/',
    '/manifest.json',
    '/static/js/chotu.js',
    '/static/js/offline_catalog.js',
    '/static/js/offline_queue.js',
    '/static/data/wake_aliases.json'
];

self.addEventListener('install', event => {
    event.waitUntil(
        caches.open(CACHE_NAME)
            .then(cache => cache.addAll(APP_SHELL_URLS))
            .catch(() => {})
            .then(() => self.skipWaiting())
    );
});

self.addEventListener('activate', event => {
    event.waitUntil(
        caches.keys().then(keys => Promise.all(
            keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k))
        )).then(() => self.clients.claim())
    );
});

self.addEventListener('fetch', event => {
    if (event.request.method !== 'GET') return;
    const url = new URL(event.request.url);

    // Network-only for authenticated API calls
    if (url.pathname.startsWith('/api/')) {
        return;
    }

    // Stale-while-revalidate for static assets
    if (url.pathname.startsWith('/static/')) {
        event.respondWith(
            caches.open(CACHE_NAME).then(cache =>
                cache.match(event.request).then(cached => {
                    const networkFetch = fetch(event.request)
                        .then(res => {
                            if (res && res.ok) cache.put(event.request, res.clone());
                            return res;
                        })
                        .catch(() => cached);
                    return cached || networkFetch;
                })
            )
        );
        return;
    }

    // Network-first with cache fallback for HTML shell & manifest
    if (url.pathname === '/' || url.pathname === '/manifest.json') {
        event.respondWith(
            fetch(event.request)
                .then(res => {
                    if (res && res.ok) {
                        const clone = res.clone();
                        caches.open(CACHE_NAME).then(c => c.put(event.request, clone)).catch(() => {});
                    }
                    return res;
                })
                .catch(() => caches.match(event.request))
        );
    }
});
