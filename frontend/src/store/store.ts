import { create } from 'zustand';

export type AiState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'task' | 'error';
export type ThemeMode = 'jarvis' | 'crimson';
export interface Telemetry {
  cpu_percent: number | null; ram_percent: number | null;
  ram_used_gb: number | null; ram_total_gb: number | null;
  battery_percent: number | null; battery_charging: boolean | null;
  disk_percent: number | null; uptime_seconds: number | null;
}
const num = (v: any): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
/** Backend telemetry is nested ({memory:{...}, disk:{...}, battery:{...}|null});
 *  the UI wants flat fields. Normalise defensively — a shape mismatch here
 *  previously crashed the whole renderer (blank window) once backend came online. */
export function normalizeTelemetry(raw: any): Telemetry | null {
  if (!raw || typeof raw !== 'object') return null;
  const mem = raw.memory || {}; const disk = raw.disk || {}; const bat = raw.battery || null;
  const GB = 1024 ** 3;
  return {
    cpu_percent: num(raw.cpu_percent),
    ram_percent: num(raw.ram_percent ?? mem.percent),
    ram_used_gb: num(raw.ram_used_gb ?? (mem.used != null ? mem.used / GB : null)),
    ram_total_gb: num(raw.ram_total_gb ?? (mem.total != null ? mem.total / GB : null)),
    battery_percent: num(raw.battery_percent ?? bat?.percent),
    battery_charging: raw.battery_charging ?? bat?.plugged ?? null,
    disk_percent: num(raw.disk_percent ?? disk.percent),
    uptime_seconds: num(raw.uptime_seconds),
  };
}
export interface LogEntry { id: number; ts: string; level: string; message: string }
export interface ChatMsg { id: number; role: 'user' | 'jarvis' | 'system'; text: string; ts: string }
export interface Toast { id: number; kind: 'info' | 'success' | 'error' | 'warning'; text: string }

let seq = 1;
const now = () => new Date().toISOString();

interface State {
  connected: boolean; wsConnected: boolean; backendPort: number;
  aiState: AiState; telemetry: Telemetry | null;
  logs: LogEntry[]; messages: ChatMsg[]; toasts: Toast[];
  gesture: { gesture: string; confidence: number } | null;
  downloads: Record<string, any>;
  aiStatus: any; weather: any; config: any; voiceStatus: any; visionStatus: any;
  tab: 'overview' | 'memory' | 'activity';
  settingsOpen: boolean; drawerOpen: boolean; wizardOpen: boolean;
  pendingConfirm: { text: string; prompt: string } | null;
  listening: boolean;
  theme: ThemeMode; showEarth: boolean;
  lecture: any | null; lectureIndex: number; lecturePlaying: boolean; agentTask: string | null;
  set: (p: Partial<State>) => void;
  addLog: (level: string, message: string, ts?: string) => void;
  addMessage: (role: ChatMsg['role'], text: string) => number;
  updateMessage: (id: number, text: string) => void;
  toast: (kind: Toast['kind'], text: string) => void;
}
export const useStore = create<State>((set, get) => ({
  connected: false, wsConnected: false, backendPort: 8765,
  aiState: 'idle', telemetry: null, logs: [], messages: [], toasts: [],
  gesture: null, downloads: {}, aiStatus: null, weather: null, config: null,
  voiceStatus: null, visionStatus: null,
  tab: 'overview', settingsOpen: false, drawerOpen: false, wizardOpen: false,
  pendingConfirm: null, listening: false,
  theme: 'jarvis', showEarth: false,
  lecture: null, lectureIndex: 0, lecturePlaying: false, agentTask: null,
  set: (p) => set(p),
  addLog: (level, message, ts) =>
    set((s) => ({ logs: [...s.logs.slice(-299), { id: seq++, ts: ts || now(), level, message }] })),
  addMessage: (role, text) => {
    const id = seq++;
    set((s) => ({ messages: [...s.messages.slice(-199), { id, role, text, ts: now() }] }));
    return id;
  },
  updateMessage: (id, text) =>
    set((s) => ({ messages: s.messages.map((m) => (m.id === id ? { ...m, text } : m)) })),
  toast: (kind, text) => {
    const id = seq++;
    set((s) => ({ toasts: [...s.toasts.slice(-4), { id, kind, text }] }));
    setTimeout(() => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), 5200);
    get().addLog(kind === 'error' ? 'error' : kind === 'warning' ? 'warn' : 'info', text);
  },
}));
