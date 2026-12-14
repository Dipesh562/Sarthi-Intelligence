const test = require('node:test');
const assert = require('node:assert/strict');
const queue = require('../../static/js/offline_queue.js');

test('OfflineMutationQueue integer-paise math avoids floating point drift', () => {
    assert.equal(queue.paiseToString(10 + 20), '0.30');
    assert.equal(queue.computeLineTotalString('1.500', '45.00'), '67.50');
    assert.equal(queue.computeLineTotalString('0.250', '100.00'), '25.00');
});

test('OfflineMutationQueue FIFO enqueue, replay, 409 NEEDS_REVIEW conflict, and logout clear', async () => {
    await queue.clearQueue();

    const m1 = await queue.enqueueMutation(1, '/api/v1/billing/confirm', 'POST', { draft_bill_id: 'd1' }, 'uuid-key-1');
    const m2 = await queue.enqueueMutation(1, '/api/v1/billing/confirm', 'POST', { draft_bill_id: 'd2' }, 'uuid-key-2');
    const mOtherStore = await queue.enqueueMutation(2, '/api/v1/billing/confirm', 'POST', { draft_bill_id: 'd3' }, 'uuid-key-3');

    assert.equal(m1.status, 'PENDING');
    assert.equal(m1.idempotencyKey, 'uuid-key-1');

    const sentHeaders = [];
    const mockFetch = async (_url, opts) => {
        sentHeaders.push(opts.headers['X-Idempotency-Key']);
        const body = JSON.parse(opts.body);
        if (body.draft_bill_id === 'd1') {
            return { ok: true, status: 200, json: async () => ({ success: true }) };
        }
        return {
            ok: false,
            status: 409,
            json: async () => ({ error: { code: 'INSUFFICIENT_STOCK', message: 'Not enough sugar' } }),
        };
    };

    const res = await queue.replayQueue(1, mockFetch);
    assert.deepEqual(sentHeaders, ['uuid-key-1', 'uuid-key-2']);
    assert.equal(res.syncedCount, 1);
    assert.equal(res.conflictCount, 1);
    assert.equal(res.remainingCount, 1);
    assert.equal(res.needsReview[0].status, 'NEEDS_REVIEW');
    assert.equal(res.needsReview[0].errorMessage, 'Not enough sugar');

    // Store 2 mutation untouched by Store 1 replay, cleared on logout
    assert.equal((await queue.listMutations(2)).length, 1);
    await queue.clearQueue();
    assert.equal((await queue.listMutations(1)).length, 0);
    assert.equal((await queue.listMutations(2)).length, 0);
});
