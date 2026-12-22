import { api, streamChat, errMsg } from './api';
import { useStore } from '../store/store';
import { startMicAnalyser, stopMicAnalyser, micLevel, beginPcmCapture, endPcmCapture, cancelPcmCapture } from './audio';
import { stripWakeWord } from './wake';

const S = () => useStore.getState();

let voicesReady = false;
export function preloadVoices() {
  if (!('speechSynthesis' in window) || voicesReady) return;
  const load = () => { if (speechSynthesis.getVoices().length) voicesReady = true; };
  load();
  speechSynthesis.onvoiceschanged = load;
}

// Per-voice-turn latency breakdown, logged when JARVIS first speaks.
let pendingLatency: { speechEndAt: number; silenceWaitMs: number; transcribeMs: number } | null = null;
function logFirstSpoken() {
  if (!pendingLatency) return;
  const total = ((Date.now() - pendingLatency.speechEndAt) / 1000).toFixed(1);
  S().addLog('info',
    `Voice latency: silence-wait ${(pendingLatency.silenceWaitMs / 1000).toFixed(1)}s, ` +
    `transcribe ${(pendingLatency.transcribeMs / 1000).toFixed(1)}s, ` +
    `first spoken word ${total}s after you stopped speaking`);
  pendingLatency = null;
}

