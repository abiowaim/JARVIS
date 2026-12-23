import { Component, Suspense, lazy, useEffect, useRef, useState } from 'react';
import {
  Settings, Minus, Square, X, Send, Mic, MicOff, Square as StopIcon, LayoutGrid,
  SkipBack, SkipForward, Play, Pause, Volume2, Volume1, VolumeX, WifiOff,
  GraduationCap, Crown, Mail, MessageCircle, SearchCheck, Monitor, CalendarClock, Globe2,
} from 'lucide-react';
const Earth = lazy(() => import('./components/Earth')); // three.js in its own chunk
import { VitalsPanel, ClockPanel, WeatherPanel, LogPanel, MemoryPanel, ActivityPanel } from './components/Panels';
import { SettingsModal, CommandDrawer, ConfirmDialog, SetupWizard } from './components/Modals';
import { useStore, normalizeTelemetry } from './store/store';
import { api, initBackendInfo, wsUrl, errMsg } from './lib/api';
import { sendCommand, toggleListening, stopSpeaking, refreshWeather, refreshStatuses, preloadVoices, speak, lectureControl, setThemeMode, shouldAutoListen, maybeReadyGreeting } from './lib/actions';
import Core from './components/Core';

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
    <section className="conversation glass" aria-label="Conversation">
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
    </section>
  );
}

const QUICK_ACTIONS: Array<{ label: string; icon: any; command?: string; fill?: string }> = [
  { label: 'Lecture', icon: GraduationCap, fill: 'explain digital marketing to my students' },
  { label: 'Chess', icon: Crown, command: 'play chess against a bot level 3' },
  { label: 'Email', icon: Mail, command: 'read my emails' },
  { label: 'WhatsApp', icon: MessageCircle, command: 'read my WhatsApp' },
  { label: 'SEO Audit', icon: SearchCheck, fill: 'SEO audit hajverycollege.com' },
  { label: 'Screen', icon: Monitor, command: "what's on my screen" },
  { label: 'Meeting', icon: CalendarClock, fill: 'setup meeting with Ahmed tomorrow at 5pm about admissions' },
  { label: 'Gmail', icon: Mail, command: 'go to gmail by cursor' },
  { label: 'Image', icon: Monitor, fill: 'tasveer banao ek khoobsurat pahar aur jheel' },
];
const URDU_LABELS: Record<string, string> = {
  Lecture: 'Lecture parhao', Chess: 'Chess khelo', Email: 'Email parho',
  WhatsApp: 'WhatsApp parho', 'SEO Audit': 'SEO check', Screen: 'Screen dekho',
  Meeting: 'Meeting lagao', Gmail: 'Gmail kholo', Image: 'Tasveer banao',
};
function QuickChips() {
  const lang = useStore((s) => s.config?.general?.language || 'mix');
  const urdu = lang === 'ur' || lang === 'mix';
  return (
    <div className="quick-chips" aria-label="Quick actions">
      {QUICK_ACTIONS.map(({ label, icon: Icon, command, fill }) => (
        <button key={label} className="quick-chip" title={fill || command}
          onClick={() => {
            if (command) sendCommand(command);
            else if (fill) window.dispatchEvent(new CustomEvent('jarvis-fill-input', { detail: fill }));
          }}>
          <Icon size={14} /> {urdu ? (URDU_LABELS[label] || label) : label}
        </button>
      ))}
    </div>
  );
}

