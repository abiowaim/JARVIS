// Backend API client. Contract: base http://127.0.0.1:<port>, header X-Jarvis-Token.
// Port/token come from Electron preload IPC; in a plain browser we fall back to
// ?port=&token= query params, then localStorage, then port 8765 (no token).
export interface BackendInfo { port: number; token: string }
declare global {
  interface Window {
    jarvisElectron?: {
      getBackendInfo: () => Promise<BackendInfo | null>;
      minimize: () => void; maximize: () => void; close: () => void;
      setAlwaysOnTop: (v: boolean) => void; setFullscreen: (v: boolean) => void;
      setAutostart: (v: boolean) => void;
      setMinimizeToTray?: (v: boolean) => void;
      setCloseToTray?: (v: boolean) => void;
      onPushToTalk: (cb: () => void) => void;
      onSystemResumed?: (cb: () => void) => void;
      onBackendRestarting?: (cb: (info: any) => void) => void;
      onBackendReady?: (cb: () => void) => void;
      onEmergencyStop?: (cb: () => void) => void;
      setMiniMode?: (v: boolean) => void;
      setMiniAutoShow?: (v: boolean) => void;
      setMiniState?: (state: string, theme: string) => void;
      onMiniMuteMic?: (cb: () => void) => void;
      onMiniModeChanged?: (cb: (on: boolean) => void) => void;
      isElectron: boolean;
    };
  }
}
let info: BackendInfo = (() => {
  const q = new URLSearchParams(location.search);
  const port = Number(q.get('port') || localStorage.getItem('jarvis-port') || 8765);
  const token = q.get('token') || localStorage.getItem('jarvis-token') || '';
  return { port: Number.isFinite(port) && port > 0 ? port : 8765, token };
})();
export const getBackendInfo = () => info;
export async function initBackendInfo(): Promise<BackendInfo> {
  try {
    const fromElectron = await window.jarvisElectron?.getBackendInfo();
    if (fromElectron?.port) info = fromElectron;
  } catch { /* browser fallback stays */ }
  return info;
}
export const baseUrl = () => `http://127.0.0.1:${info.port}`;
export const wsUrl = () => `ws://127.0.0.1:${info.port}/ws?token=${encodeURIComponent(info.token)}`;

export class ApiError extends Error {
  status: number;
  constructor(message: string, status = 0) { super(message); this.status = status; }
}

async function request<T = any>(path: string, init: RequestInit = {}, timeoutMs = 15000): Promise<T> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(baseUrl() + path, {
      ...init,
      signal: ctrl.signal,
      headers: {
        'Content-Type': 'application/json',
        ...(info.token ? { 'X-Jarvis-Token': info.token } : {}),
        ...(init.headers || {}),
      },
    });
    const text = await res.text();
    let data: any = null;
    try { data = text ? JSON.parse(text) : null; } catch { data = { raw: text }; }
    if (!res.ok) {
      const msg = data?.detail || data?.error || data?.message || `HTTP ${res.status} on ${path}`;
      throw new ApiError(typeof msg === 'string' ? msg : JSON.stringify(msg), res.status);
    }
    return data as T;
  } catch (e: any) {
    if (e instanceof ApiError) throw e;
    if (e?.name === 'AbortError') throw new ApiError(`Backend timed out on ${path} (${timeoutMs}ms)`);
    throw new ApiError(`Backend unreachable at ${baseUrl()} — ${e?.message || e}`);
  } finally { clearTimeout(timer); }
}

