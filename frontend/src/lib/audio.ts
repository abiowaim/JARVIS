// Shared Web Audio analyser + PCM capture singleton.
// Real source: microphone stream while listening. A rolling pre-roll ring
// buffer keeps the last ~600ms of audio so the first word ("Jarvis") is
// not clipped by VAD trigger latency (v2.0.5). Utterances are captured as
// raw PCM and encoded to 16kHz mono WAV for the backend faster-whisper
// service — no MediaRecorder codec variance.
let ctx: AudioContext | null = null;
let analyser: AnalyserNode | null = null;
let micStream: MediaStream | null = null;
let micSource: MediaStreamAudioSourceNode | null = null;
let processor: ScriptProcessorNode | null = null;

const RING_MS = 600;
let ring: Float32Array[] = [];
let ringSamples = 0;
let capturing = false;
let captureChunks: Float32Array[] = [];

export function getAnalyser(): AnalyserNode | null { return analyser; }
export function hasRealAudio(): boolean { return !!analyser && !!micStream; }

export async function startMicAnalyser(deviceId?: string): Promise<MediaStream> {
  stopMicAnalyser();
  micStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
      channelCount: 1,
      sampleRate: { ideal: 16000 },
    },
  });
  ctx = ctx || new AudioContext();
  if (ctx.state === 'suspended') await ctx.resume();
  analyser = ctx.createAnalyser();
  analyser.fftSize = 512;
  analyser.smoothingTimeConstant = 0.78;
  micSource = ctx.createMediaStreamSource(micStream);
  micSource.connect(analyser); // analyser only — never routed to speakers (no feedback)
  // PCM tap for pre-roll + utterance capture. ScriptProcessor is deprecated
  // but universally supported in Electron; output is silence (gain 0 path
  // via connecting to destination is required for it to run in Chromium).
  processor = ctx.createScriptProcessor(4096, 1, 1);
  processor.onaudioprocess = (ev) => {
    const input = ev.inputBuffer.getChannelData(0);
    const copy = new Float32Array(input);
    ring.push(copy);
    ringSamples += copy.length;
    const maxRing = Math.floor((ctx!.sampleRate * RING_MS) / 1000);
    while (ringSamples > maxRing && ring.length > 1) {
      ringSamples -= ring[0].length;
      ring.shift();
    }
    if (capturing) captureChunks.push(copy);
  };
  micSource.connect(processor);
  const mute = ctx.createGain();
  mute.gain.value = 0;
  processor.connect(mute);
  mute.connect(ctx.destination);
  return micStream;
}

export function stopMicAnalyser() {
  try { processor?.disconnect(); } catch { /* noop */ }
  try { micSource?.disconnect(); } catch { /* noop */ }
  micStream?.getTracks().forEach((t) => t.stop());
  micStream = null; micSource = null; analyser = null; processor = null;
  ring = []; ringSamples = 0; capturing = false; captureChunks = [];
}

/** Start capturing an utterance, seeded with the pre-roll ring buffer so
 *  speech that began before the VAD trigger is included. */
export function beginPcmCapture() {
  captureChunks = ring.slice();
  capturing = true;
}

export function cancelPcmCapture() {
  capturing = false;
  captureChunks = [];
}

/** Stop capturing and return a 16kHz mono WAV blob (null if empty). */
export function endPcmCapture(): Blob | null {
  capturing = false;
  const chunks = captureChunks;
  captureChunks = [];
  if (!ctx || !chunks.length) return null;
  const total = chunks.reduce((n, c) => n + c.length, 0);
  if (!total) return null;
  const pcm = new Float32Array(total);
  let offset = 0;
  for (const c of chunks) { pcm.set(c, offset); offset += c.length; }
  return encodeWav16k(pcm, ctx.sampleRate);
}

function encodeWav16k(pcm: Float32Array, srcRate: number): Blob {
  const dstRate = 16000;
  const ratio = srcRate / dstRate;
  const outLen = Math.floor(pcm.length / ratio);
  const buffer = new ArrayBuffer(44 + outLen * 2);
  const view = new DataView(buffer);
  const writeStr = (off: number, s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
  };
  writeStr(0, 'RIFF'); view.setUint32(4, 36 + outLen * 2, true);
  writeStr(8, 'WAVE'); writeStr(12, 'fmt ');
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, dstRate, true); view.setUint32(28, dstRate * 2, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  writeStr(36, 'data'); view.setUint32(40, outLen * 2, true);
  for (let i = 0; i < outLen; i++) {
    // Average the source window (simple anti-aliasing) then clamp.
    const start = Math.floor(i * ratio);
    const end = Math.min(pcm.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = start; j < end; j++) sum += pcm[j];
    const sample = Math.max(-1, Math.min(1, sum / Math.max(1, end - start)));
    view.setInt16(44 + i * 2, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
  }
  return new Blob([buffer], { type: 'audio/wav' });
}

export function micLevel(): number {
  if (!analyser) return 0;
  const data = new Uint8Array(analyser.frequencyBinCount);
  analyser.getByteFrequencyData(data);
  let sum = 0; for (const v of data) sum += v;
  return Math.min(1, sum / data.length / 110);
}
