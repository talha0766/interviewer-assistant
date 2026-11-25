// Phone (and person) detector: YOLOX-Tiny (Megvii, Apache-2.0, trained on COCO) run in this browser with
// ONNX Runtime Web. Files are served from /mp/ like MediaPipe's (server/services/integrity_files.py); no video
// leaves the page.
//
// It answers in MediaPipe ObjectDetector's shape, so face.js can use either one:
//   const det = await yoloxDetector({ device: "webgpu" | "wasm", scoreThreshold: 0.1 });
//   (await det.detectForVideo(img)).detections   // [{categories: [{categoryName, score}], boundingBox: {originX, originY, width, height}}]
//   det.delegate                                 // "WebGPU" or "CPU"
//
// Why YOLOX: on the candidates' own pictures, MediaPipe's EfficientDet scored headphone ear cups and hands near the
// face as phones (36-60%), while YOLOX-Tiny gave those 2-25% and a real phone in the hand 62%.

const MP = "/mp";
const SIZE = 416;                                    // the model's input: 416 x 416, letterboxed, top-left
const NUM = 85;                                      // per anchor: x, y, w, h, objectness, 80 COCO classes
const CLASSES = { 0: "person", 67: "cell phone" };   // the only two face.js asks about
const IOU = 0.45;

let ortP = null;
function runtime() {
  ortP ||= import(`${MP}/ort.webgpu.min.mjs`).then((ort) => {
    ort.env.wasm.wasmPaths = `${MP}/`;
    // threads need a cross-origin-isolated page; otherwise one thread (still fine at 2 checks a second)
    ort.env.wasm.numThreads = self.crossOriginIsolated ? Math.min(4, navigator.hardwareConcurrency || 2) : 1;
    return ort;
  });
  ortP.catch(() => { ortP = null; });
  return ortP;
}

// The anchor grid for strides 8, 16, 32: the model's raw output is offsets from these (YOLOX's demo_postprocess).
const GRID = (() => {
  const gx = [], gy = [], st = [];
  for (const s of [8, 16, 32]) {
    const n = SIZE / s;
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) { gx.push(x); gy.push(y); st.push(s); }
  }
  return { gx, gy, st, count: st.length };
})();

function iou(a, b) {
  const w = Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x));
  const h = Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));
  const i = w * h;
  return i / Math.max(1e-6, a.w * a.h + b.w * b.h - i);
}

function nms(boxes) {                                // per class, best first
  boxes.sort((a, b) => b.score - a.score);
  const keep = [];
  for (const b of boxes) if (!keep.some((k) => k.cls === b.cls && iou(k, b) > IOU)) keep.push(b);
  return keep;
}

const GPU_SLOW_MS = 400;   // a "GPU" this slow is a software one (no real graphics card): the CPU is faster

export async function yoloxDetector({ device = "webgpu", scoreThreshold = 0.1 } = {}) {
  const ort = await runtime();
  let gpu = device === "webgpu" && "gpu" in navigator;
  const open = (eps) => ort.InferenceSession.create(`${MP}/yolox_tiny.onnx`, { executionProviders: eps, graphOptimizationLevel: "all" });
  let session = await open(gpu ? ["webgpu", "wasm"] : ["wasm"]);
  if (gpu) {                                         // time a second run on an empty picture (the first compiles shaders)
    const blank = new ort.Tensor("float32", new Float32Array(3 * SIZE * SIZE).fill(114), [1, 3, SIZE, SIZE]);
    const run = () => session.run({ [session.inputNames[0]]: blank });
    await run();
    const t0 = performance.now(); await run();
    if (performance.now() - t0 > GPU_SLOW_MS) { session.release?.(); session = await open(["wasm"]); gpu = false; }
  }
  const canvas = document.createElement("canvas"); canvas.width = canvas.height = SIZE;
  const g = canvas.getContext("2d", { willReadFrequently: true });
  const input = new Float32Array(3 * SIZE * SIZE), plane = SIZE * SIZE;

  async function detectForVideo(img) {
    const w0 = img.videoWidth || img.width, h0 = img.videoHeight || img.height;
    if (!w0 || !h0) return { detections: [] };
    const r = Math.min(SIZE / w0, SIZE / h0);
    g.fillStyle = "rgb(114,114,114)"; g.fillRect(0, 0, SIZE, SIZE);   // YOLOX's padding colour
    g.drawImage(img, 0, 0, Math.round(w0 * r), Math.round(h0 * r));
    const px = g.getImageData(0, 0, SIZE, SIZE).data;
    for (let i = 0, j = 0; j < plane; i += 4, j++) {                  // HWC RGBA 0-255 -> CHW BGR 0-255 (as trained, cv2)
      input[j] = px[i + 2]; input[plane + j] = px[i + 1]; input[2 * plane + j] = px[i];
    }
    const feeds = { [session.inputNames[0]]: new ort.Tensor("float32", input, [1, 3, SIZE, SIZE]) };
    const out = (await session.run(feeds))[session.outputNames[0]];
    const d = out.data;
    const boxes = [];
    for (let a = 0; a < GRID.count; a++) {
      const o = a * NUM, obj = d[o + 4];
      if (obj < scoreThreshold) continue;
      for (const k in CLASSES) {
        const score = obj * d[o + 5 + +k];
        if (score < scoreThreshold) continue;
        const s = GRID.st[a], cx = (d[o] + GRID.gx[a]) * s, cy = (d[o + 1] + GRID.gy[a]) * s;
        const w = Math.exp(d[o + 2]) * s, h = Math.exp(d[o + 3]) * s;
        boxes.push({ cls: k, score, x: (cx - w / 2) / r, y: (cy - h / 2) / r, w: w / r, h: h / r });
      }
    }
    out.dispose?.();
    return {
      detections: nms(boxes).map((b) => ({
        categories: [{ categoryName: CLASSES[b.cls], score: b.score }],
        boundingBox: { originX: Math.max(0, b.x), originY: Math.max(0, b.y), width: b.w, height: b.h },
      })),
    };
  }

  return { detectForVideo, delegate: gpu ? "WebGPU" : "CPU", close: () => session.release?.() };
}