export function speak(text: string, queue = false) {
  const cfg = S().config || {};
  if (cfg.voice?.tts_enabled === false || cfg.tts_enabled === false) return;
  if (!('speechSynthesis' in window)) { S().addLog('warn', 'speechSynthesis unavailable in this runtime'); return; }
  const clean = text.replace(/[*_`#>]/g, '').slice(0, 600);
  if (!clean.trim()) return;
  if (!queue) speechSynthesis.cancel();  // queued sentences play in order
  const u = new SpeechSynthesisUtterance(clean);
  u.rate = Number(cfg.voice?.rate ?? cfg.voice_rate ?? 1.02);
  u.pitch = Number(cfg.voice?.pitch ?? cfg.voice_pitch ?? 0.9);
  const voices = speechSynthesis.getVoices();
  const pref = voices.find((v) => /en[-_]GB/i.test(v.lang) && /male|george|ryan|daniel/i.test(v.name))
    || voices.find((v) => /^en/i.test(v.lang));
  if (pref) u.voice = pref;
  u.onstart = () => { S().set({ aiState: 'speaking' }); logFirstSpoken(); };
  u.onend = u.onerror = () => { if (S().aiState === 'speaking') S().set({ aiState: S().listening ? 'listening' : 'idle' }); };
  speechSynthesis.speak(u);
}
export function stopSpeaking() {
  if ('speechSynthesis' in window) speechSynthesis.cancel();
  if (S().aiState === 'speaking') S().set({ aiState: 'idle' });
}

/** Send a command to the backend; fall back to streamed AI chat for plain
 *  questions when the command route rejects/doesn't handle the text. */
export async function sendCommand(raw: string, confirm = false): Promise<void> {
  const text = raw.trim();
  if (!text) return;
  const s = S();
  if (!confirm) s.addMessage('user', text);
  s.set({ aiState: 'thinking', pendingConfirm: null });
  // Local UI commands that don't need the backend
  const local = text.toLowerCase();
  if (local === '/settings') { s.set({ settingsOpen: true, aiState: 'idle' }); return; }
  if (local === '/memory') { s.set({ tab: 'memory', aiState: 'idle' }); return; }
  if (local === '/help') {
    s.addMessage('jarvis', 'Commands: /note, /weather, /camera, /listen, /vitals, /memory, /reminder, /timer, /settings, /help — or just ask me anything, e.g. "open Chrome", "what\'s the weather", "remind me in 10 minutes".');
    s.set({ aiState: 'idle' }); return;
  }
  // Conversational questions stream token-by-token from the local AI with
  // sentence-level TTS, so JARVIS feels alive instead of waiting in silence.
  // Deterministic commands (apps, media, time, weather…) keep the fast route.
  const deterministic = /^\//.test(text) || /^(open|close|launch|play|pause|stop|resume|volume|mute|unmute|next|previous|lock|sleep|restart|shutdown|shut down|remember|remind|note|timer|search|google|email|send|message|whatsapp|text|call|phone|ring|read|check|watch|what time|what'?s the time|what is the time|what'?s the date|what is the date|what day|weather|how is my system|system status|battery|help|are you there|good (morning|afternoon|evening)|hello|hi\b|hey\b)/i.test(text)
    || /\b(what time is it|battery percentage|system status)\b/i.test(text);
  if (!confirm && !deterministic && S().connected) {
    try {
      const id = s.addMessage('jarvis', '…');
      let acc = ''; let spokenUpTo = 0;
      const full = await streamChat(text, (tok) => {
        acc += tok; S().updateMessage(id, acc);
        // Speak each complete sentence as soon as it lands (don't wait for
        // the next sentence to start — that added seconds of silence).
        const pending = acc.slice(spokenUpTo);
        // Speak on first complete sentence, or earlier at a clause break
        // (comma/semicolon after 6+ words) so voice starts sooner.
        const m = pending.match(/^([\s\S]*?[.!?])\s+/)
          || pending.match(/^((?:\S+\s+){5,}\S+[,;:])\s+/);
        if (m && m[1].trim().length > 2) { speak(m[1], true); spokenUpTo += m[0].length; }
      }, (status) => { if (!acc) S().updateMessage(id, status); },
      (t) => S().addLog('info',
        `AI (${t.model}): first token ${t.first_token_seconds}s, total ${t.total_seconds}s` +
        (t.tokens_per_second ? `, ${t.tokens_per_second} tok/s` : '')));
      S().set({ aiState: 'idle' });
      const rest = full.slice(spokenUpTo).trim();
      if (rest) speak(rest, true);
      else if (!full.trim()) { S().updateMessage(id, "I didn't get a reply from the AI engine, Sir."); }
      return;
    } catch (e: any) {
      const msg = errMsg(e);
      s.addMessage('jarvis', msg);
      speak(msg);
      s.set({ aiState: 'idle' });
      return;
    }
  }
  try {
    const res: any = await api.command(text, confirm);
    if (res?.needs_confirmation) {
      s.set({ pendingConfirm: { text, prompt: res.reply || res.confirmation_prompt || 'Are you sure?' }, aiState: 'idle' });
      s.addMessage('jarvis', res.reply || 'That needs your confirmation first.');
      return;
    }
    const reply = res?.reply || res?.message || (res?.success ? 'Done.' : 'Command completed with no reply.');
    s.addMessage('jarvis', reply);
    s.addLog(res?.success === false ? 'warn' : 'info', `Command "${text}" → ${res?.action || 'ok'}`);
    if (res?.data?.weather) s.set({ weather: normalizeWeather(res.data.weather) });
    s.set({ aiState: 'idle' });
    speak(reply);
  } catch (e: any) {
    // Plain questions: try streamed local AI chat before giving up.
    const looksLikeQuestion = !text.startsWith('/') && !/^(open|close|launch|play|pause|stop|volume|mute|unmute|next|previous)\b/i.test(text);
    if (looksLikeQuestion && S().connected) {
      try {
        const id = s.addMessage('jarvis', '…');
        let acc = '';
        const full = await streamChat(text, (tok) => { acc += tok; S().updateMessage(id, acc); });
        S().set({ aiState: 'idle' });
        speak(full);
        return;
      } catch (e2: any) {
        s.addMessage('jarvis', `I couldn't reach the local AI. ${errMsg(e2)}`);
        s.toast('error', `AI chat failed: ${errMsg(e2)}`);
        s.set({ aiState: 'error' });
        setTimeout(() => S().set({ aiState: 'idle' }), 2600);
        return;
      }
    }
    s.addMessage('jarvis', `That didn't work: ${errMsg(e)}`);
    s.toast('error', `Command failed: ${errMsg(e)}`);
    s.set({ aiState: 'error' });
    setTimeout(() => S().set({ aiState: 'idle' }), 2600);
  }
}

// ---- Always-listen wake mode -------------------------------------------------
// Click the mic once: JARVIS keeps the mic open, uses simple energy VAD to
// capture each utterance, sends it to the backend faster-whisper service,
// and only acts when the wake word is heard (or during a 30s conversation
// window after a wake). Capture pauses while JARVIS speaks or thinks so it
// never hears itself.
const VAD_ON = 0.07;        // level that starts an utterance (sustained 2 polls)
const VAD_OFF = 0.04;       // below this counts as silence
const POLL_MS = 50;
const SILENCE_MS = 500;    // trailing silence that ends an utterance
const MAX_UTTER_MS = 15000;
const MIN_UTTER_MS = 400;
const CONVO_WINDOW_MS = 30000;
const HALLUCINATIONS = new Set([
  'thank you', 'thanks for watching', 'you', 'bye', 'okay', 'ok', 'the',
  '[blank_audio]', '[silence]', 'subtitles by the amara.org community',
]);

