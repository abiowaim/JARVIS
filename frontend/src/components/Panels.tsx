import { useEffect, useRef, useState } from 'react';
import {
  Cpu, MemoryStick, Battery, BatteryCharging, HardDrive, Clock3, CloudSun, Search,
  Hand, Video, VideoOff, TerminalSquare, Pin, PinOff, Trash2, Plus, Droplets, Wind,
  Thermometer, Brain, History,
} from 'lucide-react';
import { useStore } from '../store/store';
import { api, errMsg } from '../lib/api';
import { refreshWeather } from '../lib/actions';

export function Panel({ title, icon, children, id, className = '' }: any) {
  return (
    <section id={id} className={`panel ${className}`}>
      <header className="panel-head"><span className="panel-title">{icon}{title}</span><span className="reticle" /></header>
      <div className="panel-body">{children}</div>
    </section>
  );
}

function SegBar({ value, tone }: { value: number | null | undefined; tone?: string }) {
  const v = value == null || Number.isNaN(value) ? null : Math.max(0, Math.min(100, value));
  const segs = 24;
  const lit = v == null ? 0 : Math.round((v / 100) * segs);
  const cls = tone || (v == null ? '' : v > 90 ? 'crit' : v > 75 ? 'warn' : 'ok');
  return (
    <div className={`segbar ${cls}`} role="meter" aria-valuenow={v ?? undefined}>
      {Array.from({ length: segs }, (_, i) => <span key={i} className={i < lit ? 'lit' : ''} />)}
    </div>
  );
}
const fmtUptime = (s?: number | null) => {
  if (s == null) return '—';
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
};

export function VitalsPanel() {
  const t = useStore((s) => s.telemetry);
  const connected = useStore((s) => s.connected);
  const row = (icon: any, label: string, value: string, pct: number | null | undefined) => (
    <div className="vital" key={label}>
      <div className="vital-top"><span>{icon}{label}</span><b>{value}</b></div>
      <SegBar value={pct} />
    </div>
  );
  return (
    <Panel title="System Vitals" icon={<Cpu size={14} />}>
      {!t && <p className="hint">{connected ? 'Waiting for telemetry…' : 'Backend offline — telemetry unavailable. Retrying…'}</p>}
      {row(<Cpu size={13} />, 'CPU', t?.cpu_percent != null ? `${t.cpu_percent.toFixed(0)}%` : '—', t?.cpu_percent)}
      {row(<MemoryStick size={13} />, 'RAM',
        t?.ram_percent != null
          ? `${t.ram_used_gb?.toFixed(1) ?? '—'} / ${t.ram_total_gb?.toFixed(0) ?? '—'} GB · ${t.ram_percent.toFixed(0)}%`
          : '—', t?.ram_percent)}
      {row(t?.battery_charging ? <BatteryCharging size={13} /> : <Battery size={13} />, 'Battery',
        t?.battery_percent == null ? 'n/a (desktop)' : `${t.battery_percent.toFixed(0)}%${t.battery_charging ? ' · charging' : ''}`,
        t?.battery_percent)}
      {row(<HardDrive size={13} />, 'Disk', t?.disk_percent != null ? `${t.disk_percent.toFixed(0)}% used` : '—', t?.disk_percent)}
      <div className="vital-foot"><Clock3 size={13} /> Uptime <b>{fmtUptime(t?.uptime_seconds)}</b></div>
    </Panel>
  );
}

