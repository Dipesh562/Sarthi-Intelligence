from flask import Blueprint, render_template, jsonify, Response

main_bp = Blueprint('main', __name__)

@main_bp.route('/', methods=['GET'])
def index():
    return render_template('index.html')

@main_bp.route('/manifest.json', methods=['GET'])
def manifest():
    manifest_data = {
        "name": "Vyapar Saarthi - AI Kirana Assistant",
        "short_name": "VyaparSaarthi",
        "description": "Voice-first multilingual business assistant for kirana store owners",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": "#0ea5e9",
        "icons": [
            {
                "src": "https://cdn-icons-png.flaticon.com/512/3135/3135715.png",
                "sizes": "192x192",
                "type": "image/png"
            },
            {
                "src": "https://cdn-icons-png.flaticon.com/512/3135/3135715.png",
                "sizes": "512x512",
                "type": "image/png"
            }
        ]
    }
    return jsonify(manifest_data)

@main_bp.route('/sw.js', methods=['GET'])
def service_worker():
    sw_code = """
// Read-only App-Shell Precache + Safe Network-First Service Worker (Phase 1 / P1-7)
const CACHE_NAME = 'vyapar-saarthi-shell-v1';
const APP_SHELL_URLS = [
    '/',
    '/manifest.json',
    '/static/js/chotu.js',
    '/static/js/offline_catalog.js',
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
    if (url.pathname.startsWith('/static/')) {
        event.respondWith(
            caches.match(event.request).then(cached => cached || fetch(event.request))
        );
        return;
    }
    if (url.pathname === '/' || url.pathname === '/manifest.json') {
        event.respondWith(
            fetch(event.request)
                .then(res => {
                    const clone = res.clone();
                    caches.open(CACHE_NAME).then(c => c.put(event.request, clone)).catch(() => {});
                    return res;
                })
                .catch(() => caches.match(event.request))
        );
    }
});
"""
    return Response(sw_code, mimetype='application/javascript')
