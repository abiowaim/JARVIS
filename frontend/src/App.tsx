import { Component, Suspense, lazy, useEffect, useRef, useState } from 'react';
import {
  Settings, Minus, Square, X, Send, Mic, MicOff, Square as StopIcon, LayoutGrid,
  SkipBack, SkipForward, Play, Pause, Volume2, Volume1, VolumeX, WifiOff,
} from 'lucide-react';
const Earth = lazy(() => import('./components/Earth')); // three.js in its own chunk
import { VitalsPanel, HandPanel, ClockPanel, WeatherPanel, LogPanel, MemoryPanel, ActivityPanel, Panel } from './components/Panels';
import { SettingsModal, CommandDrawer, ConfirmDialog, SetupWizard } from './components/Modals';
import { useStore, normalizeTelemetry } from './store/store';
import { api, initBackendInfo, wsUrl, errMsg } from './lib/api';
import { sendCommand, toggleListening, stopSpeaking, refreshWeather, refreshStatuses, preloadVoices, speak, lectureControl } from './lib/actions';

function Logo() {
  return (
    <svg className="logo" viewBox="0 0 48 48" aria-label="JARVIS logo">
      <circle cx="24" cy="24" r="21" className="logo-ring outer" />
      <circle cx="24" cy="24" r="15.5" className="logo-ring mid" />
      <circle cx="24" cy="24" r="8" className="logo-ring inner" />
      <circle cx="24" cy="24" r="3.4" className="logo-core" />
      {[0, 60, 120, 180, 240, 300].map((a) => (
        <line key={a} x1="24" y1="1.5" x2="24" y2="6" className="logo-tick" transform={`rotate(${a} 24 24)`} />
      ))}
    </svg>
  );
}

function Conversation() {
  const messages = useStore((s) => s.messages);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { ref.current?.scrollTo({ top: ref.current.scrollHeight, behavior: 'smooth' }); }, [messages]);
  return (
    <Panel title="Conversation" icon={null} className="conversation">
      <div className="chat-box" ref={ref}>
        {messages.length === 0 && (
          <div className="chat-empty">Good day. Ask me anything, or try “open Chrome”, “what's the weather”, “/help”.</div>
        )}
        {messages.map((m) => (
          <div key={m.id} className={`chat-msg ${m.role}`}>
            <span className="chat-who">{m.role === 'user' ? 'YOU' : 'J.A.R.V.I.S.'}</span>
            <p>{m.text}</p>
          </div>
        ))}
      </div>
    </Panel>
  );
}

function CommandInput({ compact = false }: { compact?: boolean }) {
  const [text, setText] = useState('');
  const listening = useStore((s) => s.listening);
  const aiState = useStore((s) => s.aiState);
  const submit = (e: any) => { e.preventDefault(); if (text.trim()) { sendCommand(text); setText(''); } };
  return (
    <form className={`command-input ${compact ? 'compact' : ''}`} onSubmit={submit}>
      <input value={text} onChange={(e) => setText(e.target.value)}
        placeholder="Ask JARVIS…  ( /help for commands )" aria-label="Command input" />
      <button type="button" className={`icon-btn big ${listening ? 'active-mic' : ''}`}
        title={listening ? 'Stop listening' : 'Voice input (Ctrl+Shift+J)'} onClick={() => toggleListening()}>
        {listening ? <MicOff size={17} /> : <Mic size={17} />}
      </button>
      {(aiState === 'speaking' || aiState === 'thinking') && (
        <button type="button" className="icon-btn big" title="Stop" onClick={stopSpeaking}><StopIcon size={15} /></button>
      )}
      <button type="submit" className="btn primary send-btn" title="Send"><Send size={15} />{!compact && ' Send'}</button>
    </form>
  );
}

