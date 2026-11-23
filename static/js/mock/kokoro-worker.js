// Kokoro TTS running locally in the browser (Apache-2.0, 82M params), off the main thread so the
// avatar keeps animating while speech is generated. Uses the GPU (WebGPU) when the browser has it,
// otherwise the CPU (WASM). The model downloads from Hugging Face on first use, then the browser caches it
// (GPU: ~320 MB fp32, CPU: ~90 MB q8).
//   main -> worker: {id, text, voice}       worker -> main: {type: progress|ready|audio|error, ...}
import { KokoroTTS } from "https://cdn.jsdelivr.net/npm/kokoro-js@1.2.1/dist/kokoro.web.js";

const MODEL = "onnx-community/Kokoro-82M-v1.0-ONNX";
const progress_callback = (p) => p.status === "progress" && self.postMessage({ type: "progress", file: p.file, progress: p.progress });
let tts = null;

async function load() {
  const adapter = self.navigator?.gpu ? await navigator.gpu.requestAdapter().catch(() => null) : null;
  if (adapter) {
    try { return { m: await KokoroTTS.from_pretrained(MODEL, { dtype: "fp32", device: "webgpu", progress_callback }), device: "webgpu" }; }
    catch (e) { console.warn("Kokoro WebGPU failed, using CPU:", e); }
  }
  return { m: await KokoroTTS.from_pretrained(MODEL, { dtype: "q8", device: "wasm", progress_callback }), device: "wasm" };
}

const ready = load().then(({ m, device }) => { tts = m; self.postMessage({ type: "ready", device }); });
ready.catch((e) => self.postMessage({ type: "error", id: null, error: "model load failed: " + (e?.message || e) }));

let chain = ready;  // one generation at a time, in the order requested
self.onmessage = ({ data: { id, text, voice } }) => {
  chain = chain.catch(() => {}).then(async () => {
    try {
      if (!tts) throw new Error("Kokoro model not loaded");
      const audio = await tts.generate(text, { voice });
      const buf = await (await audio.toBlob()).arrayBuffer();  // WAV
      self.postMessage({ type: "audio", id, buf }, [buf]);
    } catch (e) {
      self.postMessage({ type: "error", id, error: String(e?.message || e) });
    }
  });
};