let micStream: MediaStream | null = null;
let vadTimer: ReturnType<typeof setInterval> | null = null;
let capturingUtterance = false;
let convoUntil = 0;
let processing = false;

function wakeWord(): string {
  const cfg = S().config || {};
  return String(cfg.voice?.wake_word || 'Jarvis').trim() || 'Jarvis';
}
function jarvisBusy(): boolean {
  const st = S().aiState;
  return processing || st === 'thinking' || st === 'speaking'
    || ('speechSynthesis' in window && speechSynthesis.speaking);
}

async function handleTranscript(rawText: string, durationMs: number, peak: number,
                                latency?: { speechEndAt: number; silenceWaitMs: number; transcribeMs: number }) {
  const text = rawText.trim().replace(/\s+/g, ' ');
  if (!text) return;
  // Always show what was heard, so mishearing is visible/diagnosable.
  S().addLog('info', `Heard: "${text}"`);
  const norm = text.toLowerCase().replace(/[.!?,]+$/g, '').trim();
  if ((durationMs < 900 || peak < 0.12) && HALLUCINATIONS.has(norm)) {
    S().addLog('info', `Ignored likely silence artifact: "${text}"`);
    return;
  }
  const rest = stripWakeWord(text, wakeWord());
  const inConvo = Date.now() < convoUntil;
  if (rest !== null) {
    convoUntil = Date.now() + CONVO_WINDOW_MS;
    if (latency) pendingLatency = latency;
    if (rest) {
      processing = true;
      try { await sendCommand(rest); } finally { processing = false; convoUntil = Date.now() + CONVO_WINDOW_MS; }
    } else {
      const reply = 'Always, Sir. How may I assist you?';
      S().addMessage('jarvis', reply);
      speak(reply);
    }
    return;
  }
  if (inConvo) {
    convoUntil = Date.now() + CONVO_WINDOW_MS;
    if (latency) pendingLatency = latency;
    processing = true;
    try { await sendCommand(text); } finally { processing = false; convoUntil = Date.now() + CONVO_WINDOW_MS; }
    return;
  }
  S().addLog('info', `(no wake word — say "${wakeWord()}, …" to command)`);
}

function startUtterance() {
  if (!micStream || capturingUtterance) return;
  capturingUtterance = true;
  beginPcmCapture(); // seeds with ~600ms pre-roll: "Jarvis" is not clipped
  const startedAt = Date.now();
  let lastLoud = Date.now();
  let peak = 0;
  const watcher = setInterval(async () => {
    if (!capturingUtterance) { clearInterval(watcher); return; }
    const lvl = micLevel();
    peak = Math.max(peak, lvl);
    if (lvl >= VAD_OFF) lastLoud = Date.now();
    const now = Date.now();
    const silenceWaitMs = now - lastLoud;
    if (silenceWaitMs < SILENCE_MS && now - startedAt < MAX_UTTER_MS && S().listening) return;
    clearInterval(watcher);
    capturingUtterance = false;
    const durationMs = now - startedAt;
    const blob = endPcmCapture();
    if (!S().listening || durationMs < MIN_UTTER_MS || !blob || blob.size < 4000) return;
    processing = true;
    S().set({ aiState: 'thinking' });
    const transcribeStartedAt = Date.now();
    try {
      const res: any = await api.transcribe(blob);
      const transcribeMs = res?.transcribe_ms ?? (Date.now() - transcribeStartedAt);
      if (res?.success && res.text) {
        await handleTranscript(String(res.text), durationMs, peak,
          { speechEndAt: lastLoud, silenceWaitMs, transcribeMs });
      } else if (res?.success) {
        S().addLog('info', 'Heard: (nothing clear — try speaking closer to the mic)');
      } else if (res?.reason) S().addLog('warn', `Transcription: ${res.reason}`);
    } catch (e: any) {
      S().addLog('warn', `Transcription failed: ${errMsg(e)}`);
      S().toast('error', `Voice transcription failed: ${errMsg(e)}`);
    } finally {
      processing = false;
      if (S().listening && S().aiState === 'thinking') S().set({ aiState: 'listening' });
    }
  }, POLL_MS);
}

