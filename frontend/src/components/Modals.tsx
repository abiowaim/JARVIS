import { useEffect, useState } from 'react';
import {
  X, Settings as SettingsIcon, Cpu, Mic, Camera, Palette, Shield, Wrench, User,
  AppWindow, Zap, Music, Trash2, Download, CheckCircle2, AlertTriangle, Loader2,
  Play, Pause, SkipBack, SkipForward, Volume2, VolumeX, Globe, Code2, FileText,
  FolderOpen, Calculator, Terminal, MonitorCog, Mail, Plus,
} from 'lucide-react';
import { useStore } from '../store/store';
import { api, errMsg } from '../lib/api';
import { sendCommand, toggleListening, setThemeMode } from '../lib/actions';
import { startMicAnalyser, stopMicAnalyser, beginPcmCapture, endPcmCapture, micLevel } from '../lib/audio';

const getPath = (obj: any, path: string, fallback: any = '') => {
  let cur = obj;
  for (const k of path.split('.')) { if (cur == null) break; cur = cur[k]; }
  if (cur !== undefined) return cur;
  const flat = obj?.[path.split('.').pop()!];
  return flat !== undefined ? flat : fallback;
};
const setPath = (obj: any, path: string, value: any) => {
  const next = JSON.parse(JSON.stringify(obj || {}));
  const parts = path.split('.');
  let cur = next;
  for (let i = 0; i < parts.length - 1; i++) { cur[parts[i]] = cur[parts[i]] || {}; cur = cur[parts[i]]; }
  cur[parts[parts.length - 1]] = value;
  return next;
};

function Field({ label, children, hint }: any) {
  return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}
function Toggle({ value, onChange, label }: any) {
  return (
    <button type="button" className={`toggle ${value ? 'on' : ''}`} onClick={() => onChange(!value)} aria-pressed={!!value}>
      <span className="toggle-knob" /><span>{label}</span>
    </button>
  );
}

