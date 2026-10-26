// static/js/chotu.js
// Pure ChotuController and Wake / Confirm Grammar logic
// Supports browser window as well as Node.js CommonJS environment

function levenshtein(a, b) {
    if (!a || !b) return (a || '').length + (b || '').length;
    const dp = Array.from({ length: a.length + 1 }, () => Array(b.length + 1).fill(0));
    for (let i = 0; i <= a.length; i++) dp[i][0] = i;
    for (let j = 0; j <= b.length; j++) dp[0][j] = j;

    for (let i = 1; i <= a.length; i++) {
        for (let j = 1; j <= b.length; j++) {
            if (a[i - 1] === b[j - 1]) {
                dp[i][j] = dp[i - 1][j - 1];
            } else {
                dp[i][j] = 1 + Math.min(dp[i - 1][j], dp[i][j - 1], dp[i - 1][j - 1]);
            }
        }
    }
    return dp[a.length][b.length];
}

const EXACT_SINGLE_ALIASES = new Set([
    'chotu', 'chhotu', 'choto', 'saarthi', 'छोटू', 'छोटो', 'सारथी'
]);

const WAKE_PREFIXES = new Set([
    'hey', 'ok', 'okay', 'hello', 'hi', 'हे', 'ओके', 'हेलो', 'हाय'
]);

const YES_TOKENS = new Set([
    "haan", "ha", "han", "theek", "bilkul", "zaroor",
    "yes", "ok", "okay", "confirm", "sure", "proceed",
    "ho", "hoy", "hoo", "chalu", "kara",
    "हाँ", "हां", "हो", "ठीक", "बिल्कुल", "ओके", "करा"
]);

const NO_TOKENS = new Set([
    "nahi", "na", "naa", "mat", "chhoddo", "band", "ruko",
    "no", "cancel", "stop", "abort", "nope", "never",
    "nako", "thamba", "naahi",
    "नहीं", "ना", "मत", "छोड़ो", "नको", "रुको", "बंद"
]);

const FILLER_TOKENS = new Set([
    "karo", "kar", "do", "de", "dena", "hai", "ji", "please",
    "करो", "कर", "दो", "दे", "देना", "है", "जी"
]);

const YES_PHRASES = new Set([
    "haan kar do", "kar do", "hoy kara", "theek hai",
    "haan theek", "ok kar do", "yes kar do",
    "हाँ कर दो", "ठीक है", "हो कर"
]);

const NO_PHRASES = new Set([
    "cancel karo", "nahi karo", "band karo", "mat karo",
    "chhoddo yaar", "no cancel", "cancel kar",
    "नहीं करो", "मत करो", "छोड़ दो"
]);

