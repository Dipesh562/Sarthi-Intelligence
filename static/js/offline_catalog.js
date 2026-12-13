// static/js/offline_catalog.js
// Read-only IndexedDB catalog & synonym cache for offline counter search (Phase 1 / P1-7).
// Strictly store-scoped and cleared on store switch or logout.

(function (root, factory) {
    if (typeof module === 'object' && module.exports) {
        module.exports = factory();
    } else {
        root.OfflineCatalogCache = factory();
    }
})(typeof self !== 'undefined' ? self : this, function () {
    const DB_NAME = 'vyapar_saarthi_offline_catalog';
    const DB_VERSION = 1;
    const STORE_NAME = 'catalog_by_store';

    // Memory mirror fallback for environments without IndexedDB
    const _memoryStore = new Map();

    function _getIndexedDB(injectedIdb) {
        if (injectedIdb) return injectedIdb;
        if (typeof indexedDB !== 'undefined') return indexedDB;
        return null;
    }

    function _openDb(idbFactory) {
        return new Promise((resolve, reject) => {
            const idb = _getIndexedDB(idbFactory);
            if (!idb || typeof idb.open !== 'function') {
                resolve(null);
                return;
            }
            const req = idb.open(DB_NAME, DB_VERSION);
            req.onupgradeneeded = (ev) => {
                const db = ev.target.result;
                if (!db.objectStoreNames.contains(STORE_NAME)) {
                    db.createObjectStore(STORE_NAME, { keyPath: 'storeId' });
                }
            };
            req.onsuccess = (ev) => resolve(ev.target.result);
            req.onerror = () => reject(req.error || new Error('IndexedDB open error'));
        });
    }

    async function saveCatalog(storeId, products, synonyms = [], injectedIdb = null) {
        if (!storeId) return false;
        const sid = String(storeId);
        const payload = {
            storeId: sid,
            updatedAt: new Date().toISOString(),
            products: Array.isArray(products) ? products.slice() : [],
            synonyms: Array.isArray(synonyms) ? synonyms.slice() : [],
        };
        _memoryStore.set(sid, payload);

        const db = await _openDb(injectedIdb).catch(() => null);
        if (!db) return true;

        return new Promise((resolve) => {
            const tx = db.transaction([STORE_NAME], 'readwrite');
            const store = tx.objectStore(STORE_NAME);
            store.put(payload);
            tx.oncomplete = () => resolve(true);
            tx.onerror = () => resolve(false);
        });
    }

    async function getCatalog(storeId, injectedIdb = null) {
        if (!storeId) return null;
        const sid = String(storeId);
        const db = await _openDb(injectedIdb).catch(() => null);
        if (!db) {
            return _memoryStore.get(sid) || null;
        }
        return new Promise((resolve) => {
            const tx = db.transaction([STORE_NAME], 'readonly');
            const store = tx.objectStore(STORE_NAME);
            const req = store.get(sid);
            req.onsuccess = () => resolve(req.result || _memoryStore.get(sid) || null);
            req.onerror = () => resolve(_memoryStore.get(sid) || null);
        });
    }

    async function searchLocal(storeId, query, injectedIdb = null) {
        const entry = await getCatalog(storeId, injectedIdb);
        if (!entry || !Array.isArray(entry.products)) return [];
        const q = String(query || '').trim().toLowerCase();
        if (!q) return entry.products.slice();

        const matchedProductIds = new Set();
        for (const syn of (entry.synonyms || [])) {
            const term = String(syn.term || '').toLowerCase();
            if (term && (term.includes(q) || q.includes(term)) && syn.maps_to_product_id) {
                matchedProductIds.add(syn.maps_to_product_id);
            }
        }

        return entry.products.filter((p) => {
            if (matchedProductIds.has(p.product_id)) return true;
            const hay = `${p.name || ''} ${p.normalized_name || ''} ${p.brand || ''} ${p.category || ''}`.toLowerCase();
            return hay.includes(q);
        });
    }

    async function clearCatalogCache(injectedIdb = null) {
        _memoryStore.clear();
        const db = await _openDb(injectedIdb).catch(() => null);
        if (!db) return true;

        return new Promise((resolve) => {
            const tx = db.transaction([STORE_NAME], 'readwrite');
            const store = tx.objectStore(STORE_NAME);
            store.clear();
            tx.oncomplete = () => resolve(true);
            tx.onerror = () => resolve(false);
        });
    }

    return {
        DB_NAME,
        STORE_NAME,
        saveCatalog,
        getCatalog,
        searchLocal,
        clearCatalogCache,
    };
});