export function SettingsModal() {
  const open = useStore((s) => s.settingsOpen);
  const config = useStore((s) => s.config);
  const aiStatus = useStore((s) => s.aiStatus);
  const voiceStatus = useStore((s) => s.voiceStatus);
  const visionStatus = useStore((s) => s.visionStatus);
  const set = useStore((s) => s.set);
  const toast = useStore((s) => s.toast);
  const [section, setSection] = useState('general');
  const [draft, setDraft] = useState<any>({});
  const [saving, setSaving] = useState(false);
  const [diag, setDiag] = useState<any[] | null>(null);
  const [diagBusy, setDiagBusy] = useState(false);
  const [aiBusy, setAiBusy] = useState('');
  const downloads = useStore((s) => s.downloads);
  const [accounts, setAccounts] = useState<any>(null);
  const [contacts, setContacts] = useState<any[]>([]);
  const [accBusy, setAccBusy] = useState(false);
  const [sttBusy, setSttBusy] = useState(false);
  useEffect(() => {
    if (open && section === 'accounts' && accounts === null) {
      api.getAccounts().then((r: any) => {
        setAccounts({ ...(r.accounts || {}), email_password: '', has_password: r.has_password, password_storage: r.password_storage });
        setContacts(r.contacts || []);
      }).catch((e: any) => toast('error', `Could not load accounts: ${errMsg(e)}`));
    }
  }, [open, section]);

  useEffect(() => { if (open) setDraft(config || {}); }, [open, config]);
  if (!open) return null;
  const g = (p: string, fb: any = '') => getPath(draft, p, fb);
  const put = (p: string, v: any) => setDraft((d: any) => setPath(d, p, v));

  const save = async () => {
    setSaving(true);
    try {
      const saved = await api.putConfig(draft);
      set({ config: saved && typeof saved === 'object' && Object.keys(saved).length ? saved : draft });
      // Apply window-level settings through Electron IPC when available.
      window.jarvisElectron?.setAlwaysOnTop(!!g('general.always_on_top', false));
      window.jarvisElectron?.setFullscreen(!!g('general.fullscreen', false));
      window.jarvisElectron?.setAutostart(!!g('general.autostart', true));
      window.jarvisElectron?.setMinimizeToTray?.(g('general.minimize_to_tray', true) !== false);
      window.jarvisElectron?.setCloseToTray?.(g('general.close_to_tray', true) !== false);
      toast('success', 'Settings saved');
      set({ settingsOpen: false });
    } catch (e: any) {
      toast('error', `Could not save settings: ${errMsg(e)}`);
    } finally { setSaving(false); }
  };
  const runDiag = async () => {
    setDiagBusy(true);
    try {
      const r: any = await api.diagnostics();
      setDiag(r?.checks || r?.results || []);
    } catch (e: any) { toast('error', `Diagnostics failed: ${errMsg(e)}`); setDiag([]); }
    finally { setDiagBusy(false); }
  };
  const sections = [
    ['general', User, 'General'], ['ai', Cpu, 'AI'], ['accounts', Mail, 'Accounts'], ['voice', Mic, 'Voice'],
    ['camera', Camera, 'Camera'], ['appearance', Palette, 'Appearance'],
    ['privacy', Shield, 'Privacy'], ['security', Shield, 'Security'],
    ['advanced', Wrench, 'Advanced'],
  ] as const;
  const models: string[] = aiStatus?.models || [];

  return (
    <div className="overlay" onClick={() => set({ settingsOpen: false })}>
      <div className="modal settings-modal panel" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h2><SettingsIcon size={17} /> Settings</h2>
          <button className="icon-btn" onClick={() => set({ settingsOpen: false })}><X size={16} /></button>
        </div>
        <div className="settings-body">
          <nav className="settings-nav">
            {sections.map(([id, Icon, label]) => (
              <button key={id} className={section === id ? 'active' : ''} onClick={() => setSection(id)}>
                <Icon size={15} /> {label}
              </button>
            ))}
          </nav>
          <div className="settings-pane">
            {section === 'general' && <>
              <Field label="Assistant name"><input value={g('general.assistant_name', 'JARVIS')} onChange={(e) => put('general.assistant_name', e.target.value)} /></Field>
              <Field label="Your name"><input value={g('user.name', '')} onChange={(e) => put('user.name', e.target.value)} placeholder="e.g. Adnan" /></Field>
              <Field label="Language / Zuban">
                <select value={g('general.language', 'mix')} onChange={(e) => put('general.language', e.target.value)}>
                  <option value="mix">Roman Urdu + English (recommended)</option>
                  <option value="ur">Urdu script (اردو)</option>
                  <option value="en">English</option>
                </select>
              </Field>
              <Field label="Reply length (yapper control)">
                <select value={g('general.reply_length', 'concise')} onChange={(e) => put('general.reply_length', e.target.value)}>
                  <option value="concise">Concise — short jawab (recommended)</option>
                  <option value="normal">Normal</option>
                  <option value="detailed">Detailed</option>
                </select>
              </Field>
              <Toggle label="Execution Mode — cursor se task khud kare (confidential pehle poochega)" value={g('general.execution_mode', true)} onChange={(v: boolean) => put('general.execution_mode', v)} />
              <Toggle label="Mini floating logo — screen par hamesha rahe" value={g('general.mini_mode', true)} onChange={(v: boolean) => { put('general.mini_mode', v); (window as any).jarvisElectron?.setMiniMode?.(v); }} />
              <Toggle label="Mini logo auto-show jab main window minimize/tray mein jaye" value={g('general.mini_auto_show', true)} onChange={(v: boolean) => { put('general.mini_auto_show', v); (window as any).jarvisElectron?.setMiniAutoShow?.(v); }} />
              <p className="hint">Mini logo: click = JARVIS khole, double-click = baat karein, right-click = menu (mute mic / hide / quit), drag = jagah badlein. Voice: "mini mode on/off".</p>
              <Toggle label="Start with Windows (always available)" value={g('general.autostart', true)} onChange={(v: boolean) => put('general.autostart', v)} />
              <Toggle label="Always on top" value={g('general.always_on_top', false)} onChange={(v: boolean) => put('general.always_on_top', v)} />
              <Toggle label="Fullscreen" value={g('general.fullscreen', false)} onChange={(v: boolean) => put('general.fullscreen', v)} />
              <Toggle label="Minimize to tray" value={g('general.minimize_to_tray', true)} onChange={(v: boolean) => put('general.minimize_to_tray', v)} />
              <Toggle label="Close button hides to tray (keeps listening)" value={g('general.close_to_tray', true)} onChange={(v: boolean) => put('general.close_to_tray', v)} />
              <Toggle label="Auto-listen for wake word on start & wake from sleep" value={g('general.auto_listen', true)} onChange={(v: boolean) => put('general.auto_listen', v)} />
              <Toggle label="Say “Jarvis is ready” on launch" value={g('general.ready_greeting', false)} onChange={(v: boolean) => put('general.ready_greeting', v)} />
              <p className="hint">Auto-listen needs microphone permission (Privacy → Full control or microphone). Quit fully from the tray icon menu.</p>
              <h3>🎓 Lecture Mode (teacher)</h3>
              <p className="hint">Say "Jarvis, explain digital marketing to my students" — JARVIS teaches with a fullscreen board, objectives, examples, summary and quiz. Voice: next point / pause lecture / end lecture.</p>
              <Field label="Lecture level">
                <select value={g('lecture.level', 'beginner')} onChange={(e) => put('lecture.level', e.target.value)}>
                  <option value="beginner">Beginner</option>
                  <option value="intermediate">Intermediate</option>
                  <option value="advanced">Advanced</option>
                </select>
              </Field>
              <Field label="Lecture language">
                <select value={g('lecture.language', 'english')} onChange={(e) => put('lecture.language', e.target.value)}>
                  <option value="english">Simple English</option>
                  <option value="urdu-mix">English + Urdu mix</option>
                </select>
              </Field>
              <Field label="Class / course name"><input value={g('lecture.course', '')} onChange={(e) => put('lecture.course', e.target.value)} placeholder="e.g. Digital Marketing, Hajvery Skills Institute" /></Field>
            </>}
            {section === 'ai' && <>
              <p className="hint"><b>100% Free — no API key, no credits.</b> Brain, voice,
                tasveer (image) sab aap ke PC par local chalta hai. Sirf ek dafa
                free models download hote hain, aap ki marzi se.</p>
              <p className="status-line">Ollama: <b className={(aiStatus?.ollama_running ?? aiStatus?.available) ? 'ok' : 'bad'}>{aiStatus ? ((aiStatus.ollama_running ?? aiStatus.available) ? 'running' : 'not running') : 'unknown (backend offline?)'}</b>
                {(aiStatus?.current_model || aiStatus?.default_model) && <> · current model <b>{aiStatus.current_model || aiStatus.default_model}</b></>}
                {aiStatus?.available && (aiStatus.model_present ? ' · model installed ✓' : ' · model NOT downloaded yet')}</p>
              {(() => { const dl: any = Object.values(downloads)[0]; return dl ? <>
                <div className="seg-bar"><div className="seg-fill" style={{ width: `${Math.min(100, dl.percent || 0)}%` }} /></div>
                <p className="hint">{dl.status || 'Downloading'} {dl.name || ''}: {Math.round(dl.percent || 0)}%</p>
              </> : null; })()}
              {!aiStatus?.available && (
                <button className="btn primary" disabled={aiBusy === 'install'} onClick={async () => {
                  setAiBusy('install');
                  try { await api.installOllama(); toast('info', 'Downloading Ollama installer — confirm the installer window when it appears.'); }
                  catch (e: any) { toast('error', `Ollama install failed to start: ${errMsg(e)}`); }
                  finally { setAiBusy(''); }
                }}>{aiBusy === 'install' ? <Loader2 size={14} className="spin" /> : <Download size={14} />} Install Ollama (one click)</button>
              )}
              {aiStatus?.available && !aiStatus?.model_present && (
                <button className="btn primary" disabled={aiBusy === 'pull'} onClick={async () => {
                  setAiBusy('pull');
                  try { await api.downloadModel(g('ai.model', aiStatus?.default_model)); toast('info', 'Model download started — watch progress above.'); }
                  catch (e: any) { toast('error', `Model download failed: ${errMsg(e)}`); }
                  finally { setAiBusy(''); }
                }}>{aiBusy === 'pull' ? <Loader2 size={14} className="spin" /> : <Download size={14} />} Download model ({g('ai.model', aiStatus?.default_model)})</button>
              )}
              {aiStatus?.available && !(aiStatus.models || []).some((m: string) => m.includes('moondream')) && (
                <button className="btn" disabled={aiBusy === 'vision'} onClick={async () => {
                  setAiBusy('vision');
                  try { await api.downloadModel('moondream'); toast('info', 'Vision model (moondream, ~1.7GB) download started — enables screen reading.'); }
                  catch (e: any) { toast('error', `Vision model download failed: ${errMsg(e)}`); }
                  finally { setAiBusy(''); }
                }}>{aiBusy === 'vision' ? <Loader2 size={14} className="spin" /> : <Download size={14} />} Download vision model for Screen Watch (moondream, ~1.7GB)</button>
              )}
              {aiStatus?.slow_model && !aiStatus?.fast_model_installed && (
                <button className="btn primary" disabled={aiBusy === 'fast'} onClick={async () => {
                  setAiBusy('fast');
                  try {
                    await api.downloadModel(aiStatus.fast_model || 'qwen2.5:3b-instruct');
                    toast('info', 'Fast model downloading (1.9GB) — JARVIS switches to it automatically when ready.');
                  } catch (e: any) { toast('error', `Download failed: ${errMsg(e)}`); }
                  finally { setAiBusy(''); }
                }}><Zap size={14} /> Switch to fast model (download 1.9GB) — replies in seconds, not 20s</button>
              )}
              <Field label="Speed mode" hint="Ultra-fast replies quickest on CPU; Quality is smartest but slowest">
                <select value={g('ai.speed_mode', 'balanced')} onChange={(e) => {
                  const mode = e.target.value;
                  put('ai.speed_mode', mode);
                  put('ai.model', mode === 'ultra' ? 'qwen2.5:1.5b-instruct'
                    : mode === 'smart' ? 'qwen2.5:7b-instruct'
                    : mode === 'quality14' ? 'qwen2.5:14b-instruct'
                    : mode === 'llama' ? 'llama3.1:8b'
                    : mode === 'quality' ? 'qwen3.5:4b' : 'qwen2.5:3b-instruct');
                }}>
                  <option value="ultra">⚡ Ultra-fast (qwen2.5:1.5b, ~1GB)</option>
                  <option value="balanced">Balanced fast (qwen2.5:3b, ~1.9GB)</option>
                  <option value="smart">🧠 Smart (qwen2.5:7b, ~4.7GB — 17GB RAM ke liye best, thora slow)</option>
                  <option value="llama">Llama 3.1 8b (~4.9GB, smart)</option>
                  <option value="quality14">Quality max (qwen2.5:14b, ~9GB — sirf zyada RAM, slow)</option>
                  <option value="quality">Quality (qwen3.5:4b, slow)</option>
                </select>
              </Field>
              <Field label="Model" hint="qwen2.5:3b-instruct = fast; qwen2.5:1.5b-instruct = ultra-fast; qwen3.5:4b = smarter but slow on CPU">
                <select value={g('ai.model', aiStatus?.current_model || aiStatus?.default_model || 'qwen2.5:3b-instruct')} onChange={(e) => put('ai.model', e.target.value)}>
                  {Array.from(new Set([g('ai.model', aiStatus?.default_model || 'qwen2.5:3b-instruct'),
                    'qwen2.5:3b-instruct', 'qwen2.5:1.5b-instruct', 'qwen2.5:7b-instruct',
                    'qwen2.5:14b-instruct', 'llama3.1:8b', 'qwen3.5:4b', ...models].filter(Boolean)))
                    .map((m) => <option key={m} value={m}>{m}{models.includes(m) ? ' (installed)' : ''}</option>)}
                </select>
              </Field>
              {aiStatus?.available && !models.includes(g('ai.model', '')) && (
                <button className="btn" disabled={aiBusy === 'pull2'} onClick={async () => {
                  setAiBusy('pull2');
                  try { await api.downloadModel(g('ai.model', 'qwen2.5:3b-instruct')); toast('info', 'Model download started — watch progress above, then Save settings.'); }
                  catch (e: any) { toast('error', `Model download failed: ${errMsg(e)}`); }
                  finally { setAiBusy(''); }
                }}><Download size={14} /> Download selected model</button>
              )}
              <Field label={`Temperature (${g('ai.temperature', 0.7)})`}>
                <input type="range" min={0} max={1.5} step={0.05} value={g('ai.temperature', 0.7)} onChange={(e) => put('ai.temperature', Number(e.target.value))} />
              </Field>
              <Field label="Ollama URL"><input value={g('ai.ollama_url', 'http://127.0.0.1:11434')} onChange={(e) => put('ai.ollama_url', e.target.value)} /></Field>
              <h3>🎨 Tasveer / Image (free, local)</h3>
              <p className="hint">"Tasveer banao ..." bolein — Stable Diffusion Turbo aap ke
                PC par banayega (CPU par 1-3 minute). Pehle ek dafa free model
                download (~2.5GB). Koi API key/credit nahi. Video generation
                abhi nahi hai (woh cloud mangti hai).</p>
              <button className="btn" disabled={aiBusy === 'image'} onClick={async () => {
                setAiBusy('image');
                try { const r: any = await api.downloadImageModel();
                  toast(r?.success ? 'success' : 'error', r?.success ? 'Image model ready — "tasveer banao" bolein' : (r?.reason || 'Download failed'));
                } catch (e: any) { toast('error', `Image model: ${errMsg(e)}`); }
                finally { setAiBusy(''); }
              }}>{aiBusy === 'image' ? <Loader2 size={14} className="spin" /> : <Download size={14} />} Download free image model (~2.5GB)</button>
              <details>
                <summary>Advanced (optional) — Cloud brain</summary>
                <p className="hint">Default OFF hai aur zaroori nahi — sab free local chalta hai.
                  Agar aap khud OpenAI/Gemini key dein to data PC se bahar jayega
                  aur un ke credits lagen ge. Key Windows Credential Manager mein
                  save hoti hai, kabhi chat/log mein nahi.</p>
                <Field label="Provider">
                  <select value={g('ai.provider', 'local')} onChange={(e) => put('ai.provider', e.target.value)}>
                    <option value="local">Local free (recommended)</option>
                    <option value="openai">OpenAI (apni key, credits lagen ge)</option>
                    <option value="gemini">Google Gemini (apni key)</option>
                  </select>
                </Field>
                <Field label="Cloud model"><input value={g('ai.cloud_model', '')}
                  placeholder="gpt-4o-mini / gemini-2.0-flash"
                  onChange={(e) => put('ai.cloud_model', e.target.value)} /></Field>
                <Field label="API key (sirf agar cloud chahiye)">
                  <input type="password" placeholder="key yahan paste karein, Save dabayein"
                    onChange={(e) => { (window as any).__jarvisCloudKey = e.target.value; }} />
                </Field>
                <button className="btn" onClick={async () => {
                  const key = (window as any).__jarvisCloudKey || '';
                  const prov = g('ai.provider', 'local');
                  if (!key || prov === 'local') { toast('error', 'Pehle provider chunein aur key likhein'); return; }
                  try { await api.cloudKey(prov, key); (window as any).__jarvisCloudKey = '';
                    toast('success', 'Key Credential Manager mein save ho gayi'); }
                  catch (e: any) { toast('error', errMsg(e)); }
                }}>Save key securely</button>
              </details>
              <Field label="System prompt"><textarea rows={4} value={g('ai.system_prompt', '')} onChange={(e) => put('ai.system_prompt', e.target.value)} placeholder="You are JARVIS…" /></Field>
            </>}
            {section === 'accounts' && <>
              <p className="hint">Connect email so JARVIS can read your inbox and send mail for you.
                Gmail needs an <b>app password</b> (not your normal password): create one at
                myaccount.google.com/apppasswords. The password stays on this machine
                {accounts?.password_storage === 'keyring' ? ' in Windows Credential Manager' : ' in the local config file'}.</p>
              {!accounts && <p className="hint">Loading…</p>}
              {accounts && <>
                <Field label="Email address"><input value={accounts.email_address || ''} placeholder="you@gmail.com"
                  onChange={(e) => setAccounts({ ...accounts, email_address: e.target.value })} /></Field>
                <Field label="App password"><input type="password" value={accounts.email_password || ''}
                  placeholder={accounts.has_password ? '•••••••• (saved — type to replace)' : '16-character app password'}
                  onChange={(e) => setAccounts({ ...accounts, email_password: e.target.value })} /></Field>
                <Field label="IMAP host"><input value={accounts.imap_host || 'imap.gmail.com'}
                  onChange={(e) => setAccounts({ ...accounts, imap_host: e.target.value })} /></Field>
                <Field label="SMTP host"><input value={accounts.smtp_host || 'smtp.gmail.com'}
                  onChange={(e) => setAccounts({ ...accounts, smtp_host: e.target.value })} /></Field>
                <Field label="Calls open" hint="JARVIS opens the call screen; you tap call — it cannot place calls itself">
                  <select value={accounts.call_preference || 'whatsapp'}
                    onChange={(e) => setAccounts({ ...accounts, call_preference: e.target.value })}>
                    <option value="whatsapp">WhatsApp</option>
                    <option value="tel">Phone dialler (tel:)</option>
                  </select>
                </Field>
                <h3>Contacts</h3>
                <p className="hint">Used by "email Ahmed saying…", "message Ahmed on WhatsApp saying…", "call Ahmed".
                  Phone with country code, e.g. +92 345 1234567.</p>
                {contacts.map((c, i) => (
                  <div key={i} className="inline-form">
                    <input value={c.name} placeholder="Name" onChange={(e) => {
                      const next = [...contacts]; next[i] = { ...next[i], name: e.target.value }; setContacts(next);
                    }} />
                    <input value={c.email} placeholder="Email" onChange={(e) => {
                      const next = [...contacts]; next[i] = { ...next[i], email: e.target.value }; setContacts(next);
                    }} />
                    <input value={c.phone} placeholder="Phone" onChange={(e) => {
                      const next = [...contacts]; next[i] = { ...next[i], phone: e.target.value }; setContacts(next);
                    }} />
                    <button type="button" className="btn danger" onClick={() => setContacts(contacts.filter((_, j) => j !== i))}>
                      <Trash2 size={14} /></button>
                  </div>
                ))}
                <button type="button" className="btn" onClick={() => setContacts([...contacts, { name: '', email: '', phone: '' }])}>
                  <Plus size={14} /> Add contact</button>
                <button type="button" className="btn primary" disabled={accBusy} onClick={async () => {
                  setAccBusy(true);
                  try {
                    const r: any = await api.putAccounts({ accounts, contacts });
                    setAccounts({ ...(r.accounts || {}), email_password: '', has_password: r.has_password, password_storage: r.password_storage });
                    setContacts(r.contacts || []);
                    toast('success', 'Accounts saved — try "read my emails"');
                  } catch (e: any) { toast('error', `Could not save accounts: ${errMsg(e)}`); }
                  finally { setAccBusy(false); }
                }}>{accBusy ? 'Saving…' : 'Save accounts'}</button>
              </>}
            </>}
            {section === 'voice' && <>
              <p className="status-line">Speech-to-text: <b>{voiceStatus?.stt
                ? `${voiceStatus.stt.engine} (${voiceStatus.stt.model || 'base'}) — ${voiceStatus.stt.detail || (voiceStatus.stt.available ? 'available' : 'unavailable')}`
                : 'unknown (backend offline?)'}</b></p>
              <p className="hint">Click the mic once, then say "{g('voice.wake_word', 'Jarvis')}, open Chrome". Replies use the Windows voice. If words are misheard, switch to Accurate — it understands accents better.</p>
              <Field label="Speech recognition model">
                <select value={g('voice.stt_model', 'small')} onChange={(e) => put('voice.stt_model', e.target.value)}>
                  <option value="small">Urdu + English (small multilingual, ~460MB) — recommended</option>
                  <option value="base">Urdu + English fast (base multilingual, ~140MB)</option>
                  <option value="base.en">English only fast (base.en, ~140MB)</option>
                  <option value="small.en">English only accurate (small.en, ~460MB)</option>
                </select>
              </Field>
              <button type="button" className="btn" disabled={sttBusy} onClick={async () => {
                setSttBusy(true);
                try {
                  await api.putConfig({ voice: { stt_model: g('voice.stt_model', 'small') } });
                  toast('info', 'Downloading/preparing speech model…');
                  const r: any = await api.voiceWarmup();
                  if (r?.success) { toast('success', `Speech model ready (${r.model || ''})`); set({ voiceStatus: await api.voiceStatus() }); }
                  else toast('error', `Speech model failed: ${r?.reason || 'unknown'}`);
                } catch (e: any) { toast('error', `Speech model failed: ${errMsg(e)}`); }
                finally { setSttBusy(false); }
              }}>{sttBusy ? 'Preparing…' : 'Download / prepare selected speech model'}</button>
              <h3>Human voice (Piper — British + Urdu, offline)</h3>
              <p className="status-line">Piper voice: <b>{voiceStatus?.piper
                ? `${voiceStatus.piper.voice} — ${voiceStatus.piper.detail}`
                : 'unknown'}</b></p>
              <Field label="Voice">
                <select value={g('voice.piper_voice', 'en_GB-alan-medium')} onChange={(e) => put('voice.piper_voice', e.target.value)}>
                  <option value="en_GB-alan-medium">Alan — British male (recommended)</option>
                  <option value="en_GB-ryan-high">Ryan — British male, high quality</option>
                  <option value="en_GB-jenny_dioco-medium">Jenny — British female</option>
                </select>
              </Field>
              <Field label="Urdu voice">
                <select value={g('voice.urdu_voice', 'ur_PK-fasih-medium')} onChange={(e) => put('voice.urdu_voice', e.target.value)}>
                  <option value="ur_PK-fasih-medium">Fasih — Urdu (recommended)</option>
                  <option value="ur_PK-aegis_female-medium">Aegis — Urdu female</option>
                </select>
              </Field>
              <button type="button" className="btn" disabled={sttBusy} onClick={async () => {
                setSttBusy(true);
                try {
                  await api.putConfig({ voice: { piper_voice: g('voice.piper_voice', 'en_GB-alan-medium') } });
                  toast('info', 'Downloading British voice…');
                  const r: any = await api.downloadPiper(g('voice.piper_voice', 'en_GB-alan-medium'));
                  if (r?.success) { toast('success', 'Human voice ready — JARVIS will use it now'); set({ voiceStatus: await api.voiceStatus() }); }
                  else toast('error', `Voice download failed: ${r?.reason || 'unknown'}`);
                } catch (e: any) { toast('error', `Voice download failed: ${errMsg(e)}`); }
                finally { setSttBusy(false); }
              }}>{sttBusy ? 'Downloading…' : 'Download British voice'}</button>
              <button type="button" className="btn" disabled={sttBusy} onClick={async () => {
                setSttBusy(true);
                try {
                  await api.putConfig({ voice: { urdu_voice: g('voice.urdu_voice', 'ur_PK-fasih-medium') } });
                  toast('info', 'Urdu voice download ho rahi hai (~65MB, offline chalegi)…');
                  const r: any = await api.downloadPiper(g('voice.urdu_voice', 'ur_PK-fasih-medium'));
                  if (r?.success) { toast('success', 'Urdu voice ready — "urdu mein baat karo" bolein'); set({ voiceStatus: await api.voiceStatus() }); }
                  else toast('error', `Urdu voice download failed: ${r?.reason || 'unknown'}`);
                } catch (e: any) { toast('error', `Urdu voice download failed: ${errMsg(e)}`); }
                finally { setSttBusy(false); }
              }}>{sttBusy ? 'Downloading…' : 'Download Urdu voice'}</button>
              <p className="status-line">Urdu voice: <b>{voiceStatus?.piper
                ? `${voiceStatus.piper.urdu_voice || 'ur_PK-fasih-medium'} — ${voiceStatus.piper.urdu_downloaded ? 'ready (offline)' : 'not downloaded'}`
                : 'unknown'}</b></p>
              <p className="hint">Until downloaded, replies use the Windows voice. Urdu script replies Urdu voice mein, Roman Urdu/English British voice mein boli jati hain.</p>
              <Toggle label="Wake word enabled" value={g('voice.wake_word_enabled', true)} onChange={(v: boolean) => put('voice.wake_word_enabled', v)} />
              <Field label="Wake word"><input value={g('voice.wake_word', 'Jarvis')} onChange={(e) => put('voice.wake_word', e.target.value)} /></Field>
              <Toggle label="Text-to-speech replies" value={g('voice.tts_enabled', true)} onChange={(v: boolean) => put('voice.tts_enabled', v)} />
              <Field label={`Speech rate (${g('voice.rate', 1.02)})`}><input type="range" min={0.6} max={1.6} step={0.02} value={g('voice.rate', 1.02)} onChange={(e) => put('voice.rate', Number(e.target.value))} /></Field>
              <Field label={`Speech pitch (${g('voice.pitch', 0.9)})`}><input type="range" min={0.5} max={1.5} step={0.05} value={g('voice.pitch', 0.9)} onChange={(e) => put('voice.pitch', Number(e.target.value))} /></Field>
            </>}
            {section === 'camera' && <>
              <p className="status-line">Vision service: <b>{visionStatus ? JSON.stringify(visionStatus).slice(0, 140) : 'unknown (backend offline?)'}</b></p>
              <Toggle label="Camera enabled" value={g('camera.enabled', true)} onChange={(v: boolean) => put('camera.enabled', v)} />
              <Toggle label="Hand-gesture control" value={g('camera.gestures_enabled', false)} onChange={(v: boolean) => put('camera.gestures_enabled', v)} />
              <Field label="Gesture sensitivity"><input type="range" min={0.1} max={1} step={0.05} value={g('camera.gesture_sensitivity', 0.6)} onChange={(e) => put('camera.gesture_sensitivity', Number(e.target.value))} /></Field>
            </>}
            {section === 'appearance' && <>
              <Field label="Interface mode">
                <div className="theme-switch big" role="group" aria-label="Interface mode">
                  <button className={g('appearance.theme_mode', 'jarvis') !== 'crimson' ? 'active cyan' : ''}
                    onClick={() => { put('appearance.theme_mode', 'jarvis'); setThemeMode('jarvis'); }}>JARVIS · cyan</button>
                  <button className={g('appearance.theme_mode', 'jarvis') === 'crimson' ? 'active crimson' : ''}
                    onClick={() => { put('appearance.theme_mode', 'crimson'); setThemeMode('crimson'); }}>CRIMSON · red</button>
                </div>
                <small>Or say “activate crimson mode” / “jarvis mode”. Saved automatically.</small>
              </Field>
              <Toggle label="Earth hologram behind the core" value={g('appearance.show_earth', false)}
                onChange={(v: boolean) => { put('appearance.show_earth', v); useStore.getState().set({ showEarth: v }); }} />
              <Toggle label="Scanline overlay" value={g('appearance.scanlines', true)} onChange={(v: boolean) => { put('appearance.scanlines', v); document.body.classList.toggle('no-scanlines', !v); }} />
              <Toggle label="Animations" value={g('appearance.animations', true)} onChange={(v: boolean) => { put('appearance.animations', v); document.body.classList.toggle('no-anim', !v); }} />
              <Field label="Accent colour"><input type="color" value={g('appearance.accent', '#00f0ff')} onChange={(e) => { put('appearance.accent', e.target.value); document.documentElement.style.setProperty('--cyan', e.target.value); }} /></Field>
            </>}
            {section === 'privacy' && <>
              <Toggle label="⚡ Full control — let JARVIS do everything I say" value={g('privacy.full_control', false)}
                onChange={(v: boolean) => {
                  put('privacy.full_control', v);
                  put('privacy.desktop_automation', v);
                  put('privacy.camera_permission', v);
                  put('privacy.microphone_permission', v);
                  put('camera.enabled', v);
                }} />
              <p className="hint"><b>Policy:</b> normal tasks are done immediately without asking.
                <b> Confidential/sensitive actions ALWAYS ask first</b> — passwords, OTPs,
                banking/payment, personal documents, sending emails/messages, deleting,
                sharing files or screen externally — even with Full control on.
                JARVIS never enters passwords or payment details.</p>
              <Toggle label="👁 Screen Watch — JARVIS watches my screen (local-only)" value={g('screen.watch_enabled', false)}
                onChange={async (v: boolean) => {
                  put('screen.watch_enabled', v);
                  try { await api.screenWatch(v); toast('info', v ? 'Screen Watch ON — local only, indicator shown at top' : 'Screen Watch OFF'); }
                  catch (e: any) { toast('error', `Screen Watch failed: ${errMsg(e)}`); }
                }} />
              <Field label="Screen check interval">
                <select value={g('screen.watch_interval_seconds', 30)} onChange={(e) => put('screen.watch_interval_seconds', Number(e.target.value))}>
                  <option value={15}>Every 15 seconds</option>
                  <option value={30}>Every 30 seconds</option>
                  <option value={60}>Every 60 seconds</option>
                </select>
              </Field>
              <p className="hint">Screenshots stay on this machine, are analysed locally and deleted.
                Ask anytime: "what's on my screen", "read this screen", "what does this error say".
                For best screen reading download the vision model in Settings, AI.</p>
              <Toggle label="Desktop automation (open/close apps, media keys)" value={g('privacy.desktop_automation', false)} onChange={(v: boolean) => put('privacy.desktop_automation', v)} />
              <Toggle label="Camera permission (hand tracking)" value={g('privacy.camera_permission', false)} onChange={(v: boolean) => put('privacy.camera_permission', v)} />
              <Toggle label="Microphone permission (voice)" value={g('privacy.microphone_permission', false)} onChange={(v: boolean) => put('privacy.microphone_permission', v)} />
              <Toggle label="Telemetry stays on this machine" value={g('privacy.telemetry_local_only', true)} onChange={(v: boolean) => put('privacy.telemetry_local_only', v)} />
              <Toggle label="Share anonymous diagnostics" value={g('privacy.share_diagnostics', false)} onChange={(v: boolean) => put('privacy.share_diagnostics', v)} />
              <p className="hint">JARVIS runs on this machine. Weather lookups are the only routine outbound request.</p>
            </>}
            {section === 'security' && <>
              <h3>🔒 PIN lock</h3>
              <p className="hint">JARVIS khulne par PIN mangega. "Lock jarvis" bolne se bhi
                lock ho jayega. PIN bhool jayein to JARVIS data folder mein
                config.json se "security" section delete karein (recovery).</p>
              <Field label="New PIN (4-12 digits)">
                <input type="password" inputMode="numeric" placeholder="••••"
                  onChange={(e) => { (window as any).__jarvisPin = e.target.value; }} />
              </Field>
              <button className="btn" onClick={async () => {
                try { const r: any = await api.setPin((window as any).__jarvisPin || '');
                  toast(r?.success ? 'success' : 'error', r?.success ? 'PIN set ho gaya' : (r?.reason || 'PIN fail'));
                } catch (e: any) { toast('error', errMsg(e)); }
              }}>Set / change PIN</button>
              <button className="btn" onClick={async () => {
                try { const r: any = await api.removePin((window as any).__jarvisPin || '');
                  toast(r?.success ? 'success' : 'error', r?.success ? 'PIN remove ho gaya' : (r?.reason || 'PIN ghalat'));
                } catch (e: any) { toast('error', errMsg(e)); }
              }}>Remove PIN (current PIN likhein)</button>
              <Toggle label="Lock on start" value={g('security.lock_on_start', true)}
                onChange={(v: boolean) => put('security.lock_on_start', v)} />
              <Field label="Idle lock (minutes, 0 = off)">
                <input type="number" min={0} max={240} value={g('security.idle_lock_minutes', 0)}
                  onChange={(e) => put('security.idle_lock_minutes', Number(e.target.value))} />
              </Field>
              <h3>🎤 Voice authorization (sirf aap + walid sahab)</h3>
              <p className="hint">Har shakhs 3 short jumlay record kare. Aawaz profile sirf
                is PC par rehta hai, kabhi upload nahi hota. Yeh ghar ke doosre
                logon/TV ko rokne ke liye hai — bank-grade biometrics nahi.</p>
              <Toggle label="Sirf enrolled aawazein command dein" value={g('security.voice_auth_enabled', false)}
                onChange={(v: boolean) => put('security.voice_auth_enabled', v)} />
              <Field label={`Speaker threshold (${g('security.speaker_threshold', 0.72)})`}>
                <input type="range" min={0.5} max={0.95} step={0.01}
                  value={g('security.speaker_threshold', 0.72)}
                  onChange={(e) => put('security.speaker_threshold', Number(e.target.value))} />
              </Field>
              {['Adnan', 'Father'].map((name) => (
                <button key={name} className="btn" onClick={async () => {
                  try {
                    toast('info', `${name}: 3 second bolein — "Jarvis, meri aawaz pehchano"`);
                    await startMicAnalyser();
                    beginPcmCapture();
                    await new Promise((r) => setTimeout(r, 3000));
                    const blob = endPcmCapture();
                    stopMicAnalyser();
                    if (!blob) { toast('error', 'Recording fail'); return; }
                    const r: any = await api.enrollVoice(name, blob);
                    toast(r?.success ? 'success' : 'error',
                      r?.success ? `${name} sample ${r.samples}/3 save` : (r?.reason || 'Enroll fail'));
                  } catch (e: any) { stopMicAnalyser(); toast('error', errMsg(e)); }
                }}>🎙️ Record {name} voice sample (3s)</button>
              ))}
              <button className="btn" onClick={async () => {
                try {
                  toast('info', 'Test: 3 second bolein');
                  await startMicAnalyser(); beginPcmCapture();
                  await new Promise((r) => setTimeout(r, 3000));
                  const blob = endPcmCapture(); stopMicAnalyser();
                  if (!blob) return;
                  const r: any = await api.verifyVoice(blob);
                  toast(r?.matched ? 'success' : 'error',
                    r?.matched ? `Pehchan: ${r.name} (score ${r.score})`
                               : `Unknown voice (score ${r?.score ?? 0})`);
                } catch (e: any) { stopMicAnalyser(); toast('error', errMsg(e)); }
              }}>Test voice pehchan</button>
              <h3>🔇 Background noise</h3>
              <Toggle label="Noise suppression (TV/doosri aawazein ignore)" value={g('voice_noise.noise_suppression', true)}
                onChange={(v: boolean) => put('voice_noise.noise_suppression', v)} />
              <Field label={`Mic sensitivity (${g('voice_noise.mic_sensitivity', 0.5)}) — kam = zyada noise ignore`}>
                <input type="range" min={0} max={1} step={0.05}
                  value={g('voice_noise.mic_sensitivity', 0.5)}
                  onChange={(e) => put('voice_noise.mic_sensitivity', Number(e.target.value))} />
              </Field>
              <button className="btn" onClick={async () => {
                try {
                  await startMicAnalyser();
                  let peak = 0;
                  const iv = setInterval(() => { peak = Math.max(peak, micLevel()); }, 50);
                  await new Promise((r) => setTimeout(r, 3000));
                  clearInterval(iv); stopMicAnalyser();
                  toast('info', `Noise level peak ${peak.toFixed(2)} — ` +
                    (peak > 0.15 ? 'shor zyada hai, sensitivity kam karein'
                                 : 'theek hai'));
                } catch (e: any) { stopMicAnalyser(); toast('error', errMsg(e)); }
              }}>Noise test (3s, khamosh rahein)</button>
            </>}
            {section === 'advanced' && <>
              <Field label="Backend port (set by Electron at launch)"><input disabled value={useStore.getState().backendPort} /></Field>
              <Toggle label="Desktop automation permission" value={g('privacy.desktop_automation', false)} onChange={(v: boolean) => put('privacy.desktop_automation', v)} />
              <Toggle label="Debug logging" value={g('advanced.debug', false)} onChange={(v: boolean) => put('advanced.debug', v)} />
              <div className="diag-head">
                <h3>Diagnostics</h3>
                <button className="btn" disabled={diagBusy} onClick={runDiag}>
                  {diagBusy ? <Loader2 size={14} className="spin" /> : <Wrench size={14} />} Run diagnostics
                </button>
              </div>
              {diag === null && <p className="hint">Checks backend, Ollama, voice, vision and system services.</p>}
              {diag?.length === 0 && <p className="hint">No checks returned — is the backend running?</p>}
              <ul className="diag-list">
                {diag?.map((c: any, i: number) => (
                  <li key={i} className={c.ok ? 'ok' : 'bad'}>
                    {c.ok ? <CheckCircle2 size={15} /> : <AlertTriangle size={15} />}
                    <span><b>{c.name}</b>{c.detail ? ` — ${c.detail}` : ''}</span>
                  </li>
                ))}
              </ul>
            </>}
          </div>
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={() => set({ settingsOpen: false })}>Cancel</button>
          <button className="btn primary" disabled={saving} onClick={save}>{saving ? 'Saving…' : 'Save settings'}</button>
        </div>
      </div>
    </div>
  );
}

