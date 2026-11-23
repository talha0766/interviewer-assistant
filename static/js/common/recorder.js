// Mic-level helpers shared by the workspace recorder and the mock interview's listener.

// Root-mean-square loudness of an AnalyserNode's current buffer (0 = silence, ~0.3 = loud speech).
export function rms(analyser, buf) {
  analyser.getFloatTimeDomainData(buf);
  return Math.sqrt(buf.reduce((a, v) => a + v * v, 0) / buf.length);
}

export const OPUS = "audio/webm;codecs=opus";

// Records a stream in self-contained ~chunkSec files (stop/restart MediaRecorder) so every chunk can be decoded
// on its own. Chunks with fewer than 3 loud quarter-seconds are dropped to save API calls.
//   new ChunkRecorder(stream, source, { chunkSec, silence, clock: () => seconds, onChunk(blob, source, offset) })
export class ChunkRecorder {
  constructor(stream, source, { chunkSec = 15, silence = 0.012, clock, onChunk }) {
    Object.assign(this, { stream, source, chunkSec, silence, clock, onChunk, running: false });
    this.ctx = new AudioContext();
    this.analyser = this.ctx.createAnalyser(); this.analyser.fftSize = 1024;
    this.ctx.createMediaStreamSource(stream).connect(this.analyser);
    this.buf = new Float32Array(this.analyser.fftSize);
  }
  start() { this.running = true; this.next(); }
  stop() { this.running = false; this.rec?.state === "recording" && this.rec.stop(); clearInterval(this.meter); this.ctx.close(); }
  next() {
    if (!this.running) return;
    const parts = [], startedAt = this.clock(); let loud = 0;
    this.rec = new MediaRecorder(this.stream, { mimeType: OPUS });
    this.rec.ondataavailable = (e) => e.data.size && parts.push(e.data);
    clearInterval(this.meter);
    this.meter = setInterval(() => { if (rms(this.analyser, this.buf) > this.silence) loud++; }, 250);
    this.rec.onstop = () => {
      if (loud >= 3) this.onChunk(new Blob(parts, { type: "audio/webm" }), this.source, startedAt);
      this.next();
    };
    this.rec.start();
    setTimeout(() => this.rec.state === "recording" && this.rec.stop(), this.chunkSec * 1000);
  }
}
