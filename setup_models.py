"""Downloads the model files the app doesn't keep in git. Run once after `pip install -r requirements.txt`:

    python setup_models.py            # Kokoro voice (about 350 MB) + camera-check files (about 30 MB)
    python setup_models.py --small    # smaller Kokoro model (about 140 MB): a little slower, same voices
    python setup_models.py --dir PATH # put the Kokoro files somewhere else (then set KOKORO_MODELS_DIR=PATH in .env)

- Kokoro (github.com/thewh1teagle/kokoro-onnx, release model-files-v1.1, Apache-2.0): the 3D interviewers' voice,
  made on this computer, with exact lip sync. Without it they use a Gemini voice.
- MediaPipe (face tracking + phone detection for the camera checks): the app also downloads these by itself the
  first time it needs them; getting them now means the first interview doesn't wait.

Files already there (same size) are skipped, so it's safe to run again. Downloads go to a .part file first, so a
broken download never leaves a half file where the app would pick it up.
"""
import argparse
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1"


def _models_dir():
    """KOKORO_MODELS_DIR from .env if it's set there, else ./models."""
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.strip().startswith("KOKORO_MODELS_DIR="):
                v = line.split("=", 1)[1].strip().strip("'\"")
                if v:
                    p = Path(v).expanduser()
                    return p if p.is_absolute() else ROOT / p
    return ROOT / "models"


def _size(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30) as r:
            return int(r.headers.get("Content-Length") or 0)
    except Exception:
        return 0


def fetch(url, dest: Path):
    """Download url to dest, with a progress line. -> True if the file is there afterwards."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    total = _size(url)
    if dest.exists() and (not total or dest.stat().st_size == total):
        print(f"  ✓ {dest.name} (already there)")
        return True
    part = dest.with_name(dest.name + ".part")
    try:
        with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or total or 0)
            done = 0
            while chunk := r.read(1 << 20):
                f.write(chunk)
                done += len(chunk)
                if total:
                    sys.stdout.write(f"\r  ↓ {dest.name}: {done * 100 // total:3d}%  ({done >> 20} of {total >> 20} MB)")
                else:
                    sys.stdout.write(f"\r  ↓ {dest.name}: {done >> 20} MB")
                sys.stdout.flush()
        part.replace(dest)
        print(f"\r  ✓ {dest.name} ({dest.stat().st_size >> 20} MB)" + " " * 30)
        return True
    except Exception as e:
        print(f"\n  ✗ {dest.name}: {e}")
        part.unlink(missing_ok=True)
        return False


def main():
    ap = argparse.ArgumentParser(description="Download the Kokoro voice and camera-check model files.")
    ap.add_argument("--small", action="store_true", help="smaller Kokoro model (int8, about 115 MB instead of 325 MB)")
    ap.add_argument("--dir", help="folder for the Kokoro files (default: KOKORO_MODELS_DIR from .env, else ./models)")
    ap.add_argument("--no-camera", action="store_true", help="skip the camera-check (MediaPipe) files")
    a = ap.parse_args()

    ok = True
    kdir = Path(a.dir).expanduser() if a.dir else _models_dir()
    model = "kokoro-v1.0.int8.onnx" if a.small else "kokoro-v1.0.onnx"
    print(f"Kokoro voice → {kdir}")
    for name in (model, "voices-v1.0.bin"):
        ok &= fetch(f"{KOKORO}/{name}", kdir / name)
    if a.dir and kdir.resolve() != (ROOT / "models").resolve():
        print(f"  (add KOKORO_MODELS_DIR={kdir} to .env so the app finds them)")

    if not a.no_camera:
        try:
            sys.path.insert(0, str(ROOT))
            os.environ.setdefault("GEMINI_API_KEY", "unused-here")     # config only reads it; nothing is called
            from server.services.integrity import MP_DIR, MP_FILES, MP_VERSION
            print(f"Camera checks (MediaPipe) → {MP_DIR / MP_VERSION}")
            for name, url in MP_FILES.items():
                ok &= fetch(url, MP_DIR / MP_VERSION / name)
        except ImportError as e:
            print(f"Camera checks: skipped ({e}). Run `pip install -r requirements.txt` first, or let the app "
                  "download them on first use.")

    print("\nDone. Start the app with: python app.py" if ok else
          "\nSome downloads failed (see above). Run this again to retry; finished files are kept.")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