const APPS = [
  ['Chrome', Globe], ['VS Code', Code2], ['Notepad', FileText], ['File Explorer', FolderOpen],
  ['Calculator', Calculator], ['Terminal', Terminal], ['Spotify', Music], ['Settings', MonitorCog],
] as const;
const QUICK = ['/note', '/weather', '/camera', '/listen', '/vitals', '/memory', '/reminder', '/timer', '/settings', '/help'];

export function CommandDrawer() {
  const open = useStore((s) => s.drawerOpen);
  const set = useStore((s) => s.set);
  const [closeApp, setCloseApp] = useState('');
  if (!open) return null;
  const run = (cmd: string) => { set({ drawerOpen: false }); sendCommand(cmd); };
  return (
    <div className="drawer panel">
      <div className="modal-head">
        <h2><Zap size={16} /> Command Center</h2>
        <button className="icon-btn" onClick={() => set({ drawerOpen: false })}><X size={16} /></button>
      </div>
      <h3><AppWindow size={14} /> Launch app</h3>
      <div className="drawer-grid">
        {APPS.map(([name, Icon]) => (
          <button key={name} className="drawer-btn" onClick={() => run(`open ${name}`)}><Icon size={18} />{name}</button>
        ))}
      </div>
      <h3><Zap size={14} /> Quick commands</h3>
      <div className="chip-row">
        {QUICK.map((q) => (
          <button key={q} className="chip" onClick={() => {
            if (q === '/camera') { set({ drawerOpen: false }); document.getElementById('hand-panel')?.scrollIntoView({ behavior: 'smooth' }); sendCommand('/camera'); }
            else if (q === '/listen') { set({ drawerOpen: false }); toggleListening(); }
            else run(q);
          }}>{q}</button>
        ))}
      </div>
      <h3><Music size={14} /> Media</h3>
      <div className="chip-row">
        <button className="chip" onClick={() => run('previous track')}><SkipBack size={14} /> Prev</button>
        <button className="chip" onClick={() => run('play pause')}><Play size={14} /><Pause size={14} /> Play/Pause</button>
        <button className="chip" onClick={() => run('next track')}><SkipForward size={14} /> Next</button>
        <button className="chip" onClick={() => run('volume up')}><Volume2 size={14} /> Vol +</button>
        <button className="chip" onClick={() => run('volume down')}><Volume2 size={14} /> Vol −</button>
        <button className="chip" onClick={() => run('mute')}><VolumeX size={14} /> Mute</button>
      </div>
      <h3><Trash2 size={14} /> Close app (asks first)</h3>
      <form className="inline-form" onSubmit={(e) => { e.preventDefault(); if (closeApp.trim()) run(`close ${closeApp.trim()}`); }}>
        <input value={closeApp} onChange={(e) => setCloseApp(e.target.value)} placeholder="App name, e.g. Chrome" />
        <button className="btn danger" type="submit">Close app</button>
      </form>
    </div>
  );
}

