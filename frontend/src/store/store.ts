import { create } from 'zustand';

export type AiState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'error';
export interface Telemetry {
  cpu_percent: number; ram_percent: number; ram_used_gb: number; ram_total_gb: number;
  battery_percent: number | null; battery_charging: boolean | null;
  disk_percent: number; uptime_seconds: number;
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