export const api = {
  health: () => request('/health', {}, 4000),
  telemetry: () => request('/api/telemetry', {}, 6000),
  command: (text: string, confirm = false, speakerMatched?: boolean | null) =>
    request('/api/command', { method: 'POST', body: JSON.stringify({ text, confirm, speaker_matched: speakerMatched ?? null }) }, 120000),
  securityStatus: () => request('/api/security/status'),
  setPin: (pin: string) => request('/api/security/set-pin', { method: 'POST', body: JSON.stringify({ pin }) }),
  removePin: (pin: string) => request('/api/security/remove-pin', { method: 'POST', body: JSON.stringify({ pin }) }),
  unlock: (pin: string) => request('/api/security/unlock', { method: 'POST', body: JSON.stringify({ pin }) }),
  lockJarvis: () => request('/api/security/lock', { method: 'POST', body: '{}' }),
  enrollVoice: (name: string, blob: Blob) =>
    request(`/api/security/enroll/${encodeURIComponent(name)}`, {
      method: 'POST', body: blob,
      headers: { 'Content-Type': 'application/octet-stream' } }, 60000),
  verifyVoice: (blob: Blob) =>
    request('/api/security/verify-voice', {
      method: 'POST', body: blob,
      headers: { 'Content-Type': 'application/octet-stream' } }, 60000),
  getConfig: () => request('/api/config'),
  putConfig: (cfg: any) => request('/api/config', { method: 'PUT', body: JSON.stringify(cfg) }),
  aiStatus: () => request('/api/ai/status', {}, 8000),
  weather: (q?: string) => request('/api/weather' + (q ? `?q=${encodeURIComponent(q)}` : ''), {}, 20000),
  weatherSearch: (q: string) => request(`/api/weather/search?q=${encodeURIComponent(q)}`, {}, 15000),
  memoryList: (q?: string) => request('/api/memory' + (q ? `?q=${encodeURIComponent(q)}` : '')),
  memoryAdd: (content: string, pinned = false) =>
    request('/api/memory', { method: 'POST', body: JSON.stringify({ content, pinned }) }),
  memoryUpdate: (id: string | number, patch: any) =>
    request(`/api/memory/${encodeURIComponent(String(id))}`, { method: 'PUT', body: JSON.stringify(patch) }),
  memoryDelete: (id: string | number) =>
    request(`/api/memory/${encodeURIComponent(String(id))}`, { method: 'DELETE' }),
  diagnostics: () => request('/api/diagnostics', {}, 60000),
  setupStatus: () => request('/api/setup/status', {}, 10000),
  setupComplete: (payload: any = {}) =>
    request('/api/setup/complete', { method: 'POST', body: JSON.stringify(payload) }),
  voiceStatus: () => request('/api/voice/status', {}, 8000),
  // Preload speech model; first call downloads ~140MB, hence long timeout.
  voiceWarmup: () => request('/api/voice/warmup', { method: 'POST', body: '{}' }, 600000),
  // Raw audio bytes (webm/opus) -> { success, text }. Long timeout covers
  // the first-use model download if warmup hasn't finished.
  transcribe: (blob: Blob) =>
    request('/api/voice/transcribe', {
      method: 'POST',
      body: blob,
      headers: { 'Content-Type': 'application/octet-stream' },
    }, 300000),
  visionStatus: () => request('/api/vision/status', {}, 8000),
  downloadPiper: (voice?: string) => request('/api/voice/download-piper', { method: 'POST', body: JSON.stringify({ voice: voice || null }) }, 900000),
  agentStop: () => request('/api/agent/stop', { method: 'POST', body: '{}' }, 10000),
  cloudKey: (provider: string, key: string) =>
    request('/api/ai/cloud-key', { method: 'POST', body: JSON.stringify({ provider, key }) }),
  imageStatus: () => request('/api/image/status'),
  downloadImageModel: () => request('/api/image/download-model', { method: 'POST', body: '{}' }, 1800000),
  screenWatch: (on: boolean) =>
    request('/api/screen/watch', { method: 'POST', body: JSON.stringify({ text: on ? 'on' : 'off' }) }, 10000),
  lectureGenerate: (topic: string) =>
    request('/api/lecture/generate', { method: 'POST', body: JSON.stringify({ text: topic }) }, 300000),
  lectureSave: (lecture: any) =>
    request('/api/lecture/save', { method: 'POST', body: JSON.stringify({ lecture }) }, 30000),
  speakWav: async (text: string): Promise<Blob | null> => {
    try {
      const res = await fetch(baseUrl() + '/api/voice/speak', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json',
                   ...(info.token ? { 'X-Jarvis-Token': info.token } : {}) },
        body: JSON.stringify({ text }),
      });
      if (!res.ok) return null;
      return await res.blob();
    } catch { return null; }
  },
  // Explicit user click = consent for the model download.
  downloadModel: (model?: string) =>
    request('/api/ai/pull', { method: 'POST', body: JSON.stringify({ model, consent: true }) }, 30000),
  // Explicit user click = consent to download + launch the official installer.
  installOllama: () =>
    request('/api/ai/install-ollama', { method: 'POST', body: JSON.stringify({ consent: true }) }, 30000),
  getAccounts: () => request('/api/accounts'),
  putAccounts: (payload: any) =>
    request('/api/accounts', { method: 'PUT', body: JSON.stringify(payload) }),
  visionStart: () => request('/api/vision/start', { method: 'POST', body: '{}' }, 20000),
  visionStop: () => request('/api/vision/stop', { method: 'POST', body: '{}' }, 10000),
};

/** Stream POST /api/ai/chat (SSE). 8s without a first token -> onStatus
 *  ("Still thinking, Sir…"); 60s hard timeout with a helpful message. */
export async function streamChat(
  message: string,
  onToken: (t: string) => void,
  onStatus?: (s: string) => void,
  onTiming?: (t: any) => void,
): Promise<string> {
  const ctrl = new AbortController();
  let firstToken = false;
  const slowTimer = setTimeout(() => {
    if (!firstToken) onStatus?.('Still thinking, Sir…');
  }, 8000);
  const hardTimer = setTimeout(() => ctrl.abort(), 60000);
  try {
    const res = await fetch(baseUrl() + '/api/ai/chat', {
      method: 'POST',
      signal: ctrl.signal,
      headers: { 'Content-Type': 'application/json', ...(info.token ? { 'X-Jarvis-Token': info.token } : {}) },
      body: JSON.stringify({ message }),
    });
    if (!res.ok || !res.body) throw new ApiError(`AI chat failed: HTTP ${res.status}`, res.status);
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buf = ''; let full = '';
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split('\n'); buf = lines.pop() || '';
      for (const line of lines) {
        const str = line.trim();
        if (!str.startsWith('data:')) continue;
        const payload = str.slice(5).trim();
        if (!payload || payload === '[DONE]') continue;
        try {
          const obj = JSON.parse(payload);
          if (obj.type === 'timing') { onTiming?.(obj); continue; }
          const tok = obj.token ?? obj.text ?? obj.content ?? '';
          if (tok) { firstToken = true; full += tok; onToken(tok); }
          if (obj.type === 'error' || obj.error) throw new ApiError(String(obj.detail || obj.error));
        } catch (e) { if (e instanceof ApiError) throw e; /* ignore keep-alive lines */ }
      }
    }
    return full;
  } catch (e: any) {
    if (e?.name === 'AbortError') {
      throw new ApiError(
        "That took too long, Sir — the current AI model is slow on this machine. " +
        'Switch to the fast model in Settings, AI ("Switch to fast model").');
    }
    throw e;
  } finally {
    clearTimeout(slowTimer);
    clearTimeout(hardTimer);
  }
}
export const errMsg = (e: any) => (e instanceof Error ? e.message : String(e));
