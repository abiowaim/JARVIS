import { useEffect, useRef } from 'react';
import { useStore } from '../store/store';
import { micLevel } from '../lib/audio';

/**
 * The JARVIS AI core (v2.0.9 HUD): a canvas orb of rotating rings, orbiting
 * particles and a radial waveform that reacts to the assistant's state —
 * idle breathing, listening (mic-level rings), thinking (fast spin),
 * speaking (amplitude waveform), task execution, error flicker.
 * Original implementation; colours follow the active theme.
 */
export const STATE_LABEL: Record<string, string> = {
  idle: 'STANDBY', listening: 'LISTENING', thinking: 'THINKING',
  speaking: 'SPEAKING', task: 'EXECUTING TASK', error: 'ATTENTION',
};

export default function Core() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const aiState = useStore((s) => s.aiState);
  const listening = useStore((s) => s.listening);
  const agentTask = useStore((s) => s.agentTask);
  const theme = useStore((s) => s.theme);
  const stateRef = useRef({ aiState, listening, agentTask, theme });
  stateRef.current = { aiState, listening, agentTask, theme };
  const displayState = agentTask ? 'task' : aiState;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
      || document.body.classList.contains('no-anim');
    let raf = 0;
    let w = 0; let h = 0; let dpr = 1;
    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = rect.width; h = rect.height;
      canvas.width = Math.max(1, Math.round(w * dpr));
      canvas.height = Math.max(1, Math.round(h * dpr));
    };
    resize();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(resize) : null;
    ro?.observe(canvas);

    // Fixed particle field (deterministic so it never jumps between frames).
    const particles = Array.from({ length: 90 }, (_, i) => ({
      angle: (i * 137.508 * Math.PI) / 180,
      radius: 0.62 + ((i * 37) % 40) / 100,
      size: 0.8 + ((i * 13) % 10) / 6,
      speed: 0.25 + ((i * 7) % 10) / 22,
    }));
    let level = 0; // smoothed amplitude 0..1

    const draw = (now: number) => {
      const t = now / 1000;
      const { aiState: st, listening: lis, agentTask: task, theme: th } = stateRef.current;
      const state = task ? 'task' : st;
      const crimson = th === 'crimson';
      const main = state === 'error' ? '#FF4567' : crimson ? '#FF2A3C' : '#00F0FF';
      const deep = crimson ? '#8F0F1D' : '#0077FF';
      const accent = state === 'listening' || lis ? '#00FFCC' : main;

      // Amplitude target per state; listening uses the real mic level.
      let target = 0.14 + 0.08 * Math.sin(t * 1.6); // idle breathing
      if (state === 'listening' || lis) target = Math.max(0.22, Math.min(1, micLevel() * 1.5));
      else if (state === 'speaking') target = 0.45 + 0.35 * Math.abs(Math.sin(t * 7.3) * Math.sin(t * 2.9));
      else if (state === 'thinking') target = 0.4 + 0.22 * Math.sin(t * 5.2);
      else if (state === 'task') target = 0.55 + 0.25 * Math.sin(t * 3.4);
      else if (state === 'error') target = (Math.floor(t * 6) % 2 === 0) ? 0.75 : 0.2;
      level += (target - level) * 0.12;

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const cx = w / 2; const cy = h / 2;
      const R = Math.min(w, h) * 0.335;
      if (R < 20) { raf = requestAnimationFrame(draw); return; }
      const spin = reduced ? 0 : t * (state === 'thinking' ? 1.5 : state === 'task' ? 0.9 : 0.32);

      // Ambient glow
      const glow = ctx.createRadialGradient(cx, cy, R * 0.1, cx, cy, R * (1.7 + level * 0.5));
      glow.addColorStop(0, crimson ? `rgba(255,42,60,${0.20 + level * 0.22})` : `rgba(0,180,255,${0.18 + level * 0.22})`);
      glow.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, w, h);

      // Expanding pulse rings while listening / speaking
      if (!reduced && (state === 'listening' || lis || state === 'speaking')) {
        for (let i = 0; i < 3; i++) {
          const phase = ((t * 0.55 + i / 3) % 1);
          ctx.beginPath();
          ctx.arc(cx, cy, R * (0.78 + phase * 0.85), 0, Math.PI * 2);
          ctx.strokeStyle = accent;
          ctx.globalAlpha = (1 - phase) * (0.28 + level * 0.4);
          ctx.lineWidth = 1.6;
          ctx.stroke();
        }
        ctx.globalAlpha = 1;
      }

      // Segmented HUD rings (alternating direction / dash patterns)
      const ring = (radius: number, width: number, dash: number[], rot: number, color: string, alpha: number) => {
        ctx.beginPath();
        ctx.arc(cx, cy, radius, 0, Math.PI * 2);
        ctx.strokeStyle = color;
        ctx.globalAlpha = alpha;
        ctx.lineWidth = width;
        ctx.setLineDash(dash);
        ctx.lineDashOffset = rot;
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.globalAlpha = 1;
      };
      ring(R * 1.28, 1.2, [2, 9], spin * 18, deep, 0.75);
      ring(R * 1.14, 3.2, [R * 0.55, R * 0.16, R * 0.12, R * 0.16], -spin * 46, main, 0.95);
      ring(R * 0.98, 1.4, [3, 6], spin * 60, accent, 0.8);
      ring(R * (0.8 + level * 0.07), 2.4, [R * 0.34, R * 0.1], spin * 34, main, 0.9);

      // Tick marks around the outer ring
      ctx.strokeStyle = main;
      for (let i = 0; i < 60; i++) {
        const a = (i / 60) * Math.PI * 2 + spin * 0.12;
        const long = i % 5 === 0;
        const r1 = R * 1.34; const r2 = R * (long ? 1.44 : 1.39);
        ctx.globalAlpha = long ? 0.85 : 0.4;
        ctx.lineWidth = long ? 2 : 1;
        ctx.beginPath();
        ctx.moveTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1);
        ctx.lineTo(cx + Math.cos(a) * r2, cy + Math.sin(a) * r2);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;

      // Orbiting particles
      for (const p of particles) {
        const a = p.angle + spin * p.speed;
        const rr = R * p.radius * (1 + level * 0.1);
        ctx.beginPath();
        ctx.arc(cx + Math.cos(a) * rr, cy + Math.sin(a) * rr * 0.96, p.size, 0, Math.PI * 2);
        ctx.fillStyle = main;
        ctx.globalAlpha = 0.35 + level * 0.45;
        ctx.fill();
      }
      ctx.globalAlpha = 1;

      // Radial waveform (speaking / listening amplitude)
      const bars = 72;
      for (let i = 0; i < bars; i++) {
        const a = (i / bars) * Math.PI * 2;
        const wave = Math.abs(Math.sin(a * 3 + t * 4.2)) * 0.6
          + Math.abs(Math.sin(a * 7 - t * 6.1)) * 0.4;
        const len = R * (0.05 + level * 0.3 * wave);
        const r1 = R * 0.6;
        ctx.beginPath();
        ctx.moveTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1);
        ctx.lineTo(cx + Math.cos(a) * (r1 + len), cy + Math.sin(a) * (r1 + len));
        ctx.strokeStyle = accent;
        ctx.globalAlpha = 0.35 + level * 0.6;
        ctx.lineWidth = 2.4;
        ctx.lineCap = 'round';
        ctx.stroke();
      }
      ctx.globalAlpha = 1;

      // Inner orb
      const orbR = R * (0.42 + level * 0.09);
      const orb = ctx.createRadialGradient(cx - orbR * 0.35, cy - orbR * 0.4, orbR * 0.1, cx, cy, orbR);
      orb.addColorStop(0, '#FFFFFF');
      orb.addColorStop(0.28, main);
      orb.addColorStop(0.72, deep);
      orb.addColorStop(1, crimson ? 'rgba(40,2,8,0.92)' : 'rgba(2,18,36,0.92)');
      ctx.beginPath();
      ctx.arc(cx, cy, orbR, 0, Math.PI * 2);
      ctx.fillStyle = orb;
      ctx.shadowColor = main;
      ctx.shadowBlur = 34 + level * 46;
      ctx.fill();
      ctx.shadowBlur = 0;
      // Iris ring + core point (eye-like centre; crimson mode leans into it)
      ctx.beginPath();
      ctx.arc(cx, cy, orbR * 0.46, 0, Math.PI * 2);
      ctx.strokeStyle = crimson ? '#FFD7DB' : '#DFFBFF';
      ctx.globalAlpha = 0.85;
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.globalAlpha = 1;
      ctx.beginPath();
      ctx.arc(cx, cy, orbR * (0.13 + level * 0.05), 0, Math.PI * 2);
      ctx.fillStyle = '#FFFFFF';
      ctx.shadowColor = main;
      ctx.shadowBlur = 18;
      ctx.fill();
      ctx.shadowBlur = 0;

      if (!reduced) raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => { cancelAnimationFrame(raf); ro?.disconnect(); };
  }, []);

  return (
    <div className={`core-wrap state-${displayState}`} role="img"
      aria-label={`JARVIS core: ${STATE_LABEL[displayState] || displayState}`}>
      <canvas ref={canvasRef} className="core-canvas" />
      <div className="core-state">
        <span className="pulse-dot" />
        {theme === 'crimson' && displayState === 'idle' ? 'CRIMSON MODE' : STATE_LABEL[displayState] || 'STANDBY'}
      </div>
      {agentTask && <div className="core-task">{agentTask}</div>}
    </div>
  );
}