function CommandInput({ compact = false }: { compact?: boolean }) {
  const [text, setText] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const onFill = (e: any) => { setText(String(e.detail || '')); inputRef.current?.focus(); };
    window.addEventListener('jarvis-fill-input', onFill);
    return () => window.removeEventListener('jarvis-fill-input', onFill);
  }, []);
  const listening = useStore((s) => s.listening);
  const aiState = useStore((s) => s.aiState);
  const submit = (e: any) => { e.preventDefault(); if (text.trim()) { sendCommand(text); setText(''); } };
  return (
    <form className={`command-input pill ${compact ? 'compact' : ''}`} onSubmit={submit}>
      <input ref={inputRef} value={text} onChange={(e) => setText(e.target.value)}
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
  const courseCfg = useStore((s) => s.config?.lecture?.course);
  const [showAnswers, setShowAnswers] = useState(false);

  // Answers start hidden on every slide / new lecture.
  useEffect(() => { setShowAnswers(false); }, [lecture, index]);

  // Presenter keyboard: →/PageDown next, ←/PageUp previous, Esc end.
  useEffect(() => {
    if (!lecture) return;
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      const typing = !!t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA'
        || t.tagName === 'SELECT' || t.isContentEditable);
      if (e.key === 'Escape') { e.preventDefault(); lectureControl('end'); }
      else if (typing) return;
      else if (e.key === 'ArrowRight' || e.key === 'PageDown') { e.preventDefault(); lectureControl('next'); }
      else if (e.key === 'ArrowLeft' || e.key === 'PageUp') { e.preventDefault(); lectureControl('prev'); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [lecture]);

  if (!lecture) return null;

  const sections: any[] = Array.isArray(lecture.sections) ? lecture.sections : [];
  // Slides: 0 = title, 1..N = sections, N+1 = summary, N+2 = quiz & homework.
  const totalSlides = sections.length + 3;
  const slide = Math.min(Math.max(index, 0), totalSlides - 1);
  const isTitle = slide === 0;
  const isSummary = slide === sections.length + 1;
  const isQuiz = slide === sections.length + 2;
  const section = !isTitle && !isSummary && !isQuiz ? sections[slide - 1] : null;
  const course = lecture.course || courseCfg || '';
  const objectives: string[] = lecture.objectives || [];
  const prerequisites: string[] = lecture.prerequisites || [];
  const quiz = (lecture.quiz || []).map((item: any) => (typeof item === 'string'
    ? { q: item, a: '' }
    : { q: String(item?.q || item?.question || ''), a: String(item?.a || item?.answer || '') }));
  const hasAnswers = quiz.some((item: any) => item.a);
  const flow: string[] = section && Array.isArray(section.flow) ? section.flow.filter(Boolean) : [];
  const position = section ? `Section ${slide} / ${sections.length}`
    : isTitle ? 'Introduction' : isSummary ? 'Summary' : 'Quiz & homework';
  const progress = Math.round(((slide + 1) / totalSlides) * 100);
  const sideBoxes = section && (section.example || section.mistake || section.check);

  return (
    <div className="lecture-board">
      <header className="lecture-topbar">
        <div className="lecture-course">🎓 {course || 'Lecture'}</div>
        <div className="lecture-topic">{lecture.topic}</div>
        <div className="lecture-position">
          <span>{position}</span>
          <small>Slide {slide + 1} of {totalSlides}</small>
        </div>
      </header>
      <div className="lecture-progress" role="progressbar" aria-valuemin={0} aria-valuemax={100}
        aria-valuenow={progress} aria-label="Lecture progress">
        <div style={{ width: `${progress}%` }} />
      </div>

      <div className="lecture-slide" key={slide}>
        {isTitle && (
          <>
            <div className="lecture-kicker">{course ? `${course} · ` : ''}Today's lecture</div>
            <h1 className="lecture-title">{lecture.topic}</h1>
            {lecture.hook && <p className="lecture-hook">{lecture.hook}</p>}
            <div className="lecture-meta">
              {lecture.level && <span className="lecture-chip">Level: {lecture.level}</span>}
              <span className="lecture-chip">{sections.length} sections</span>
              {lecture.ai_generated === true && (
                <span className="lecture-chip">AI-generated{lecture.model_used ? ` · ${lecture.model_used}` : ''}</span>
              )}
              {lecture.ai_generated === false && <span className="lecture-chip warn">Built-in template</span>}
            </div>
            {lecture.note && <div className="lecture-note">⚠️ {lecture.note}</div>}
            <div className={`lecture-cards ${prerequisites.length ? '' : 'single'}`}>
              {objectives.length > 0 && (
                <div className="lecture-card">
                  <div className="lecture-box-label">🎯 By the end, you will be able to</div>
                  <ul className="lecture-objectives">
                    {objectives.map((o, i) => <li key={i}>{o}</li>)}
                  </ul>
                </div>
              )}
              {prerequisites.length > 0 && (
                <div className="lecture-card">
                  <div className="lecture-box-label">🧭 Before we begin</div>
                  <ul className="lecture-prereqs">
                    {prerequisites.map((p, i) => <li key={i}>{p}</li>)}
                  </ul>
                </div>
              )}
            </div>
          </>
        )}

        {section && (
          <>
            <div className="lecture-kicker">Section {slide} of {sections.length}</div>
            <h1 className="lecture-heading">{section.heading}</h1>
            {section.definition && (
              <div className="lecture-definition">
                <div className="lecture-box-label">Definition</div>
                <p>{section.definition}</p>
              </div>
            )}
            <div className={`lecture-section-grid ${sideBoxes ? '' : 'single'}`}>
              <ol className="lecture-points">
                {(section.points || []).map((pt: string, i: number) => <li key={i}>{pt}</li>)}
              </ol>
              {sideBoxes && (
                <div className="lecture-side">
                  {section.example && (
                    <div className="lecture-box example">
                      <div className="lecture-box-label">💡 Example</div>
                      <p>{section.example}</p>
                    </div>
                  )}
                  {section.mistake && (
                    <div className="lecture-box mistake">
                      <div className="lecture-box-label">⚠️ Common mistake</div>
                      <p>{section.mistake}</p>
                    </div>
                  )}
                  {section.check && (
                    <div className="lecture-box check">
                      <div className="lecture-box-label">✋ Check understanding</div>
                      <p>{section.check}</p>
                    </div>
                  )}
                </div>
              )}
            </div>
            {flow.length > 0 && (
              <div className="lecture-flow-wrap">
                <div className="lecture-box-label">🔀 Process flow</div>
                <div className="lecture-flow">
                  {flow.map((step, i) => (
                    <span className="lecture-flow-step" key={i}>
                      <span className="lecture-flow-box">{step}</span>
                      {i < flow.length - 1 && <span className="lecture-flow-arrow" aria-hidden="true">→</span>}
                    </span>
                  ))}
                </div>
              </div>
            )}
            {section.code && (
              <div className="lecture-code-wrap">
                <div className="lecture-box-label">&lt;/&gt; Code</div>
                <pre className="lecture-code"><code>{section.code}</code></pre>
              </div>
            )}
          </>
        )}

        {isSummary && (
          <>
            <div className="lecture-kicker">Wrapping up</div>
            <h1 className="lecture-heading">Summary</h1>
            {lecture.summary && <p className="lecture-summary">{lecture.summary}</p>}
            {sections.length > 0 && (
              <div className="lecture-card">
                <div className="lecture-box-label">📌 What we covered</div>
                <ol className="lecture-recap">
                  {sections.map((sec, i) => <li key={i}>{sec.heading}</li>)}
                </ol>
              </div>
            )}
          </>
        )}

        {isQuiz && (
          <>
            <div className="lecture-kicker">Final check</div>
            <h1 className="lecture-heading">📝 Quiz</h1>
            <ol className="lecture-quiz">
              {quiz.map((item: any, i: number) => (
                <li key={i}>
                  <p className="lecture-quiz-q"><span>{i + 1}.</span> {item.q}</p>
                  {showAnswers && item.a && (
                    <p className="lecture-answer"><b>Answer:</b> {item.a}</p>
                  )}
                </li>
              ))}
            </ol>
            {hasAnswers && (
              <div>
                <button className="btn" onClick={() => setShowAnswers(!showAnswers)}>
                  {showAnswers ? '🙈 Hide answers' : '👁 Show answers'}
                </button>
              </div>
            )}
            {lecture.homework && (
              <div className="lecture-box homework">
                <div className="lecture-box-label">📚 Homework</div>
                <p>{lecture.homework}</p>
              </div>
            )}
          </>
        )}
      </div>

      <div className="lecture-controls">
        <button className="btn" disabled={isTitle} onClick={() => lectureControl('prev')}>← Previous</button>
        <button className="btn" onClick={() => lectureControl('pause')}>⏸ Pause</button>
        <button className="btn" onClick={() => lectureControl('resume')}>▶ Resume</button>
        <button className="btn primary" disabled={isQuiz} onClick={() => lectureControl('next')}>Next point →</button>
        <button className="btn" onClick={() => lectureControl('end')}>End lecture &amp; save notes</button>
      </div>
      <p className="hint lecture-hint">
        Keyboard: ← previous · → next · Esc end lecture. Voice: "next point" · "previous point" ·
        "pause lecture" · "resume lecture" · "end lecture".
      </p>
    </div>
  );
}

export default function App() {
  const s = useStore();
  const [setupStatus, setSetupStatus] = useState<any>(null);
  const [muted, setMuted] = useState(false);
  const [locked, setLocked] = useState(false);
  const [pin, setPin] = useState('');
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
            store.set({ agentTask: msg.data?.task || null,
              aiState: msg.data?.task ? 'task' : (store.aiState === 'task' ? 'idle' : store.aiState) });
            store.addLog('info', `🤖 ${msg.data?.message || ''}`);
            if (msg.data?.speak && msg.data?.message) speak(msg.data.message, true);
          } else if (msg.type === 'connected') {
            store.addLog('info', `Backend event stream ready (v${msg.data?.version || '?'})`);
          } else if (msg.type === 'reminder' || msg.type === 'timer' || msg.type === 'alarm') {
            // Time-sensitive: announce aloud (interrupting), toast and log —
            // a silent log line is a missed reminder.
            const label = String(msg.data?.text || msg.data?.message || msg.data?.label
              || msg.data?.item?.text || msg.data?.item?.label || '').trim();
            if (msg.type === 'reminder') {
              const text = label || 'your reminder';
              store.addLog('info', `🔔 Reminder announced: ${text}`);
              store.toast('warning', `⏰ Reminder: ${text}`);
              speak(`Sir, reminder: ${text}`);
            } else if (msg.type === 'timer') {
              const named = label && label.toLowerCase() !== 'timer';
              store.addLog('info', `⏲ Timer finished${named ? `: ${label}` : ''}`);
              store.toast('warning', `⏲ Timer finished${named ? `: ${label}` : ''}`);
              speak(named ? `Sir, your timer is complete: ${label}.` : 'Sir, your timer is complete.');
            } else {
              const text = label || 'alarm';
              store.addLog('info', `⏰ Alarm announced: ${text}`);
              store.toast('warning', `⏰ Alarm: ${text}`);
              speak(`Sir, alarm: ${text}`);
            }
          } else if (msg.type === 'event' || msg.type === 'todo') {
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
            refreshStatuses().then(() => {
              // Always-available: resume wake-word listening on launch /
              // backend recovery, and optional spoken ready greeting.
              const cfg = useStore.getState().config;
              if (shouldAutoListen(cfg) && !useStore.getState().listening) {
                useStore.getState().addLog('info', 'Auto-listen: resuming wake-word listening');
                toggleListening(true);
              }
              maybeReadyGreeting(cfg);
            });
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
    api.securityStatus().then((r: any) => setLocked(!!r?.locked)).catch(() => {});
    const onLocked = () => setLocked(true);
    window.addEventListener('jarvis-locked', onLocked);
    window.jarvisElectron?.onPushToTalk(() => toggleListening());
    window.jarvisElectron?.onMiniMuteMic?.(() => {
      if (useStore.getState().listening) toggleListening(false);
      useStore.getState().toast('info', 'Mic mute — mini logo se dobara on karein');
    });
    window.jarvisElectron?.onMiniModeChanged?.((on: boolean) => {
      const c = useStore.getState().config || {};
      useStore.getState().set({ config: { ...c, general: { ...(c.general || {}), mini_mode: on } } });
      api.putConfig({ general: { mini_mode: on } }).catch(() => {});
    });
    window.jarvisElectron?.onSystemResumed?.(async () => {
      const store = useStore.getState();
      store.addLog('info', '☀ System resumed — checking backend and listening');
      refreshStatuses();
      refreshWeather();
      // Mic streams often die across sleep: restart capture cleanly.
      if (store.listening) {
        await toggleListening(false);
        setTimeout(() => toggleListening(true), 700);
      } else if (shouldAutoListen(store.config)) {
        setTimeout(() => toggleListening(true), 700);
      }
    });
    window.jarvisElectron?.onBackendRestarting?.((info: any) => {
      useStore.getState().addLog('warn',
        `Backend crashed — auto-restart #${info?.attempt || '?'} in ${Math.round((info?.delayMs || 0) / 1000)}s`);
      useStore.getState().toast('warning', 'JARVIS backend restarting automatically…');
    });
    window.jarvisElectron?.onBackendReady?.(() => {
      useStore.getState().addLog('info', 'Backend ready');
    });
    window.jarvisElectron?.onEmergencyStop?.(() => {
      stopSpeaking();
      useStore.getState().toast('warning', 'Emergency stop — desktop control halted');
      useStore.getState().addLog('warn', '🛑 Emergency stop (hotkey)');
      api.agentStop().catch(() => {});
    });
    return () => { alive = false; clearTimeout(wsTimer); try { ws?.close(); } catch { /* noop */ } (boot as any).cleanup?.(); };
  }, []);

  // Mini floating orb mirrors core state (listening/thinking/speaking).
  useEffect(() => {
    const state = locked ? 'locked'
      : s.listening && s.aiState === 'idle' ? 'listening' : s.aiState;
    window.jarvisElectron?.setMiniState?.(state, s.theme);
  }, [s.aiState, s.listening, s.theme, locked]);

  const aiOnline = s.aiStatus?.ollama_running ?? s.aiStatus?.available;
  const aiDot = !s.connected ? 'off' : aiOnline ? 'on' : 'warn';
  const aiLabel = !s.connected ? 'Backend offline'
    : s.aiStatus ? (aiOnline ? `AI online · ${s.aiStatus.current_model || s.aiStatus.default_model || 'model ready'}` : 'Ollama not running')
    : 'Backend online';

  if (locked) {
    return (
      <div className={`app theme-${s.theme}`} style={{ display: 'flex',
        alignItems: 'center', justifyContent: 'center', flexDirection: 'column', gap: 16 }}>
        <h1>J.A.R.V.I.S. 🔒</h1>
        <p>PIN likhein, Sir.</p>
        <input type="password" inputMode="numeric" value={pin} autoFocus
          onChange={(e) => setPin(e.target.value)}
          onKeyDown={async (e) => {
            if (e.key !== 'Enter') return;
            const r: any = await api.unlock(pin).catch(() => null);
            if (r?.success) { setLocked(false); setPin(''); }
            else s.toast('error', r?.reason || 'PIN ghalat hai');
          }}
          style={{ fontSize: 28, textAlign: 'center', letterSpacing: 8,
                   padding: '10px 18px', borderRadius: 12 }} />
        <button className="btn primary" onClick={async () => {
          const r: any = await api.unlock(pin).catch(() => null);
          if (r?.success) { setLocked(false); setPin(''); }
          else s.toast('error', r?.reason || 'PIN ghalat hai');
        }}>Unlock</button>
        <small>PIN bhool gaye? JARVIS data folder mein config.json se
          "security" section delete karein.</small>
      </div>
    );
  }
  return (
    <div className={`app theme-${s.theme}`}>
      <div className="bg-grid" /><div className="bg-scan" /><LectureBoard />
      <header className="topbar">
        <div className="brand"><Logo />
          <div><div className="brand-name">J.A.R.V.I.S.</div>
            <div className="brand-sub">AI DESKTOP ASSISTANT · v2.1.0 · ClickLytics</div></div>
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
          <span className="status-dots" title={`Backend ${s.connected ? 'online' : 'offline'} · ${aiLabel} · Mic ${s.listening ? 'listening' : 'off'}`}>
            <span className={`sdot ${s.connected ? 'on' : 'off'}`} />
            <span className={`sdot ${aiDot === 'on' ? 'on' : aiDot === 'warn' ? 'warn' : 'off'}`} />
            <span className={`sdot ${s.listening ? 'mic' : ''}`} />
          </span>
          <span className={`ai-status ${aiDot}`} title={aiLabel}><span className="dot" />{aiLabel}</span>
          <div className="theme-switch" role="group" aria-label="Interface mode">
            <button className={s.theme === 'jarvis' ? 'active cyan' : ''} title="JARVIS mode (cyan)"
              onClick={() => setThemeMode('jarvis')}>JARVIS</button>
            <button className={s.theme === 'crimson' ? 'active crimson' : ''} title="Crimson Mode (red) — or say 'activate crimson mode'"
              onClick={() => setThemeMode('crimson')}>CRIMSON</button>
          </div>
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
            <aside className="col left hud-rail"><VitalsPanel /><ClockPanel /></aside>
            <section className="col center hud-center">
              <div className="core-stage">
                {s.showEarth && (
                  <div className="earth-bg">
                    <Suspense fallback={null}><Earth /></Suspense>
                  </div>
                )}
                <Core />
                <button className={`earth-toggle ${s.showEarth ? 'on' : ''}`}
                  title={s.showEarth ? 'Hide Earth hologram' : 'Show Earth hologram behind the core'}
                  onClick={() => s.set({ showEarth: !s.showEarth })}>
                  <Globe2 size={14} /> Earth
                </button>
              </div>
              <QuickChips />
              <Conversation />
              <CommandInput />
            </section>
            <aside className="col right hud-rail"><WeatherPanel /><LogPanel /></aside>
          </>
        )}
        {s.tab === 'memory' && <MemoryPanel />}
        {s.tab === 'activity' && <ActivityPanel />}
      </main>

      <footer className="bottombar">
        <button className="btn primary" onClick={() => s.set({ drawerOpen: !s.drawerOpen })}>
          <LayoutGrid size={15} /> Command Center
        </button>
        <span className="footer-hint">Say “Jarvis, …” · “activate crimson mode” · Ctrl+Shift+J</span>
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