export async function toggleListening(force?: boolean) {
  const s = S();
  const next = force !== undefined ? force : !s.listening;
  if (!next) {
    if (vadTimer) { clearInterval(vadTimer); vadTimer = null; }
    capturingUtterance = false;
    cancelPcmCapture();
    micStream = null;
    convoUntil = 0;
    stopMicAnalyser();
    s.set({ listening: false, aiState: s.aiState === 'listening' ? 'idle' : s.aiState });
    s.addLog('info', 'Listening stopped');
    return;
  }
  if (s.listening) return;
  try {
    micStream = await startMicAnalyser();
  } catch (e: any) {
    s.toast('error', `Microphone unavailable: ${e?.message || e}`);
    s.set({ aiState: 'error' });
    setTimeout(() => S().set({ aiState: 'idle' }), 2600);
    return;
  }
  s.set({ listening: true, aiState: 'listening' });
  const word = wakeWord();
  s.addLog('info', `Listening for "${word}"…`);
  s.toast('info', `Listening — say "${word}, …" (click mic again to stop)`);
  // Warm the speech model in the background; first time downloads ~140MB.
  const stt = s.voiceStatus?.stt;
  if (!stt?.ready) {
    s.toast('info', 'Preparing speech model… first time downloads ~140MB, please wait.');
    api.voiceWarmup()
      .then(async () => {
        S().addLog('info', 'Speech model ready');
        S().toast('success', `Speech ready — say "${word}, open Chrome"`);
        try { S().set({ voiceStatus: await api.voiceStatus() }); } catch { /* keep old */ }
      })
      .catch((e: any) => {
        S().addLog('warn', `Speech model warmup failed: ${errMsg(e)}`);
        S().toast('error', `Speech model failed: ${errMsg(e)}`);
      });
  }
  let loudPolls = 0;
  vadTimer = setInterval(() => {
    if (!S().listening || capturingUtterance || jarvisBusy()) { loudPolls = 0; return; }
    if (micLevel() >= VAD_ON) {
      loudPolls += 1;
      if (loudPolls >= 2) { loudPolls = 0; startUtterance(); }
    } else {
      loudPolls = 0;
    }
  }, POLL_MS);
}

/** Backend weather uses temperature/feels_like/wind_speed + daily temp_max/min;
 *  normalise to the panel's temp_c/feels_like_c/wind_kph/max_c/min_c. */
export function normalizeWeather(w: any): any {
  if (!w || typeof w !== 'object') return null;
  return {
    ...w,
    temp_c: w.temp_c ?? w.temperature ?? null,
    feels_like_c: w.feels_like_c ?? w.feels_like ?? null,
    wind_kph: w.wind_kph ?? w.wind_speed ?? null,
    daily: Array.isArray(w.daily)
      ? w.daily.map((d: any) => ({ ...d, max_c: d.max_c ?? d.temp_max ?? null, min_c: d.min_c ?? d.temp_min ?? null }))
      : w.daily,
  };
}

export async function refreshWeather(q?: string) {
  try {
    const raw: any = await api.weather(q);
    if (raw?.success === false) {
      // e.g. offline with no cache — keep previous weather, don't show NaN.
      S().addLog('warn', `Weather unavailable: ${raw.reason || 'unknown reason'}`);
      if (q) S().toast('warning', `Weather unavailable for ${q}: ${raw.reason || ''}`);
      return;
    }
    const w = normalizeWeather(raw);
    S().set({ weather: w });
    S().addLog('info', `Weather updated: ${w.location || q || 'current location'} ${w.temp_c ?? ''}°C`);
  } catch (e: any) {
    S().addLog('warn', `Weather failed: ${errMsg(e)}`);
    if (q) S().toast('error', `Weather failed: ${errMsg(e)}`);
  }
}
export async function refreshStatuses() {
  const jobs: Array<[string, Promise<any>, string]> = [
    ['ai', api.aiStatus(), 'aiStatus'],
    ['voice', api.voiceStatus(), 'voiceStatus'],
    ['vision', api.visionStatus(), 'visionStatus'],
    ['config', api.getConfig(), 'config'],
  ];
  for (const [name, p, key] of jobs) {
    try { S().set({ [key]: await p } as any); }
    catch (e: any) { S().addLog('warn', `${name} status unavailable: ${errMsg(e)}`); }
  }
}