export function ConfirmDialog() {
  const pending = useStore((s) => s.pendingConfirm);
  const set = useStore((s) => s.set);
  if (!pending) return null;
  return (
    <div className="overlay">
      <div className="modal panel confirm-modal">
        <h2><AlertTriangle size={17} /> Confirm</h2>
        <p>{pending.prompt}</p>
        <p className="hint">Command: <code>{pending.text}</code></p>
        <div className="modal-foot">
          <button className="btn ghost" onClick={() => { set({ pendingConfirm: null }); useStore.getState().addLog('info', `Cancelled: ${pending.text}`); }}>Cancel</button>
          <button className="btn danger" onClick={() => sendCommand(pending.text, true)}>Yes, do it</button>
        </div>
      </div>
    </div>
  );
}

export function SetupWizard({ status, onDone }: { status: any; onDone: () => void }) {
  const toast = useStore((s) => s.toast);
  const downloads = useStore((s) => s.downloads);
  const [automation, setAutomation] = useState(true);
  const [busy, setBusy] = useState('');
  const hw = status?.hardware || status?.system || {};
  const ollama = status?.ollama || {};
  const model = status?.default_model || status?.model || status?.recommended_model || ollama?.model || 'qwen2.5:3b-instruct';
  const dl = Object.values(downloads)[0] as any;

  const download = async () => {
    setBusy('download');
    try {
      await api.downloadModel(model);
      toast('success', `Model download started: ${model}`);
    } catch {
      try { await sendCommand(`/download-model ${model}`); }
      catch (e: any) { toast('error', `Model download could not start: ${errMsg(e)}`); }
    } finally { setBusy(''); }
  };
  const finish = async () => {
    setBusy('finish');
    try {
      if (automation) {
        const cfg: any = await api.getConfig().catch(() => ({}));
        await api.putConfig({ ...cfg, privacy: { ...(cfg.privacy || {}), desktop_automation: true } });
      }
      await api.setupComplete({ desktop_automation: automation, full_control: automation, model });
      toast('success', 'Setup complete — welcome aboard.');
      onDone();
    } catch (e: any) { toast('error', `Could not finish setup: ${errMsg(e)}`); }
    finally { setBusy(''); }
  };
  const rows: Array<[string, any]> = [
    ['CPU', hw.cpu || hw.cpu_name || (hw.cpu_count ? `${hw.cpu_count} cores` : undefined)],
    ['RAM', hw.ram_total_gb ? `${hw.ram_total_gb} GB` : hw.ram_gb ? `${hw.ram_gb} GB` : hw.ram],
    ['GPU', hw.gpu], ['OS', hw.os || hw.platform], ['Disk free', hw.disk_free_gb ? `${hw.disk_free_gb} GB` : undefined],
  ];
  return (
    <div className="overlay">
      <div className="modal panel wizard-modal">
        <div className="modal-head"><h2>Welcome to J.A.R.V.I.S.</h2><span className="badge">first-run setup</span></div>
        <p className="hint">A quick check of this machine, then you're in. Everything runs locally.</p>
        <h3>Hardware</h3>
        <ul className="kv-list">
          {rows.filter(([, v]) => v !== undefined && v !== null).map(([k, v]) => <li key={k}><span>{k}</span><b>{String(v)}</b></li>)}
          {!rows.some(([, v]) => v) && <li><span>Hardware</span><b>not reported by backend</b></li>}
        </ul>
        <h3>Local AI (Ollama)</h3>
        <p className="status-line">
          Status: <b className={ollama.running || status?.ollama_running || status?.ollama_present ? 'ok' : 'bad'}>
            {ollama.running || status?.ollama_running || status?.ollama_present ? 'running' : 'not detected'}</b> · Model: <b>{model}</b>
          {(ollama.model_installed || status?.model_installed || status?.model_present) ? ' · installed' : ' · not installed yet'}
        </p>
        {dl && <div className="seg-bar"><div className="seg-fill" style={{ width: `${Math.min(100, dl.percent || 0)}%` }} /></div>}
        {dl && <p className="hint">Downloading {dl.name || model}: {Math.round(dl.percent || 0)}%</p>}
        {!(ollama.running || status?.ollama_running || status?.ollama_present) && (
          <button className="btn primary" disabled={busy === 'install'} onClick={async () => {
            setBusy('install');
            try { await api.installOllama(); toast('info', 'Downloading Ollama installer — confirm the installer window when it appears, then download the model.'); }
            catch (e: any) { toast('error', `Ollama install failed to start: ${errMsg(e)}`); }
            finally { setBusy(''); }
          }}>{busy === 'install' ? <Loader2 size={14} className="spin" /> : <Download size={14} />} Install Ollama (one click)</button>
        )}
        <button className="btn" disabled={busy === 'download'} onClick={download}>
          {busy === 'download' ? <Loader2 size={14} className="spin" /> : <Download size={14} />} Download model ({model})
        </button>
        {status?.slow_model && !status?.fast_model_installed && (
          <button className="btn primary" disabled={busy === 'fast'} onClick={async () => {
            setBusy('fast');
            try {
              await api.downloadModel(status.fast_model || 'qwen2.5:3b-instruct');
              toast('success', 'Fast model downloading — JARVIS switches automatically when ready.');
            } catch (e: any) { toast('error', `Download failed: ${errMsg(e)}`); }
            finally { setBusy(''); }
          }}><Zap size={14} /> Switch to fast model ({status.fast_model || 'qwen2.5:3b-instruct'}, 1.9GB) — recommended</button>
        )}
        <h3>Permissions</h3>
        <Toggle label="⚡ Full control — let JARVIS do everything I say" value={automation} onChange={setAutomation} />
        <p className="hint">Enables desktop automation, microphone, camera, email, WhatsApp and calls in one switch
          (Settings → Privacy). JARVIS still asks first only for destructive or irreversible actions:
          shutdown/restart, sending an email, closing an app, deleting a memory.</p>
        <div className="modal-foot">
          <button className="btn ghost" onClick={async () => {
            try { await api.setupComplete({}); } catch { /* still close */ }
            onDone();
          }}>Skip for now</button>
          <button className="btn primary" disabled={busy === 'finish'} onClick={finish}>
            {busy === 'finish' ? 'Finishing…' : 'Finish setup'}
          </button>
        </div>
      </div>
    </div>
  );
}
