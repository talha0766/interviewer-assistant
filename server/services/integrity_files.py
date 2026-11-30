"""Integrity checks: the MediaPipe files the face check runs on in the browser (downloaded once, then served from
models/mediapipe/)."""
import threading
from pathlib import Path

import requests

from .. import config

MP_VERSION = "1.2.3"
_NPM = f"https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@{MP_VERSION}"
_ORT = "https://cdn.jsdelivr.net/npm/onnxruntime-web@1.31.1/dist"
MP_FILES = {
    "vision_bundle.mjs": f"{_NPM}/vision_bundle.mjs",
    "vision_wasm_internal.js": f"{_NPM}/wasm/vision_wasm_internal.js",
    "vision_wasm_internal.wasm": f"{_NPM}/wasm/vision_wasm_internal.wasm",
    "face_landmarker.task":
        "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
    "efficientdet_lite2.tflite":
        "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite2/float16/latest/efficientdet_lite2.tflite",
    "efficientdet_lite0.tflite":
        "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float16/1/efficientdet_lite0.tflite",
    # the phone check: YOLOX-Tiny (Megvii, Apache-2.0) on ONNX Runtime Web (MIT), see static/js/integrity/yolox.js
    "yolox_tiny.onnx": "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_tiny.onnx",
    "ort.webgpu.min.mjs": f"{_ORT}/ort.webgpu.min.mjs",
    "ort-wasm-simd-threaded.asyncify.mjs": f"{_ORT}/ort-wasm-simd-threaded.asyncify.mjs",
    "ort-wasm-simd-threaded.asyncify.wasm": f"{_ORT}/ort-wasm-simd-threaded.asyncify.wasm",
}
MP_DIR = config.ROOT / "models" / "mediapipe"
_dl_lock = threading.Lock()


def mp_file(name) -> Path:
    """Local path of a MediaPipe / YOLOX file, downloading it the first time (about 80 MB in all)."""
    if name not in MP_FILES:
        raise LookupError(name)
    path = MP_DIR / MP_VERSION / name
    with _dl_lock:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            print(f"[integrity] downloading {name} (first time only)…", flush=True)
            r = requests.get(MP_FILES[name], timeout=300)
            r.raise_for_status()
            tmp = path.with_suffix(path.suffix + ".part")
            tmp.write_bytes(r.content)
            tmp.replace(path)
    return path


def warm():
    """Download the camera checks' files in the background (at start-up, and when a camera link is made), so the
    first interview doesn't wait for them. Files already there are skipped; a failure is retried on first use."""
    def run():
        for n in MP_FILES:
            if (MP_DIR / MP_VERSION / n).exists():
                continue
            try:
                mp_file(n)
            except Exception as e:
                print(f"[integrity] couldn't download {n}: {e}", flush=True)
    threading.Thread(target=run, daemon=True).start()