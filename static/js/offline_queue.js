// static/js/offline_queue.js
// Store-scoped IndexedDB Offline Mutation Queue (Phase 8 / P8-2).
// Rules enforced:
//   - Deterministic integer-paise / string-decimal math (zero float financial arithmetic, R-1)
//   - Client UUID X-Idempotency-Key on every queued write (R-7)
//   - Sequential FIFO replay on reconnect; HTTP 409/422 conflicts surface as NEEDS_REVIEW (never silently altered, R-2)
//   - Cleared on logout and store switch (R-6)

(function (root, factory) {
    if (typeof module === 'object' && module.exports) {
        module.exports = factory();
    } else {
        root.OfflineMutationQueue = factory();
    }
})(typeof self !== 'undefined' ? self : this, function () {
    const DB_NAME = 'vyapar_saarthi_offline_queue';
    const DB_VERSION = 1;
    const STORE_NAME = 'pending_mutations';

    const _memoryQueue = new Map(); // id -> entry

    function _toPaise(amountStr) {
        const s = String(amountStr == null ? '0' : amountStr).trim();
        const neg = s.startsWith('-');
        const clean = neg ? s.slice(1) : s;
        const parts = clean.split('.');
        const whole = parseInt(parts[0] || '0', 10) || 0;
        const fracRaw = (parts[1] || '').padEnd(2, '0').slice(0, 2);
        const frac = parseInt(fracRaw, 10) || 0;
        const val = whole * 100 + frac;
        return neg ? -val : val;
    }

    function paiseToString(paiseInt) {
        const neg = paiseInt < 0;
        const abs = Math.abs(Math.trunc(paiseInt));
        const whole = Math.floor(abs / 100);
        const cents = String(abs % 100).padStart(2, '0');
        return `${neg ? '-' : ''}${whole}.${cents}`;
    }

    function computeLineTotalString(qtyStr, priceStr) {
        const qClean = String(qtyStr == null ? '0' : qtyStr).trim();
        const qParts = qClean.split('.');
        const qWhole = parseInt(qParts[0] || '0', 10) || 0;
        const qMillis = parseInt((qParts[1] || '').padEnd(3, '0').slice(0, 3), 10) || 0;
        const qtyMillis = qWhole * 1000 + qMillis;
        const unitPaise = _toPaise(priceStr);
        const totalPaise = Math.round((qtyMillis * unitPaise) / 1000);
        return paiseToString(totalPaise);
    }

    function _generateUuid() {
        if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
            return crypto.randomUUID();
        }
        return 'offline-' + Date.now() + '-' + Math.random().toString(16).slice(2, 10);
    }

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
                    db.createObjectStore(STORE_NAME, { keyPath: 'id' });
                }
            };
            req.onsuccess = (ev) => resolve(ev.target.result);
            req.onerror = () => reject(req.error || new Error('IndexedDB open error'));
        });
    }

    async function enqueueMutation(storeId, endpoint, method, payload, idempotencyKey = null, injectedIdb = null) {
        if (!storeId) throw new Error('storeId is required for offline mutation queue.');
        const key = idempotencyKey || _generateUuid();
        const entry = {
            id: key,
            storeId: String(storeId),
            endpoint: String(endpoint),
            method: String(method || 'POST').toUpperCase(),
            payload: payload || {},
            idempotencyKey: key,
            status: 'PENDING',
            httpStatus: null,
            errorMessage: null,
            createdAt: new Date().toISOString(),
            seq: Date.now(),
        };
        _memoryQueue.set(entry.id, entry);

        const db = await _openDb(injectedIdb).catch(() => null);
        if (!db) return entry;

        return new Promise((resolve) => {
            const tx = db.transaction([STORE_NAME], 'readwrite');
            tx.objectStore(STORE_NAME).put(entry);
            tx.oncomplete = () => resolve(entry);
            tx.onerror = () => resolve(entry);
        });
    }

    async function listMutations(storeId, injectedIdb = null) {
        const sid = String(storeId || '');
        const db = await _openDb(injectedIdb).catch(() => null);
        if (!db) {
            return Array.from(_memoryQueue.values())
                .filter((e) => !sid || e.storeId === sid)
                .sort((a, b) => a.seq - b.seq);
        }
        return new Promise((resolve) => {
            const tx = db.transaction([STORE_NAME], 'readonly');
            const req = tx.objectStore(STORE_NAME).getAll();
            req.onsuccess = () => {
                const all = Array.isArray(req.result) ? req.result : Array.from(_memoryQueue.values());
                resolve(all.filter((e) => !sid || e.storeId === sid).sort((a, b) => a.seq - b.seq));
            };
            req.onerror = () => {
                resolve(Array.from(_memoryQueue.values()).filter((e) => !sid || e.storeId === sid).sort((a, b) => a.seq - b.seq));
            };
        });
    }

    async function _putEntry(entry, injectedIdb = null) {
        _memoryQueue.set(entry.id, entry);
        const db = await _openDb(injectedIdb).catch(() => null);
        if (!db) return;
        await new Promise((resolve) => {
            const tx = db.transaction([STORE_NAME], 'readwrite');
            tx.objectStore(STORE_NAME).put(entry);
            tx.oncomplete = () => resolve();
            tx.onerror = () => resolve();
        });
    }

    async function _deleteEntry(id, injectedIdb = null) {
        _memoryQueue.delete(id);
        const db = await _openDb(injectedIdb).catch(() => null);
        if (!db) return;
        await new Promise((resolve) => {
            const tx = db.transaction([STORE_NAME], 'readwrite');
            tx.objectStore(STORE_NAME).delete(id);
            tx.oncomplete = () => resolve();
            tx.onerror = () => resolve();
        });
    }

    async function replayQueue(storeId, fetchFn = null, injectedIdb = null) {
        const sender = fetchFn || (typeof fetch === 'function' ? fetch : null);
        if (!sender) {
            return { syncedCount: 0, conflictCount: 0, remainingCount: (await listMutations(storeId, injectedIdb)).length };
        }
        const items = await listMutations(storeId, injectedIdb);
        let syncedCount = 0;
        let conflictCount = 0;

        for (const item of items) {
            if (item.status !== 'PENDING') continue;
            try {
                const resp = await sender(item.endpoint, {
                    method: item.method,
                    headers: {
                        'Content-Type': 'application/json',
                        'X-Idempotency-Key': item.idempotencyKey,
                    },
                    body: JSON.stringify(item.payload),
                });

                if (resp && resp.ok) {
                    await _deleteEntry(item.id, injectedIdb);
                    syncedCount += 1;
                } else if (resp && (resp.status === 409 || resp.status === 422 || resp.status === 400)) {
                    let msg = `Conflict HTTP ${resp.status}`;
                    try {
                        const errBody = await resp.json();
                        if (errBody && errBody.error && errBody.error.message) {
                            msg = errBody.error.message;
                        }
                    } catch (_) {}
                    const updated = Object.assign({}, item, {
                        status: 'NEEDS_REVIEW',
                        httpStatus: resp.status,
                        errorMessage: msg,
                    });
                    await _putEntry(updated, injectedIdb);
                    conflictCount += 1;
                } else {
                    // Transient server failure -> keep PENDING and halt FIFO loop to preserve ordering
                    break;
                }
            } catch (_) {
                // Network still offline -> halt FIFO replay cleanly without dropping mutations
                break;
            }
        }

        const after = await listMutations(storeId, injectedIdb);
        return {
            syncedCount,
            conflictCount,
            remainingCount: after.length,
            needsReview: after.filter((x) => x.status === 'NEEDS_REVIEW'),
        };
    }

    async function clearQueue(injectedIdb = null) {
        _memoryQueue.clear();
        const db = await _openDb(injectedIdb).catch(() => null);
        if (!db) return true;
        return new Promise((resolve) => {
            const tx = db.transaction([STORE_NAME], 'readwrite');
            tx.objectStore(STORE_NAME).clear();
            tx.oncomplete = () => resolve(true);
            tx.onerror = () => resolve(false);
        });
    }

    return {
        DB_NAME,
        STORE_NAME,
        paiseToString,
        computeLineTotalString,
        enqueueMutation,
        listMutations,
        replayQueue,
        clearQueue,
    };
});
