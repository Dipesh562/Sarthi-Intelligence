const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { ChotuController, stripWakePhrase, parseConfirmIntent } = require('../../static/js/chotu.js');
const testVectors = require('../../static/data/confirm_cases.json');

test('Shared confirm cases match Python vectors in confirm_cases.json', () => {
    for (const tc of testVectors.test_cases) {
        const actual = parseConfirmIntent(tc.input);
        assert.strictEqual(actual, tc.expected, `Failed for input: "${tc.input}"`);
    }
});

test('Wake phrase stripping and negative tests', () => {
    assert.strictEqual(stripWakePhrase('hey chotu sugar batao'), 'sugar batao');
    assert.strictEqual(stripWakePhrase('chot batao'), null);
    assert.strictEqual(stripWakePhrase('choto'), '');
    assert.strictEqual(stripWakePhrase('chota packet do'), null);
    assert.strictEqual(stripWakePhrase('hello saarthi 2 doodh add karo'), '2 doodh add karo');
});

test('ChotuController fake timers confirm timeout', () => {
    let sentPayload = null;
    let spokenText = null;
    let currentTime = 1000;
    const timeouts = new Map();
    let nextId = 1;

    const fakeTimers = {
        setTimeout: (fn, ms) => {
            const id = nextId++;
            timeouts.set(id, { fn, triggerAt: currentTime + ms });
            return id;
        },
        clearTimeout: (id) => timeouts.delete(id),
        now: () => currentTime,
    };

    const ctrl = new ChotuController({
        send: (p) => { sentPayload = p; },
        speak: (s) => { spokenText = s; },
        timers: fakeTimers,
    });

    ctrl.startConfirmWindow('pen-123', true);
    assert.strictEqual(ctrl.expecting, 'confirm');

    // Advance 10,001 ms
    currentTime += 10001;
    for (const [id, t] of timeouts.entries()) {
        if (currentTime >= t.triggerAt) {
            timeouts.delete(id);
            t.fn();
        }
    }

    assert.strictEqual(ctrl.expecting, 'command');
    assert.strictEqual(sentPayload.action, 'cancel');
    assert.strictEqual(sentPayload.pending_id, 'pen-123');
    assert.match(spokenText, /Time ho gaya/);
});

test('ChotuController post-TTS grace period blocks early echo', () => {
    let currentTime = 5000;
    const fakeTimers = {
        setTimeout: (fn, ms) => setTimeout(fn, ms),
        clearTimeout: (id) => clearTimeout(id),
        now: () => currentTime,
    };

    const ctrl = new ChotuController({ timers: fakeTimers });
    ctrl.onBotSpoke("Bill amount is 500 rupees");

    // Utterance received 300ms after TTS
    currentTime += 300;
    const res = ctrl.handleIncomingTranscript("chotu haan");
    assert.strictEqual(res.action, 'ignored_grace_period');

    // Utterance received 800ms after TTS
    currentTime += 500; // now 800ms after TTS
    const resAfterGrace = ctrl.handleIncomingTranscript("hey chotu sugar batao");
    assert.strictEqual(resAfterGrace.action, 'sent_command');
});

test('ChotuController echo cancellation ignores bot audio reflections', () => {
    let currentTime = 10000;
    const fakeTimers = {
        setTimeout: (fn, ms) => setTimeout(fn, ms),
        clearTimeout: (id) => clearTimeout(id),
        now: () => currentTime,
    };

    const ctrl = new ChotuController({ timers: fakeTimers });
    ctrl.onBotSpoke("Sugar ka stock 5 kg hai");

    currentTime += 1000; // After grace period
    const res = ctrl.handleIncomingTranscript("sugar ka stock 5 kg hai");
    assert.strictEqual(res.action, 'ignored_echo');
});

test('ChotuController high risk voice confirm requires wake phrase', () => {
    let sentPayload = null;
    let spokenText = null;

    const ctrl = new ChotuController({
        send: (p) => { sentPayload = p; },
        speak: (s) => { spokenText = s; },
    });

    ctrl.startConfirmWindow('pen-high-risk', true);

    // Bare 'haan' on voice -> rejected
    const bareRes = ctrl.processConfirmResponse('haan');
    assert.strictEqual(bareRes.action, 'reject_bare_yes_high_risk');
    assert.strictEqual(ctrl.expecting, 'confirm'); // Still waiting
    assert.match(spokenText, /Hey Chotu haan/);

    // 'hey chotu haan' on voice -> confirmed
    const wakeRes = ctrl.processConfirmResponse('hey chotu haan');
    assert.strictEqual(wakeRes.action, 'confirmed');
    assert.strictEqual(ctrl.expecting, 'command');
    assert.strictEqual(sentPayload.action, 'confirm');
    assert.strictEqual(sentPayload.pending_id, 'pen-high-risk');
});

test('ChotuController wake speech says Haan sir and accepts subsequent command without repeating wake word', () => {
    let sentPayload = null;
    let spokenText = null;
    let chimePlayed = false;
    let wakeStates = [];
    let currentTime = 20000;
    const timeouts = new Map();
    let nextId = 1;

    const fakeTimers = {
        setTimeout: (fn, ms) => {
            const id = nextId++;
            timeouts.set(id, { fn, triggerAt: currentTime + ms });
            return id;
        },
        clearTimeout: (id) => timeouts.delete(id),
        now: () => currentTime,
    };

    const ctrl = new ChotuController({
        send: (p) => { sentPayload = p; },
        speak: (s) => { spokenText = s; },
        playChime: () => { chimePlayed = true; },
        onWakeStateChange: (state) => { wakeStates.push(state); },
        timers: fakeTimers,
    });

    // Step 1: User says "Hey Chotu" alone
    const wakeRes = ctrl.handleIncomingTranscript('hey chotu');
    assert.strictEqual(wakeRes.action, 'awake_awaiting_speech');
    assert.strictEqual(spokenText, 'Haan sir!');
    assert.strictEqual(chimePlayed, true);
    assert.strictEqual(ctrl.isAwake, true);
    assert.deepStrictEqual(wakeStates, [true]);

    // Simulate bot speech finishing & grace period passing
    ctrl.onBotSpoke('Haan sir!');
    currentTime += 800; // 800ms after TTS

    // Step 2: User says subsequent command without "hey chotu"
    const cmdRes = ctrl.handleIncomingTranscript('aaj ki sale batao');
    assert.strictEqual(cmdRes.action, 'sent_command');
    assert.strictEqual(cmdRes.command, 'aaj ki sale batao');
    assert.strictEqual(sentPayload.text, 'aaj ki sale batao');
    assert.strictEqual(ctrl.isAwake, false);
    assert.deepStrictEqual(wakeStates, [true, false]);
});

test('ChotuController awake window expires after timeout', () => {
    let currentTime = 30000;
    const timeouts = new Map();
    let nextId = 1;

    const fakeTimers = {
        setTimeout: (fn, ms) => {
            const id = nextId++;
            timeouts.set(id, { fn, triggerAt: currentTime + ms });
            return id;
        },
        clearTimeout: (id) => timeouts.delete(id),
        now: () => currentTime,
    };

    const ctrl = new ChotuController({ timers: fakeTimers });
    ctrl.handleIncomingTranscript('chotu');
    assert.strictEqual(ctrl.isAwake, true);

    // Advance 8001 ms
    currentTime += 8001;
    for (const [id, t] of timeouts.entries()) {
        if (currentTime >= t.triggerAt) {
            timeouts.delete(id);
            t.fn();
        }
    }

    assert.strictEqual(ctrl.isAwake, false);
});

