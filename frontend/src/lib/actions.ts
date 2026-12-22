import { api, streamChat, errMsg } from './api';
import { useStore } from '../store/store';
import { startMicAnalyser, stopMicAnalyser } from './audio';

const S = () => useStore.getState();

export function speak(text: string) {
  const cfg = S().config || {};
  if (cfg.voice?.tts_enabled === false || cfg.tts_enabled === false) return;
  if (!('speechSynthesis' in window)) { S().addLog('warn', 'speechSynthesis unavailable in this runtime'); return; }
  const clean = text.replace(/[*_`#>]/g, '').slice(0, 600);
  if (!clean.trim()) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(clean);
  u.rate = Number(cfg.voice?.rate ?? cfg.voice_rate ?? 1.02);
  u.pitch = Number(cfg.voice?.pitch ?? cfg.voice_pitch ?? 0.9);
  const voices = speechSynthesis.getVoices();
  const pref = voices.find((v) => /en[-_]GB/i.test(v.lang) && /male|george|ryan|daniel/i.test(v.name))
    || voices.find((v) => /^en/i.test(v.lang));
  if (pref) u.voice = pref;
  u.onstart = () => S().set({ aiState: 'speaking' });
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
    if (res?.data?.weather) s.set({ weather: res.data.weather });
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

let recognition: any = null;
/** Wake-word / push-to-talk toggle. Uses Web Speech recognition when the
 *  runtime provides it; otherwise opens the mic for level metering and is
 *  honest that transcription needs the backend voice service. */
export async function toggleListening(force?: boolean) {
  const s = S();
  const next = force !== undefined ? force : !s.listening;
  if (!next) {
    try { recognition?.stop(); } catch { /* noop */ }
    recognition = null;
    stopMicAnalyser();
    s.set({ listening: false, aiState: s.aiState === 'listening' ? 'idle' : s.aiState });
    s.addLog('info', 'Listening stopped');
    return;
  }
  try {
    await startMicAnalyser();
  } catch (e: any) {
    s.toast('error', `Microphone unavailable: ${e?.message || e}`);
    s.set({ aiState: 'error' });
    setTimeout(() => S().set({ aiState: 'idle' }), 2600);
    return;
  }
  s.set({ listening: true, aiState: 'listening' });
  const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
  if (SR) {
    recognition = new SR();
    recognition.lang = 'en-US'; recognition.interimResults = false; recognition.continuous = false;
    recognition.onresult = (ev: any) => {
      const transcript = ev.results?.[0]?.[0]?.transcript?.trim();
      if (transcript) { toggleListening(false); sendCommand(transcript); }
    };
    recognition.onerror = (ev: any) => {
      S().addLog('warn', `Speech recognition error: ${ev.error || 'unknown'} (mic level metering still active)`);
    };
    recognition.onend = () => { if (S().listening && !recognition) return; };
    try { recognition.start(); s.addLog('info', 'Listening… speak now'); }
    catch { s.addLog('warn', 'Speech recognition could not start'); }
  } else {
    const vs = s.voiceStatus;
    s.addLog('warn', vs?.available || vs?.running
      ? 'Listening via backend voice service'
      : 'Mic open for level metering; speech recognition is not available in this runtime — backend voice service required for transcription');
    s.toast('warning', 'Mic is live, but transcription needs the backend voice service in this runtime.');
  }
}

export async function refreshWeather(q?: string) {
  try {
    const w = await api.weather(q);
    S().set({ weather: w });
    S().addLog('info', `Weather updated: ${w.location || q || 'current location'} ${w.temp_c ?? ''}°C`);
  } catch (e: any) {
    S().toast('error', `Weather failed: ${errMsg(e)}`);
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