export class ErrorBoundary extends Component<{ children: any }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  componentDidCatch(error: Error) { console.error('[jarvis] UI crash:', error); }
  render() {
    if (this.state.error) {
      return (
        <div className="app" style={{ padding: 32, color: '#E4F7FF', fontFamily: 'monospace' }}>
          <h2 style={{ color: '#00F0FF' }}>J.A.R.V.I.S. interface error</h2>
          <p>The interface hit an error instead of going blank. Details:</p>
          <pre style={{ whiteSpace: 'pre-wrap', color: '#FFB547' }}>{String(this.state.error?.stack || this.state.error)}</pre>
          <button className="btn primary" onClick={() => location.reload()}>Reload interface</button>
        </div>
      );
    }
    return this.props.children;
  }
}


function LectureBoard() {
  const lecture = useStore((s) => s.lecture);
  const index = useStore((s) => s.lectureIndex);
  if (!lecture) return null;
  const sections = lecture.sections || [];
  const section = sections[index];
  return (
    <div className="lecture-board">
      <div className="lecture-head">
        <span>🎓 LECTURE · {lecture.topic}</span>
        <span>{Math.min(index + 1, sections.length)} / {sections.length}</span>
      </div>
      {index === 0 && (lecture.objectives || []).length > 0 && (
        <div className="lecture-objectives">
          <h3>Learning objectives</h3>
          <ul>{lecture.objectives.map((o: string, i: number) => <li key={i}>{o}</li>)}</ul>
        </div>
      )}
      {section ? (
        <>
          <h1>{section.heading}</h1>
          <ul className="lecture-points">
            {(section.points || []).map((pt: string, i: number) => <li key={i}>{pt}</li>)}
          </ul>
          <svg className="lecture-flow" viewBox="0 0 600 60" aria-hidden="true">
            {(section.points || []).slice(0, 4).map((_: string, i: number, arr: string[]) => (
              <g key={i}>
                <rect x={10 + i * 150} y={10} width={120} height={40} rx={8} />
                {i < arr.length - 1 && <line x1={130 + i * 150} y1={30} x2={160 + i * 150} y2={30} />}
              </g>
            ))}
          </svg>
        </>
      ) : (
        <>
          <h1>Summary &amp; Quiz</h1>
          <p className="lecture-summary">{lecture.summary}</p>
          <ol className="lecture-points">
            {(lecture.quiz || []).map((q: string, i: number) => <li key={i}>{q}</li>)}
          </ol>
        </>
      )}
      <div className="lecture-controls">
        <button className="btn" onClick={() => lectureControl('pause')}>⏸ Pause</button>
        <button className="btn" onClick={() => lectureControl('resume')}>▶ Resume</button>
        <button className="btn primary" onClick={() => lectureControl('next')}>Next point →</button>
        <button className="btn" onClick={() => lectureControl('end')}>End lecture &amp; save notes</button>
      </div>
      <p className="hint">Voice: "next point" · "pause lecture" · "resume lecture" · "end lecture". Students can ask questions in the conversation window.</p>
    </div>
  );
}

