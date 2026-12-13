const test = require('node:test');
const assert = require('node:assert/strict');
const OfflineCatalogCache = require('../../static/js/offline_catalog.js');

function createMockIndexedDB() {
    const stores = new Map();
    const db = {
        objectStoreNames: {
            contains: (name) => stores.has(name),
        },
        createObjectStore: (name) => {
            const map = new Map();
            stores.set(name, map);
            return map;
        },
        transaction: (names) => {
            const storeName = names[0];
            if (!stores.has(storeName)) stores.set(storeName, new Map());
            const map = stores.get(storeName);
            const tx = { oncomplete: null, onerror: null };
            tx.objectStore = () => ({
                put: (val) => {
                    map.set(val.storeId, JSON.parse(JSON.stringify(val)));
                    queueMicrotask(() => tx.oncomplete && tx.oncomplete());
                },
                get: (key) => {
                    const req = { onsuccess: null, onerror: null, result: null };
                    queueMicrotask(() => {
                        req.result = map.has(key) ? JSON.parse(JSON.stringify(map.get(key))) : undefined;
                        req.onsuccess && req.onsuccess();
                    });
                    return req;
                },
                clear: () => {
                    map.clear();
                    queueMicrotask(() => tx.oncomplete && tx.oncomplete());
                },
            });
            return tx;
        },
    };
    return {
        open: () => {
            const req = { onupgradeneeded: null, onsuccess: null, onerror: null, result: db };
            queueMicrotask(() => {
                if (req.onupgradeneeded) req.onupgradeneeded({ target: { result: db } });
                if (req.onsuccess) req.onsuccess({ target: { result: db } });
            });
            return req;
        },
    };
}

test('OfflineCatalogCache saves catalog+synonyms, searches offline, isolates stores, and clears on switch/logout', async () => {
    const mockIdb = createMockIndexedDB();
    await OfflineCatalogCache.clearCatalogCache(mockIdb);

    await OfflineCatalogCache.saveCatalog(
        1,
        [
            { product_id: 10, name: 'Madhur Sugar 1kg', brand: 'Madhur', price: '45.00', unit: 'kg' },
            { product_id: 20, name: 'Fortune Oil 1L', brand: 'Fortune', price: '145.00', unit: 'packet' },
        ],
        [
            { term: 'sakhar', maps_to_product_id: 10 },
            { term: 'tel', maps_to_product_id: 20 },
        ],
        mockIdb
    );

    const byName = await OfflineCatalogCache.searchLocal(1, 'sugar', mockIdb);
    assert.equal(byName.length, 1);
    assert.equal(byName[0].product_id, 10);

    const bySyn = await OfflineCatalogCache.searchLocal(1, 'tel', mockIdb);
    assert.equal(bySyn.length, 1);
    assert.equal(bySyn[0].product_id, 20);

    // Tenant isolation: store 2 sees zero store-1 items
    const store2Results = await OfflineCatalogCache.searchLocal(2, 'sugar', mockIdb);
    assert.equal(store2Results.length, 0);

    // Store switch / logout clears cache
    await OfflineCatalogCache.clearCatalogCache(mockIdb);
    const afterClear = await OfflineCatalogCache.searchLocal(1, 'sugar', mockIdb);
    assert.equal(afterClear.length, 0);
});
