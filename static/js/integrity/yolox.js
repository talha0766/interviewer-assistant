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

  // One pass over the part (sx, sy, sw, sh) of the picture -> boxes in the whole picture's pixels.
  async function pass(img, sx, sy, sw, sh) {
    const r = Math.min(SIZE / sw, SIZE / sh);
    g.fillStyle = "rgb(114,114,114)"; g.fillRect(0, 0, SIZE, SIZE);   // YOLOX's padding colour
    g.drawImage(img, sx, sy, sw, sh, 0, 0, Math.round(sw * r), Math.round(sh * r));
    const px = g.getImageData(0, 0, SIZE, SIZE).data;
    for (let i = 0, j = 0; j < plane; i += 4, j++) {                  // HWC RGBA 0-255 -> CHW BGR 0-255 (as trained, cv2)
      input[j] = px[i + 2]; input[plane + j] = px[i + 1]; input[2 * plane + j] = px[i];
    }
    const feeds = { [session.inputNames[0]]: new ort.Tensor("float32", input, [1, 3, SIZE, SIZE]) };
    const out = (await session.run(feeds))[session.outputNames[0]];
    const d = out.data, boxes = [];
    for (let a = 0; a < GRID.count; a++) {
      const o = a * NUM, obj = d[o + 4];
      if (obj < scoreThreshold) continue;
      for (const k in CLASSES) {
        const score = obj * d[o + 5 + +k];
        if (score < scoreThreshold) continue;
        const st = GRID.st[a], cx = (d[o] + GRID.gx[a]) * st, cy = (d[o + 1] + GRID.gy[a]) * st;
        const w = Math.exp(d[o + 2]) * st, h = Math.exp(d[o + 3]) * st;
        boxes.push({ cls: k, score, x: sx + (cx - w / 2) / r, y: sy + (cy - h / 2) / r, w: w / r, h: h / r });
      }
    }
    out.dispose?.();
    return boxes;
  }

  // focus = {x, y, w, h} in pixels (around the candidate's face, from face.js): closer looks at its two halves. In the
  // whole 640x480 picture a phone is only ~60 px across after shrinking to 416, and the back of a phone (a plain slab
  // with a camera bar) then scores 15%; seen closer it scores 60%. A phone held up is near the face, or in front of it.
  async function detectForVideo(img, ts, focus = null, { corners = true } = {}) {
    const w0 = img.videoWidth || img.width, h0 = img.videoHeight || img.height;
    if (!w0 || !h0) return { detections: [] };
    let boxes = await pass(img, 0, 0, w0, h0);
    if (focus) {
      const x = Math.max(0, Math.round(focus.x)), y = Math.max(0, Math.round(focus.y));
      const w = Math.min(w0 - x, Math.round(focus.w)), h = Math.min(h0 - y, Math.round(focus.h));
      if (w > 64 && h > 32) {                          // its left and right halves (overlapping): closer still
        const hw = Math.round(w * 0.6);
        for (const tx of [x, x + w - hw]) boxes = boxes.concat((await pass(img, tx, y, hw, h)).filter((b) => b.cls === "67"));
      }
    }
    if (corners) {                                     // the bottom corners, closer: a phone held low at the edge of
      const cw = Math.round(w0 * 0.5), ch = Math.round(h0 * 0.5);   // the picture (half out of view, side-on) scored
      for (const tx of [0, w0 - cw])                   // nothing in the whole picture and 20% seen closer (interview 2)
        boxes = boxes.concat((await pass(img, tx, h0 - ch, cw, ch)).filter((b) => b.cls === "67"));
    }
    return {
      detections: nms(boxes).map((b) => ({
        categories: [{ categoryName: CLASSES[b.cls], score: b.score }],
        boundingBox: { originX: Math.max(0, b.x), originY: Math.max(0, b.y), width: b.w, height: b.h },
      })),
    };
  }

  return { detectForVideo, delegate: gpu ? "WebGPU" : "CPU", close: () => session.release?.() };
}