function stripWakePhrase(rawText) {
    if (!rawText) return null;
    let text = rawText.toLowerCase().replace(/[।॥\u200d!?,.\-\'"`;:]/g, ' ').trim();
    text = text.replace(/\s+/g, ' ');
    const tokens = text.split(' ').filter(Boolean);
    if (tokens.length === 0) return null;

    // Rule A: Single-word alias (must be exact match)
    if (EXACT_SINGLE_ALIASES.has(tokens[0])) {
        return tokens.slice(1).join(' ').trim();
    }

    // Rule B: Two-token form with prefix (hey/ok/hello + core)
    if (tokens.length >= 2 && WAKE_PREFIXES.has(tokens[0])) {
        const second = tokens[1];
        if (EXACT_SINGLE_ALIASES.has(second) || levenshtein(second, 'chotu') <= 1) {
            return tokens.slice(2).join(' ').trim();
        }
    }

    return null;
}

function parseConfirmIntent(rawText) {
    if (!rawText) return 'new_command';
    let text = rawText.toLowerCase().replace(/[।॥\u200d!?,.\-\'"`;:]/g, ' ').trim();
    text = text.replace(/\s+/g, ' ');
    if (!text) return 'new_command';

    // Step 1: Whitelist phrases (exact match)
    if (YES_PHRASES.has(text)) return 'yes';
    if (NO_PHRASES.has(text)) return 'no';

    // Step 2: Tokenize and strip filler tokens
    const tokens = text.split(' ').filter(Boolean);
    const remaining = tokens.filter(t => !FILLER_TOKENS.has(t));
    if (remaining.length === 0) return 'new_command';

    // Step 3: Check composition of remaining tokens
    const hasYes = remaining.some(t => YES_TOKENS.has(t));
    const hasNo = remaining.some(t => NO_TOKENS.has(t));

    if (hasYes && hasNo) return 'mixed';
    if (remaining.every(t => YES_TOKENS.has(t))) return 'yes';
    if (remaining.every(t => NO_TOKENS.has(t))) return 'no';

    return 'new_command';
}

class ChotuController {
    constructor(options = {}) {
        this.send = options.send || (() => Promise.resolve());
        this.speak = options.speak || (() => {});
        this.playChime = options.playChime || (() => {});
        this.onWakeStateChange = options.onWakeStateChange || (() => {});
        this.awakeTimeoutMs = options.awakeTimeoutMs || 8000;
        this.timers = options.timers || {
            setTimeout: (fn, ms) => setTimeout(fn, ms),
            clearTimeout: (id) => clearTimeout(id),
            now: () => Date.now(),
        };

        this.expecting = 'command'; // 'command' | 'confirm'
        this.pendingId = null;
        this.isHighRisk = false;
        this.confirmTimer = null;
        this.isAwake = false;
        this.awakeTimer = null;
        this.lastBotSpeech = '';
        this.ttsEndTime = 0;
    }

    onBotSpoke(text) {
        this.lastBotSpeech = (text || '').toLowerCase().trim();
        this.ttsEndTime = this.timers.now();
    }

    startAwakeWindow() {
        this.clearAwakeWindow();
        this.isAwake = true;
        this.onWakeStateChange(true);
        this.awakeTimer = this.timers.setTimeout(() => {
            this.clearAwakeWindow();
        }, this.awakeTimeoutMs);
    }

    clearAwakeWindow() {
        if (this.awakeTimer) {
            this.timers.clearTimeout(this.awakeTimer);
            this.awakeTimer = null;
        }
        if (this.isAwake) {
            this.isAwake = false;
            this.onWakeStateChange(false);
        }
    }

    handleIncomingTranscript(rawTranscript) {
        const now = this.timers.now();
        // ~700ms post-TTS grace period
        if (now - this.ttsEndTime < 700) {
            return { action: 'ignored_grace_period' };
        }

        const clean = (rawTranscript || '').toLowerCase().trim();

        // Echo cancellation: ignore if matches bot's utterance
        if (this.lastBotSpeech && this.isEcho(clean, this.lastBotSpeech)) {
            return { action: 'ignored_echo' };
        }

        if (this.expecting === 'confirm') {
            return this.processConfirmResponse(clean);
        } else {
            return this.processCommandUtterance(clean);
        }
    }

    processCommandUtterance(transcript) {
        const stripResult = stripWakePhrase(transcript);

        // Case 1: Utterance has wake phrase alone e.g. "Hey Chotu" / "Chotu"
        if (stripResult !== null && stripResult.length === 0) {
            this.playChime();
            this.speak("Haan sir!");
            this.startAwakeWindow();
            return { action: 'awake_awaiting_speech', reply: 'Haan sir!' };
        }

        // Case 2: Utterance has wake phrase + command e.g. "Hey Chotu 2 doodh add karo"
        if (stripResult !== null && stripResult.length > 0) {
            this.playChime();
            this.clearAwakeWindow();
            this.send({ text: stripResult, source: 'voice' });
            return { action: 'sent_command', command: stripResult };
        }

        // Case 3: No wake phrase in transcript
        if (this.isAwake) {
            // Chotu was already awake from prior "Hey Chotu"! Execute subsequent utterance directly.
            this.clearAwakeWindow();
            this.send({ text: transcript, source: 'voice' });
            return { action: 'sent_command', command: transcript };
        }

        return { action: 'ignored_non_wake' };
    }

    processConfirmResponse(transcript) {
        // Strip wake phrase before parsing confirm intent
        const stripped = stripWakePhrase(transcript);
        const hadWake = stripped !== null;
        const textToParse = hadWake ? stripped : transcript;

        const intent = parseConfirmIntent(textToParse);

        if (intent === 'yes') {
            if (this.isHighRisk && !hadWake) {
                this.speak("Stock ya paise ke liye 'Hey Chotu haan' bolo ya button dabao.");
                return { action: 'reject_bare_yes_high_risk' };
            }
            const pendingId = this.pendingId;
            this.clearConfirmWindow();
            this.send({
                action: 'confirm',
                pending_id: pendingId,
                source: hadWake ? 'voice' : 'text',
                text: transcript
            });
            return { action: 'confirmed' };
        } else if (intent === 'no') {
            const pendingId = this.pendingId;
            this.clearConfirmWindow();
            this.send({ action: 'cancel', pending_id: pendingId });
            this.speak("Cancel kar diya.");
            return { action: 'cancelled' };
        } else if (intent === 'mixed') {
            this.speak("Haan ya Nahi?", 1.25);
            return { action: 'clarify_mixed' };
        } else {
            // new_command -> cancel pending, execute new utterance
            const pendingId = this.pendingId;
            this.clearConfirmWindow();
            this.send({ action: 'cancel', pending_id: pendingId });
            return this.processCommandUtterance(transcript);
        }
    }

    startConfirmWindow(pendingId, isHighRisk = false) {
        this.clearConfirmWindow();
        this.expecting = 'confirm';
        this.pendingId = pendingId;
        this.isHighRisk = isHighRisk;

        this.confirmTimer = this.timers.setTimeout(() => {
            const expiredPendingId = this.pendingId;
            this.clearConfirmWindow();
            this.speak("Time ho gaya. Action cancel kar diya.");
            this.send({ action: 'cancel', pending_id: expiredPendingId });
        }, 10000);
    }

    clearConfirmWindow() {
        if (this.confirmTimer) {
            this.timers.clearTimeout(this.confirmTimer);
            this.confirmTimer = null;
        }
        this.expecting = 'command';
        this.pendingId = null;
        this.isHighRisk = false;
    }

    isEcho(input, botText) {
        if (!botText || !input) return false;
        if (botText.includes(input) || input.includes(botText)) return true;
        return levenshtein(input, botText) <= 2;
    }
}

// Universal module export
if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
        ChotuController,
        stripWakePhrase,
        parseConfirmIntent,
        levenshtein
    };
} else if (typeof window !== 'undefined') {
    window.ChotuController = ChotuController;
    window.stripWakePhrase = stripWakePhrase;
    window.parseConfirmIntent = parseConfirmIntent;
    window.levenshtein = levenshtein;
}