export default function App() {
  const s = useStore();
  const [setupStatus, setSetupStatus] = useState<any>(null);
  const [muted, setMuted] = useState(false);
  const electron = typeof window !== 'undefined' ? window.jarvisElectron : undefined;
  const bootedRef = useRef(false);

  useEffect(() => {
    let alive = true;
    let ws: WebSocket | null = null;
    let wsTimer: any = null;
    const st = useStore.getState();
    st.addLog('info', 'J.A.R.V.I.S. interface initialised');
    preloadVoices(); // so first spoken reply isn't delayed by voice loading

    const connectWs = () => {
      if (!alive) return;
      try { ws = new WebSocket(wsUrl()); } catch { wsTimer = setTimeout(connectWs, 3000); return; }
      ws.onopen = () => { useStore.getState().set({ wsConnected: true }); useStore.getState().addLog('info', 'Live event stream connected'); };
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          const store = useStore.getState();
          if (msg.type === 'telemetry') store.set({ telemetry: normalizeTelemetry(msg.data), connected: true });
          else if (msg.type === 'log') store.addLog(msg.data?.level || 'info', msg.data?.message || '', msg.data?.ts);
          else if (msg.type === 'gesture') {
            store.set({ gesture: msg.data });
            store.addLog('info', `Gesture: ${msg.data?.gesture} (${Math.round((msg.data?.confidence || 0) * 100)}%)`);
          } else if (msg.type === 'download' || msg.type === 'download_progress') {
            const name = msg.data?.name || msg.data?.model || 'model';
            store.set({ downloads: { ...store.downloads, [name]: { ...msg.data, name } } });
            if ((msg.data?.percent ?? 0) >= 100) store.toast('success', `Download complete: ${name}`);
          } else if (msg.type === 'agent_progress') {
            store.set({ agentTask: msg.data?.task || null });
            store.addLog('info', `🤖 ${msg.data?.message || ''}`);
            if (msg.data?.speak && msg.data?.message) speak(msg.data.message, true);
          } else if (msg.type === 'connected') {
            store.addLog('info', `Backend event stream ready (v${msg.data?.version || '?'})`);
          } else if (msg.type === 'event' || msg.type === 'reminder' || msg.type === 'timer' || msg.type === 'todo') {
            store.addLog('info', msg.data?.message || `Event: ${msg.data?.name || JSON.stringify(msg.data).slice(0, 120)}`);
            if (msg.data?.weather) store.set({ weather: msg.data.weather });
          }
        } catch { /* ignore malformed frames */ }
      };
      ws.onclose = () => {
        useStore.getState().set({ wsConnected: false });
        if (alive) wsTimer = setTimeout(connectWs, 3000);
      };
      ws.onerror = () => { try { ws?.close(); } catch { /* noop */ } };
    };

    const boot = async () => {
      const info = await initBackendInfo();
      if (!alive) return;
      useStore.getState().set({ backendPort: info.port });
      connectWs();
      // Health + telemetry polling (also the graceful-degradation retry loop)
      let wasConnected = false;
      const poll = async () => {
        if (!alive) return;
        try {
          await api.health();
          if (!wasConnected) {
            wasConnected = true;
            useStore.getState().set({ connected: true });
            useStore.getState().addLog('info', `Backend connected on 127.0.0.1:${info.port}`);
            refreshStatuses();
            refreshWeather();
            if (!bootedRef.current) {
              bootedRef.current = true;
              try {
                const setup: any = await api.setupStatus();
                const done = setup?.complete ?? setup?.completed ?? setup?.setup_complete ?? setup?.is_complete;
                if (done === false) { setSetupStatus(setup); useStore.getState().set({ wizardOpen: true }); }
              } catch (e: any) { useStore.getState().addLog('warn', `Setup status unavailable: ${errMsg(e)}`); }
            }
          }
          if (!useStore.getState().wsConnected) {
            try { useStore.getState().set({ telemetry: normalizeTelemetry(await api.telemetry()) }); } catch { /* next poll */ }
          }
        } catch {
          if (wasConnected) useStore.getState().addLog('warn', 'Backend connection lost — retrying…');
          wasConnected = false;
          useStore.getState().set({ connected: false });
        }
      };
      poll();
      const id = setInterval(poll, 3000);
      (boot as any).cleanup = () => clearInterval(id);
    };
    boot();
    window.jarvisElectron?.onPushToTalk(() => toggleListening());
    return () => { alive = false; clearTimeout(wsTimer); try { ws?.close(); } catch { /* noop */ } (boot as any).cleanup?.(); };
  }, []);

  const aiOnline = s.aiStatus?.ollama_running ?? s.aiStatus?.available;
  const aiDot = !s.connected ? 'off' : aiOnline ? 'on' : 'warn';
  const aiLabel = !s.connected ? 'Backend offline'
    : s.aiStatus ? (aiOnline ? `AI online · ${s.aiStatus.current_model || s.aiStatus.default_model || 'model ready'}` : 'Ollama not running')
    : 'Backend online';

  return (
    <div className="app">
      <div className="bg-grid" /><div className="bg-scan" /><LectureBoard />
      <header className="topbar">
        <div className="brand"><Logo />
          <div><div className="brand-name">J.A.R.V.I.S.</div>
            <div className="brand-sub">AI DESKTOP ASSISTANT · v2.0.6 · ClickLytics</div></div>
        </div>
        <nav className="tabs">
          {(['overview', 'memory', 'activity'] as const).map((t) => (
            <button key={t} className={s.tab === t ? 'active' : ''} onClick={() => s.set({ tab: t })}>
              {t[0].toUpperCase() + t.slice(1)}
            </button>
          ))}
        </nav>
        <div className="topbar-right">
          {s.config?.screen?.watch_enabled && <span className="ai-status warn" title="Screen Watch is ON (local-only)"><span className="dot" />👁 Screen Watch</span>}
          {s.agentTask && <span className="ai-status warn"><span className="dot" />🤖 {s.agentTask}</span>}
          <span className={`ai-status ${aiDot}`} title={aiLabel}><span className="dot" />{aiLabel}</span>
          <button className="icon-btn" title="Settings" onClick={() => s.set({ settingsOpen: true })}><Settings size={17} /></button>
          {electron?.isElectron && (
            <span className="window-controls">
              <button className="icon-btn" title="Minimize" onClick={() => electron.minimize()}><Minus size={15} /></button>
              <button className="icon-btn" title="Maximize" onClick={() => electron.maximize()}><Square size={13} /></button>
              <button className="icon-btn danger" title="Close" onClick={() => electron.close()}><X size={15} /></button>
            </span>
          )}
        </div>
      </header>

      {!s.connected && (
        <div className="offline-banner"><WifiOff size={14} />
          Backend not reachable at 127.0.0.1:{s.backendPort} — interface is live, retrying every 3s. Start the JARVIS backend (or relaunch the app) to enable commands, telemetry and AI.
        </div>
      )}

      <main className="layout">
        {s.tab === 'overview' && (
          <>
            <aside className="col left"><VitalsPanel /><HandPanel /></aside>
            <section className="col center">
              <Suspense fallback={<div className="earth-wrap"><div className="earth-state">INITIALISING HOLOGRAM…</div></div>}><Earth /></Suspense>
              <Conversation />
              <CommandInput />
            </section>
            <aside className="col right"><ClockPanel /><WeatherPanel /><LogPanel /></aside>
          </>
        )}
        {s.tab === 'memory' && <MemoryPanel />}
        {s.tab === 'activity' && <ActivityPanel />}
      </main>

      <footer className="bottombar">
        <button className="btn primary" onClick={() => s.set({ drawerOpen: !s.drawerOpen })}>
          <LayoutGrid size={15} /> Command Center
        </button>
        <CommandInput compact />
        <div className="media-controls">
          <button className="icon-btn" title="Previous track" onClick={() => sendCommand('previous track')}><SkipBack size={16} /></button>
          <button className="icon-btn" title="Play / pause" onClick={() => sendCommand('play pause')}><Play size={16} /><Pause size={16} className="overlap" /></button>
          <button className="icon-btn" title="Next track" onClick={() => sendCommand('next track')}><SkipForward size={16} /></button>
          <button className="icon-btn" title="Volume down" onClick={() => sendCommand('volume down')}><Volume1 size={16} /></button>
          <button className="icon-btn" title="Volume up" onClick={() => sendCommand('volume up')}><Volume2 size={16} /></button>
          <button className="icon-btn" title={muted ? 'Unmute' : 'Mute'}
            onClick={() => { setMuted(!muted); sendCommand(muted ? 'unmute' : 'mute'); }}>
            {muted ? <VolumeX size={16} /> : <Volume2 size={16} />}
          </button>
        </div>
      </footer>

      <CommandDrawer />
      <SettingsModal />
      <ConfirmDialog />
      {s.wizardOpen && <SetupWizard status={setupStatus} onDone={() => s.set({ wizardOpen: false })} />}
      <div className="toasts">
        {s.toasts.map((t) => <div key={t.id} className={`toast ${t.kind}`}>{t.text}</div>)}
      </div>
    </div>
  );
}
