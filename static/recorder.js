// Records the microphone and returns a 16 kHz mono WAV, the format Sarvam prefers.
import { stayAwake } from "./common.js";

const RATE = 16000;
export const MAX_SECONDS = 135;
// Fetched when the page opens, so that somebody can still be recorded if the connection is gone by then.
const TAP = "/static/recorder-worklet.js";
const early = fetch(TAP).then((r) => r.blob()).then((code) => URL.createObjectURL(code)).catch(() => TAP);

export async function startRecording({ onLevel, onTime, onLimit }) {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  const context = new AudioContext(), rest = stayAwake();
  const close = () => {
    stream.getTracks().forEach((t) => t.stop());
    context.close();
    rest();
  };
  const chunks = [];
  let length = 0, stopped = false;
  try {
    await context.audioWorklet.addModule(await early).catch(() => context.audioWorklet.addModule(TAP));
    await context.resume();
  } catch (error) {
    close();
    throw error;
  }
  const tap = new AudioWorkletNode(context, "tap");
  const silent = new GainNode(context, { gain: 0 });
  context.createMediaStreamSource(stream).connect(tap).connect(silent).connect(context.destination);
  tap.port.onmessage = ({ data }) => {
    if (stopped) return;
    chunks.push(data);
    length += data.length;
    let sum = 0;
    for (const s of data) sum += s * s;
    onLevel?.(Math.min(1, Math.sqrt(sum / data.length) * 6));
    const seconds = length / context.sampleRate;
    onTime?.(seconds);
    if (seconds >= MAX_SECONDS) { stopped = true; onLimit?.(); }
  };

  return {
    cancel() { stopped = true; close(); },
    async stop() {
      stopped = true;
      const rate = context.sampleRate;
      close();
      const samples = new Float32Array(length);
      let at = 0;
      for (const c of chunks) { samples.set(c, at); at += c.length; }
      // The number goes with it, so that a recording which has to be sent twice is still kept only once.
      return { blob: wav(await resample(samples, rate)), seconds: length / rate, number: crypto.randomUUID() };
    },
  };
}

async function resample(samples, rate) {
  if (!samples.length || rate === RATE) return samples;
  const offline = new OfflineAudioContext(1, Math.ceil(samples.length * RATE / rate), RATE);
  const buffer = offline.createBuffer(1, samples.length, rate);
  buffer.copyToChannel(samples, 0);
  const source = offline.createBufferSource();
  source.buffer = buffer;
  source.connect(offline.destination);
  source.start();
  return (await offline.startRendering()).getChannelData(0);
}

function wav(samples) {
  const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const text = (at, s) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  text(0, "RIFF"); view.setUint32(4, 36 + samples.length * 2, true); text(8, "WAVEfmt ");
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, RATE, true); view.setUint32(28, RATE * 2, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  text(36, "data"); view.setUint32(40, samples.length * 2, true);
  samples.forEach((s, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, s)) * 32767, true));
  return new Blob([view], { type: "audio/wav" });
}
