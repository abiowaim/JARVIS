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

let piperQueue: Promise<void> = Promise.resolve();
let piperAudio: HTMLAudioElement | null = null;

export function speak(text: string, queue = false, rateOverride?: number) {
  const cfg = S().config || {};
  if (cfg.voice?.tts_enabled === false || cfg.tts_enabled === false) return;
  const clean = text.replace(/[*_`#>]/g, '').slice(0, 600);
  if (!clean.trim()) return;
  const piperReady = (S().voiceStatus?.piper?.any_downloaded || S().voiceStatus?.piper?.downloaded) && S().voiceStatus?.piper?.available;
  if (piperReady) {
    if (!queue) { piperQueue = Promise.resolve(); try { piperAudio?.pause(); } catch { /* noop */ } }
    piperQueue = piperQueue.then(async () => {
      const blob = await api.speakWav(clean);
      if (!blob) { speakWindows(clean, queue, rateOverride); return; }
      await new Promise<void>((resolve) => {
        const url = URL.createObjectURL(blob);
        piperAudio = new Audio(url);
        piperAudio.playbackRate = rateOverride ? rateOverride / Number(cfg.voice?.rate ?? 1.02) : 1;
        piperAudio.onplay = () => { S().set({ aiState: 'speaking' }); logFirstSpoken(); };
        piperAudio.onended = piperAudio.onerror = () => {
          URL.revokeObjectURL(url);
          if (S().aiState === 'speaking') S().set({ aiState: S().listening ? 'listening' : 'idle' });
          resolve();
        };
        piperAudio.play().catch(() => resolve());
      });
    }).catch(() => { /* queue never breaks */ });
    return;
  }
  speakWindows(clean, queue, rateOverride);
}

function speakWindows(clean: string, queue = false, rateOverride?: number) {
  const cfg = S().config || {};
  if (!('speechSynthesis' in window)) { S().addLog('warn', 'speechSynthesis unavailable in this runtime'); return; }
  if (!queue) speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(clean);
  u.rate = rateOverride ?? Number(cfg.voice?.rate ?? cfg.voice_rate ?? 1.02);
  u.pitch = Number(cfg.voice?.pitch ?? cfg.voice_pitch ?? 0.9);
  const voices = speechSynthesis.getVoices();
  const urduText = /[\u0600-\u06FF]/.test(clean)
    || ['ur', 'mix'].includes(String(cfg.general?.language || 'mix'));
  const pref = (urduText && voices.find((v) => /^ur/i.test(v.lang)))
    || voices.find((v) => /en[-_]GB/i.test(v.lang) && /male|george|ryan|daniel/i.test(v.name))
    || voices.find((v) => /^en/i.test(v.lang));
  if (urduText && pref && /^ur/i.test(pref.lang)) u.lang = pref.lang;
  if (pref) u.voice = pref;
  u.onstart = () => { S().set({ aiState: 'speaking' }); logFirstSpoken(); };
  u.onend = u.onerror = () => { if (S().aiState === 'speaking') S().set({ aiState: S().listening ? 'listening' : 'idle' }); };
  speechSynthesis.speak(u);
}
export function stopSpeaking() {
  if ('speechSynthesis' in window) speechSynthesis.cancel();
  try { piperAudio?.pause(); } catch { /* noop */ }
  piperQueue = Promise.resolve();
  if (S().aiState === 'speaking') S().set({ aiState: 'idle' });
}


/** Switch HUD theme instantly + persist to backend config (v2.0.9).
 *  'jarvis' = classic cyan, 'crimson' = red/black special mode. */
export function setThemeMode(mode: 'jarvis' | 'crimson', announce = false) {
  const s = S();
  s.set({ theme: mode });
  document.documentElement.dataset.theme = mode;
  const cfg = s.config || {};
  const next = { ...cfg, appearance: { ...(cfg.appearance || {}), theme_mode: mode } };
  s.set({ config: next });
  api.putConfig(next).catch(() => { /* backend offline: UI theme still applied */ });
  s.addLog('info', mode === 'crimson' ? '🔴 Crimson Mode activated' : '🔵 JARVIS mode restored');
  if (announce) {
    const reply = mode === 'crimson' ? 'Crimson Mode activated, Sir.' : 'JARVIS mode restored, Sir.';
    s.addMessage('jarvis', reply);
    speak(reply);
  }
}
/** Apply always-available window settings from config via Electron IPC. */
export function applyGeneralFromConfig(cfg: any) {
  const g = cfg?.general || {};
  const el = (window as any).jarvisElectron;
  if (!el) return;
  if ('autostart' in g) el.setAutostart?.(!!g.autostart);
  el.setMinimizeToTray?.(g.minimize_to_tray !== false);
  el.setCloseToTray?.(g.close_to_tray !== false);
  el.setMiniMode?.(g.mini_mode !== false);
  el.setMiniAutoShow?.(g.mini_auto_show !== false);
  if ('always_on_top' in g) el.setAlwaysOnTop?.(!!g.always_on_top);
  if ('fullscreen' in g) el.setFullscreen?.(!!g.fullscreen);
}
/** Wake-word listening should be on if auto-listen is enabled AND the
 *  user has granted microphone permission (or Full control). */
export function shouldAutoListen(cfg: any): boolean {
  const g = cfg?.general || {};
  const privacy = cfg?.privacy || {};
  const voice = cfg?.voice || {};
  return g.auto_listen !== false
    && voice.wake_word_enabled !== false
    && !!(privacy.microphone_permission || privacy.full_control);
}
let greeted = false;
export function maybeReadyGreeting(cfg: any) {
  if (greeted || !cfg?.general?.ready_greeting) return;
  greeted = true;
  speak('Jarvis is ready, Sir.');
}
export function applyThemeFromConfig(cfg: any) {
  const mode = cfg?.appearance?.theme_mode === 'crimson' ? 'crimson' : 'jarvis';
  S().set({ theme: mode, showEarth: !!cfg?.appearance?.show_earth });
  document.documentElement.dataset.theme = mode;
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
  // Theme commands (v2.0.9): instant local switch, persisted to config.
  const themeMatch = local
    .match(/^(?:jarvis[,\s]+)?(?:activate|enable|switch to|turn on|start)?\s*(crimson|red|jarvis|cyan|classic|normal)(?: mode| theme)?[.!?]?$/);
  if (themeMatch && /(mode|theme|activate|switch)/.test(local)) {
    setThemeMode(themeMatch[1] === 'crimson' || themeMatch[1] === 'red' ? 'crimson' : 'jarvis', true);
    s.set({ aiState: 'idle' });
    return;
  }
  // Lecture Mode commands (teacher)
  const lectureMatch = text.match(/^(?:explain|teach|lecture on|start lecture(?: on)?)\s+(.+?)(?:\s+to (?:my )?(?:students|class))?$/i);
  if (lectureMatch && !confirm) { await startLecture(lectureMatch[1].trim()); return; }
  if (/^(next point|next section|continue lecture)$/i.test(text)) { lectureControl('next'); s.set({ aiState: 'idle' }); return; }
  if (/^(previous point|previous section|go back)$/i.test(text) && S().lecture) { lectureControl('prev'); s.set({ aiState: 'idle' }); return; }
  if (/^(pause lecture|pause the lecture)$/i.test(text)) { lectureControl('pause'); s.set({ aiState: 'idle' }); return; }
  if (/^(resume lecture|continue)$/i.test(text) && S().lecture) { lectureControl('resume'); return; }
  if (/^(end lecture|stop lecture|finish lecture)$/i.test(text)) { lectureControl('end'); s.set({ aiState: 'idle' }); return; }
  // Conversational questions stream token-by-token from the local AI with
  // sentence-level TTS, so JARVIS feels alive instead of waiting in silence.
  // Deterministic commands (apps, media, time, weather…) keep the fast route.
  const deterministic = /^\//.test(text)
    || /^(?:jarvis[,\s]+)?(?:please[,\s]+)?(?:open|close|launch|play|pause|stop|resume|volume|mute|unmute|next|previous|lock|sleep|restart|shutdown|shut down|remember|remind|note|timer|search|google|email|send|message|whatsapp|text|call|phone|ring|read|check|watch|move|wiggle|shake|click|double[ -]?click|right[ -]?click|middle[ -]?click|tap|scroll|type|write|press|drag|select all|copy|paste|cut|undo|redo|page down|page up|what time|what'?s the time|what is the time|what'?s the date|what is the date|what day|what can you do|weather|how is my system|system status|battery|help|are you there|good (morning|afternoon|evening)|hello|hi\b|hey\b|setup|set up|schedule|arrange|book|research|draft|reply|seo|audit|keyword|explain|teach|lecture|stop task|what'?s on my screen|read this screen|show me|can you (move|control|click|type|scroll|drag|see|watch|play chess|teach|call|message|email|open))/i.test(text)
    || /\b(what time is it|battery percentage|system status|move my mouse|control my (mouse|screen))\b/i.test(text)
    || /\b(kholo|band karo|chalao|bhejo|parho|likho|batao|lagao|ghumao|karo|samjhao|parhao|shukriya|salam)\b/i.test(text)
    || /[\u0600-\u06FF]/.test(text)
    || /^(execution mode|mini mode|mini logo|detail mein|browser search|take screenshot|screenshot|read clipboard|copy selected|minimize window|maximize window|snap window|brightness)/i.test(text);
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
    const res: any = await api.command(text, confirm, lastSpeakerMatched);
    if (res?.data?.locked) window.dispatchEvent(new CustomEvent('jarvis-locked'));
    if (res?.needs_confirmation) {
      s.set({ pendingConfirm: { text, prompt: res.reply || res.confirmation_prompt || 'Are you sure?' }, aiState: 'idle' });
      s.addMessage('jarvis', res.reply || 'That needs your confirmation first.');
      speak((res.reply || '').length > 350
        ? 'Draft ready on screen, Sir. Please read it and confirm before I send.'
        : (res.reply || 'That needs your confirmation first, Sir.'));
      return;
    }
    const reply = res?.reply || res?.message || (res?.success ? 'Done.' : 'Command completed with no reply.');
    s.addMessage('jarvis', reply);
    s.addLog(res?.success === false ? 'warn' : 'info', `Command "${text}" → ${res?.action || 'ok'}`);
    if (res?.data?.weather) s.set({ weather: normalizeWeather(res.data.weather) });
    if (res?.data?.theme === 'crimson' || res?.data?.theme === 'jarvis') setThemeMode(res.data.theme);
    if (typeof res?.data?.mini_mode === 'boolean') {
      (window as any).jarvisElectron?.setMiniMode?.(res.data.mini_mode);
      const c = S().config || {};
      S().set({ config: { ...c, general: { ...(c.general || {}), mini_mode: res.data.mini_mode } } });
    }
    s.set({ aiState: 'idle' });
    // Long replies (drafts, audits, blog posts): speak the opening only,
    // full text stays on screen / in the saved file.
    speak(reply.length > 450
      ? reply.slice(0, 220).replace(/\s+\S*$/, '') + '. Baqi screen par hai, Sir.'
      : reply);
  } catch (e: any) {
    // Plain questions: try streamed local AI chat before giving up.
    const looksLikeQuestion = !text.startsWith('/') && !/^(open|close|launch|play|pause|stop|volume|mute|unmute|next|previous|move|wiggle|click|scroll|type|write|press|drag|tap)\b/i.test(text);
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
// Noise gate (v2.1.0): mic sensitivity slider scales thresholds so TV /
// background voices don't trigger; wake word + enrolled speaker do the rest.
function vadThresholds() {
  const sens = Number(S().config?.voice_noise?.mic_sensitivity ?? 0.5);
  const scale = 1.6 - Math.max(0, Math.min(1, sens)) * 1.1; // 0.5..1.6
  return { on: 0.07 * scale, off: 0.04 * scale };
}
let lastSpeakerMatched: boolean | null = null;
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
    if (lvl >= vadThresholds().off) lastLoud = Date.now();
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
      // Voice authorization: verify enrolled speaker before acting.
      if (S().config?.security?.voice_auth_enabled) {
        try {
          const v: any = await api.verifyVoice(blob);
          lastSpeakerMatched = !!v?.matched;
          S().addLog(v?.matched ? 'info' : 'warn',
            v?.matched ? `🔐 Voice pehchani: ${v.name} (${v.score})`
                       : `🔒 Unknown voice ignore (score ${v?.score ?? 0})`);
          if (!v?.matched) { processing = false; return; }
        } catch { lastSpeakerMatched = null; }
      } else lastSpeakerMatched = null;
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
    if (micLevel() >= vadThresholds().on) {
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
    try { const v = await p; S().set({ [key]: v } as any); if (key === 'config') { applyThemeFromConfig(v); applyGeneralFromConfig(v); } }
    catch (e: any) { S().addLog('warn', `${name} status unavailable: ${errMsg(e)}`); }
  }
}

// ---- Lecture Mode (teacher) ---------------------------------------------
// Slide model (lectureIndex): 0 = title/hook/objectives, 1..N = sections,
// N+1 = summary, N+2 = quiz & homework. Delivery is spoken at a measured
// teaching pace; quiz answers are never spoken (board hides them too).
const LECTURE_RATE = 0.95;

const asSentence = (t: string) => {
  const s = String(t || '').trim();
  return s && !/[.!?…]["']?$/.test(s) ? `${s}.` : s;
};

/** speak() truncates at 600 chars, so long lecture scripts are chunked on
 *  sentence boundaries and queued — the class hears the whole section. */
function speakLecture(text: string, queueFirst = false) {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (!clean) return;
  const sentences = clean.match(/[^.!?]+[.!?]+["']?\s*|[^.!?]+$/g) || [clean];
  const chunks: string[] = [];
  let cur = '';
  for (const sent of sentences) {
    if (sent.length > 520) {
      if (cur.trim()) { chunks.push(cur.trim()); cur = ''; }
      let rest = sent.trim();
      while (rest.length > 520) {
        const cut = rest.lastIndexOf(' ', 520);
        const at = cut > 200 ? cut : 520;
        chunks.push(rest.slice(0, at).trim());
        rest = rest.slice(at).trim();
      }
      cur = rest;
    } else if (cur && (cur + sent).length > 520) {
      chunks.push(cur.trim());
      cur = sent;
    } else {
      cur += sent;
    }
  }
  if (cur.trim()) chunks.push(cur.trim());
  chunks.forEach((chunk, i) => speak(chunk, i > 0 || queueFirst, LECTURE_RATE));
}

const quizQuestion = (item: any): string =>
  (typeof item === 'string' ? item : String(item?.q || item?.question || '')).trim();

export async function startLecture(topic: string) {
  const s = S();
  s.set({ aiState: 'thinking' });
  s.addLog('info', `Preparing lecture: ${topic}`);
  s.toast('info', 'Preparing your lecture, Sir…');
  speak('Preparing your lecture, Sir…');
  try {
    const res: any = await api.lectureGenerate(topic);
    const lecture = res?.lecture;
    if (!lecture) throw new Error('backend returned no lecture');
    s.set({ lecture, lectureIndex: 0, lecturePlaying: true, aiState: 'idle' });
    s.addMessage('jarvis',
      `Lecture ready: ${lecture.topic} (${(lecture.sections || []).length} sections). ` +
      `Objectives: ${(lecture.objectives || []).join('; ')}`);
    if (lecture.note) {
      // Honesty first: template fallback is announced, not passed off as AI.
      s.toast('warning', lecture.note);
      s.addMessage('jarvis', lecture.note);
      speak(lecture.note, false, LECTURE_RATE);
      speakLectureSection(0, true); // hook queues after the note
    } else {
      speakLectureSection(0);
    }
  } catch (e: any) {
    s.toast('error', `Lecture failed: ${errMsg(e)}`);
    speak('Sorry, Sir, I could not prepare the lecture. Please check the AI engine and try again.');
    s.set({ aiState: 'error' });
    setTimeout(() => S().set({ aiState: 'idle' }), 2600);
  }
}

export function speakLectureSection(index: number, queueFirst = false) {
  const { lecture } = S();
  if (!lecture) return;
  const sections: any[] = lecture.sections || [];
  const totalSlides = sections.length + 3; // title + sections + summary + quiz
  const slide = Math.min(Math.max(index, 0), totalSlides - 1);
  S().set({ lectureIndex: slide, lecturePlaying: true });

  let script = '';
  if (slide === 0) {
    // Title slide: hook first, then objectives and prerequisites.
    const parts = [lecture.hook
      ? asSentence(lecture.hook)
      : `Assalam o alaikum, students. Today we will learn ${lecture.topic}.`];
    if ((lecture.objectives || []).length) {
      parts.push(`By the end of this lecture, you will be able to: ${lecture.objectives.join('; ')}.`);
    }
    if ((lecture.prerequisites || []).length) {
      parts.push(`This lecture builds on: ${lecture.prerequisites.join('; ')}.`);
    }
    parts.push('Notebooks ready, students. Let us begin.');
    script = parts.join(' ');
  } else if (slide <= sections.length) {
    const i = slide - 1;
    const section = sections[i];
    const transitions = [
      `Let us begin with section 1 of ${sections.length}: ${section.heading}.`,
      `Now, students, note this point. Section ${i + 1} of ${sections.length}: ${section.heading}.`,
      `Moving on to section ${i + 1} of ${sections.length}: ${section.heading}.`,
      `Next, section ${i + 1} of ${sections.length}: ${section.heading}.`,
    ];
    const parts = [i === 0 ? transitions[0] : transitions[1 + ((i - 1) % 3)]];
    if (section.definition) parts.push(`Definition: ${asSentence(section.definition)}`);
    // The title slide already greeted the class — drop a repeated greeting.
    const spoken = String(section.spoken || '').trim()
      .replace(/^(assalam[^.!?]*|hello[^.!?]*|good (morning|afternoon|evening)[^.!?]*|welcome[^.!?]*)[.!?]\s*/i, '');
    parts.push(spoken || (section.points || []).map(asSentence).join(' '));
    if (section.check) parts.push(`Quick check, students: ${asSentence(section.check)} Think for a moment before you answer.`);
    script = parts.filter(Boolean).join(' ');
  } else if (slide === sections.length + 1) {
    const headings = sections.map((sec) => sec.heading).filter(Boolean);
    script = `To summarise today's lecture on ${lecture.topic}. ${asSentence(lecture.summary || '')}` +
      (headings.length ? ` In this lecture we covered: ${headings.join(', ')}.` : '');
  } else {
    // Quiz slide: questions only — answers stay hidden on the board.
    const questions: string[] = (lecture.quiz || []).map(quizQuestion).filter(Boolean);
    const parts = ['Now, a short quiz. Write your answers in your notebooks.'];
    questions.forEach((q, i) => parts.push(`Question ${i + 1}: ${asSentence(q)}`));
    if (lecture.homework) parts.push(`And your homework: ${asSentence(lecture.homework)}`);
    parts.push('That concludes today\'s lecture. Well done, students.');
    script = parts.join(' ');
  }
  speakLecture(script, queueFirst);
}

export function lectureControl(cmd: 'next' | 'prev' | 'pause' | 'resume' | 'end') {
  const s = S();
  if (!s.lecture) return;
  const totalSlides = (s.lecture.sections || []).length + 3;
  if (cmd === 'next') {
    if (s.lectureIndex >= totalSlides - 1) { s.addLog('info', 'Lecture: already on the final slide'); return; }
    stopSpeaking();
    speakLectureSection(s.lectureIndex + 1);
  } else if (cmd === 'prev') {
    if (s.lectureIndex <= 0) { s.addLog('info', 'Lecture: already on the first slide'); return; }
    stopSpeaking();
    speakLectureSection(s.lectureIndex - 1);
  } else if (cmd === 'pause') { stopSpeaking(); s.set({ lecturePlaying: false }); }
  else if (cmd === 'resume') speakLectureSection(s.lectureIndex);
  else if (cmd === 'end') {
    stopSpeaking();
    const lecture = s.lecture;
    s.set({ lecture: null, lectureIndex: 0, lecturePlaying: false });
    api.lectureSave(lecture)
      .then((r: any) => s.toast('success', `Lecture notes saved: ${r.path}`))
      .catch((e: any) => s.toast('error', `Could not save lecture notes: ${errMsg(e)}`));
    speak('Lecture ended, Sir. Notes saved in your Documents.', false, LECTURE_RATE);
  }
}