const GESTURES: Array<[string, string]> = [
  ['Open palm', 'Stop / pause'], ['Fist', 'Confirm'], ['Thumbs up', 'Volume up'],
  ['Thumbs down', 'Volume down'], ['Peace (V)', 'Next track'], ['Point', 'Select / click'],
  ['Pinch', 'Grab / drag'], ['Wave', 'Wake / greet'],
];
export function HandPanel() {
  const gesture = useStore((s) => s.gesture);
  const visionStatus = useStore((s) => s.visionStatus);
  const toast = useStore((s) => s.toast);
  const addLog = useStore((s) => s.addLog);
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [on, setOn] = useState(false);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [deviceId, setDeviceId] = useState('');

  const stop = () => { streamRef.current?.getTracks().forEach((tr) => tr.stop()); streamRef.current = null; setOn(false); };
  const start = async (id = deviceId) => {
    try {
      stop();
      const stream = await navigator.mediaDevices.getUserMedia({
        video: id ? { deviceId: { exact: id }, width: 640, height: 480 } : { width: 640, height: 480 },
      });
      streamRef.current = stream;
      if (videoRef.current) { videoRef.current.srcObject = stream; await videoRef.current.play(); }
      setOn(true);
      const all = await navigator.mediaDevices.enumerateDevices();
      setDevices(all.filter((d) => d.kind === 'videoinput'));
      addLog('info', 'Camera preview started (local only)');
    } catch (e: any) {
      toast('error', `Camera unavailable: ${e?.message || e}`);
      setOn(false);
    }
  };
  useEffect(() => () => stop(), []);
  const visionLabel = visionStatus
    ? (visionStatus.running || visionStatus.available ? 'vision service active' : 'vision service not running')
    : 'vision status unknown';
  return (
    <Panel title="Hand Tracking" icon={<Hand size={14} />} id="hand-panel" className="grow">
      <div className="camera-box">
        <video ref={videoRef} muted playsInline className={on ? '' : 'hidden'} />
        {!on && <div className="camera-off"><VideoOff size={22} /><span>Camera off</span></div>}
        <div className="scanline" />
        {gesture && on && <div className="gesture-badge">{gesture.gesture} · {Math.round((gesture.confidence || 0) * 100)}%</div>}
      </div>
      <div className="row-gap">
        <button className="btn small" onClick={() => (on ? stop() : start())}>
          {on ? <VideoOff size={14} /> : <Video size={14} />} {on ? 'Stop preview' : 'Start preview'}
        </button>
        <select value={deviceId} disabled={!devices.length}
          onChange={(e) => { setDeviceId(e.target.value); if (on) start(e.target.value); }}>
          <option value="">{devices.length ? 'Default camera' : 'No cameras listed yet'}</option>
          {devices.map((d, i) => <option key={d.deviceId} value={d.deviceId}>{d.label || `Camera ${i + 1}`}</option>)}
        </select>
      </div>
      <div className="row-gap">
        <button className="btn small" onClick={async () => {
          try {
            const cfg: any = await api.getConfig().catch(() => ({}));
            await api.putConfig({ ...cfg, privacy: { ...(cfg.privacy || {}), camera_permission: true },
              camera: { ...(cfg.camera || {}), enabled: true, gestures_enabled: true } });
            const r: any = await api.visionStart();
            toast(r?.success === false ? 'warning' : 'success', r?.message || r?.reason || 'Gesture service started');
          } catch (e: any) { toast('error', `Gesture service failed: ${errMsg(e)}`); }
        }}>Start gesture service</button>
        <button className="btn small ghost" onClick={async () => {
          try { await api.visionStop(); toast('info', 'Gesture service stopped'); }
          catch (e: any) { toast('error', `Stop failed: ${errMsg(e)}`); }
        }}>Stop</button>
      </div>
      <p className="hint">Status: {on ? 'preview live' : 'preview off'} · {visionLabel}
        {gesture ? ` · last gesture: ${gesture.gesture}` : ' · no gesture detected yet'}</p>
      <ul className="gesture-guide">
        {GESTURES.map(([g, a]) => (
          <li key={g} className={gesture?.gesture?.toLowerCase() === g.toLowerCase() ? 'active' : ''}>
            <span>{g}</span><b>{a}</b>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function ClockPanel() {
  const [now, setNow] = useState(new Date());
  useEffect(() => { const id = setInterval(() => setNow(new Date()), 250); return () => clearInterval(id); }, []);
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return (
    <Panel title="Local Time" icon={<Clock3 size={14} />}>
      <div className="clock-time">
        {now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })}
        <span className="clock-sec">:{String(now.getSeconds()).padStart(2, '0')}</span>
      </div>
      <div className="clock-date">
        {now.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}
      </div>
      <div className="hint">{tz}</div>
    </Panel>
  );
}

export function WeatherPanel() {
  const w = useStore((s) => s.weather);
  const toast = useStore((s) => s.toast);
  const [q, setQ] = useState('');
  const [results, setResults] = useState<any[]>([]);
  const [busy, setBusy] = useState(false);
  const search = async (e: any) => {
    e.preventDefault();
    if (!q.trim()) return;
    setBusy(true);
    try {
      const r: any = await api.weatherSearch(q.trim());
      const list = Array.isArray(r) ? r : r?.results || r?.locations || [];
      setResults(list);
      if (!list.length) { await refreshWeather(q.trim()); }
    } catch (err: any) {
      // Search route may be unavailable — try direct weather for the query.
      try { await refreshWeather(q.trim()); }
      catch { toast('error', `Weather search failed: ${errMsg(err)}`); }
    } finally { setBusy(false); }
  };
  return (
    <Panel title="Weather" icon={<CloudSun size={14} />}>
      {w ? (
        <>
          <div className="weather-main">
            <div><div className="weather-temp">{w.temp_c != null ? `${Math.round(w.temp_c)}°C` : '—'}</div>
              <div className="weather-cond">{w.condition}</div></div>
            <div className="weather-meta">
              <span><Thermometer size={12} /> feels {(w.feels_like_c ?? w.temp_c) != null ? `${Math.round(w.feels_like_c ?? w.temp_c)}°C` : '—'}</span>
              <span><Droplets size={12} /> {w.humidity ?? '—'}%</span>
              <span><Wind size={12} /> {w.wind_kph ?? '—'} km/h</span>
            </div>
          </div>
          <div className="weather-loc">{w.location}</div>
          {Array.isArray(w.hourly) && w.hourly.length > 0 && (
            <div className="weather-strip">
              {w.hourly.slice(0, 6).map((h: any, i: number) => (
                <div key={i}><span>{h.time || h.hour || ''}</span><b>{Math.round(h.temp_c)}°</b></div>
              ))}
            </div>
          )}
          {Array.isArray(w.daily) && w.daily.length > 0 && (
            <div className="weather-strip">
              {w.daily.slice(0, 5).map((d: any, i: number) => (
                <div key={i}><span>{d.day || d.date || ''}</span><b>{(d.max_c ?? d.temp_c) != null ? Math.round(d.max_c ?? d.temp_c) : '—'}°/{(d.min_c ?? d.temp_c) != null ? Math.round(d.min_c ?? d.temp_c) : '—'}°</b></div>
              ))}
            </div>
          )}
        </>
      ) : <p className="hint">No weather yet — backend offline or location not set. Search below.</p>}
      <form className="inline-form" onSubmit={search}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search city…" />
        <button className="btn small" type="submit" disabled={busy}><Search size={14} /></button>
      </form>
      {results.length > 0 && (
        <ul className="result-list">
          {results.slice(0, 6).map((r: any, i: number) => {
            const label = typeof r === 'string' ? r : [r.name, r.region, r.country].filter(Boolean).join(', ');
            return <li key={i}><button onClick={() => { setResults([]); refreshWeather(label); }}>{label}</button></li>;
          })}
        </ul>
      )}
    </Panel>
  );
}

export function LogPanel({ tall = false }: { tall?: boolean }) {
  const logs = useStore((s) => s.logs);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { ref.current?.scrollTo({ top: ref.current.scrollHeight }); }, [logs.length]);
  return (
    <Panel title="System Log" icon={<TerminalSquare size={14} />} className={tall ? 'grow' : 'grow'}>
      <div className="log-box" ref={ref}>
        {logs.length === 0 && <div className="log-line dim">No events yet.</div>}
        {logs.map((l) => (
          <div key={l.id} className={`log-line lvl-${l.level}`}>
            <span className="log-ts">{new Date(l.ts).toLocaleTimeString([], { hour12: false })}</span>
            <span className="log-lvl">{l.level.toUpperCase()}</span>
            <span>{l.message}</span>
          </div>
        ))}
      </div>
    </Panel>
  );
}

export function MemoryPanel() {
  const toast = useStore((s) => s.toast);
  const [items, setItems] = useState<any[]>([]);
  const [q, setQ] = useState('');
  const [draft, setDraft] = useState('');
  const [loading, setLoading] = useState(false);
  const load = async (query = q) => {
    setLoading(true);
    try {
      const r: any = await api.memoryList(query || undefined);
      setItems(Array.isArray(r) ? r : r?.items || r?.memories || []);
    } catch (e: any) { toast('error', `Memory load failed: ${errMsg(e)}`); setItems([]); }
    finally { setLoading(false); }
  };
  useEffect(() => { load(''); }, []);
  const add = async (e: any) => {
    e.preventDefault();
    if (!draft.trim()) return;
    try { await api.memoryAdd(draft.trim()); setDraft(''); toast('success', 'Memory saved'); load(); }
    catch (err: any) { toast('error', `Could not save memory: ${errMsg(err)}`); }
  };
  const togglePin = async (m: any) => {
    try { await api.memoryUpdate(m.id, { pinned: !m.pinned }); load(); }
    catch (err: any) { toast('error', `Pin failed: ${errMsg(err)}`); }
  };
  const remove = async (m: any) => {
    try { await api.memoryDelete(m.id); toast('success', 'Memory deleted'); load(); }
    catch (err: any) { toast('error', `Delete failed: ${errMsg(err)}`); }
  };
  const sorted = [...items].sort((a, b) => Number(b.pinned || 0) - Number(a.pinned || 0));
  return (
    <Panel title="Memory" icon={<Brain size={14} />} className="grow full-panel">
      <form className="inline-form" onSubmit={(e) => { e.preventDefault(); load(); }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search memories…" />
        <button className="btn small" type="submit"><Search size={14} /> Search</button>
        <button className="btn small ghost" type="button" onClick={() => { setQ(''); load(''); }}>All</button>
      </form>
      <form className="inline-form" onSubmit={add}>
        <input value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Teach JARVIS something to remember…" />
        <button className="btn small primary" type="submit"><Plus size={14} /> Add</button>
      </form>
      {loading && <p className="hint">Loading…</p>}
      {!loading && sorted.length === 0 && <p className="hint">Nothing stored yet (or backend offline).</p>}
      <ul className="memory-list">
        {sorted.map((m: any) => (
          <li key={m.id} className={m.pinned ? 'pinned' : ''}>
            <span className="memory-text">{m.content || m.text}</span>
            {m.created_at && <span className="hint">{new Date(m.created_at).toLocaleDateString()}</span>}
            <button className="icon-btn" title={m.pinned ? 'Unpin' : 'Pin'} onClick={() => togglePin(m)}>
              {m.pinned ? <PinOff size={14} /> : <Pin size={14} />}
            </button>
            <button className="icon-btn danger" title="Delete" onClick={() => remove(m)}><Trash2 size={14} /></button>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function ActivityPanel() {
  const messages = useStore((s) => s.messages);
  return (
    <div className="activity-grid">
      <Panel title="Conversation History" icon={<History size={14} />} className="grow">
        <div className="log-box">
          {messages.length === 0 && <div className="log-line dim">No conversation yet this session.</div>}
          {messages.map((m) => (
            <div key={m.id} className="log-line">
              <span className="log-ts">{new Date(m.ts).toLocaleTimeString([], { hour12: false })}</span>
              <span className="log-lvl">{m.role.toUpperCase()}</span><span>{m.text}</span>
            </div>
          ))}
        </div>
      </Panel>
      <LogPanel tall />
      <HandPanel />
    </div>
  );
}
