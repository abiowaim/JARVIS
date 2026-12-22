// Shared Web Audio analyser singleton.
// Real source: microphone stream while listening. When no real source is
// active the visualizer falls back to a simulated level derived from the
// TTS speaking state (labelled honestly here and in Earth.tsx) — it never
// pretends to be measured audio.
let ctx: AudioContext | null = null;
let analyser: AnalyserNode | null = null;
let micStream: MediaStream | null = null;
let micSource: MediaStreamAudioSourceNode | null = null;

export function getAnalyser(): AnalyserNode | null { return analyser; }
export function hasRealAudio(): boolean { return !!analyser && !!micStream; }

export async function startMicAnalyser(deviceId?: string): Promise<MediaStream> {
  stopMicAnalyser();
  micStream = await navigator.mediaDevices.getUserMedia({
    audio: deviceId ? { deviceId: { exact: deviceId } } : true,
  });
  ctx = ctx || new AudioContext();
  if (ctx.state === 'suspended') await ctx.resume();
  analyser = ctx.createAnalyser();
  analyser.fftSize = 512;
  analyser.smoothingTimeConstant = 0.78;
  micSource = ctx.createMediaStreamSource(micStream);
  micSource.connect(analyser); // analyser only — never routed to speakers (no feedback)
  return micStream;
}
export function stopMicAnalyser() {
  try { micSource?.disconnect(); } catch { /* noop */ }
  micStream?.getTracks().forEach((t) => t.stop());
  micStream = null; micSource = null; analyser = null;
}
export function micLevel(): number {
  if (!analyser) return 0;
  const data = new Uint8Array(analyser.frequencyBinCount);
  analyser.getByteFrequencyData(data);
  let sum = 0; for (const v of data) sum += v;
  return Math.min(1, sum / data.length / 110);
}
