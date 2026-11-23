"""
See-through, always-on-top overlay window for an interview.

    python app.py                 # in one terminal
    python overlay.py 3           # in another (3 = interview id, shown as #3 in the app)

Drag it by the top bar; the ◐ slider sets how see-through it is. True transparency works on macOS and
Linux; on Windows the window is opaque but still stays on top.
Note: it is a normal window, so it WILL appear if you share your entire screen. Share only the call tab or a single window.
"""
import os
import sys

import webview  # pip install pywebview


class Api:
    def close(self):
        webview.windows[0].destroy()


def main():
    sid = sys.argv[1] if len(sys.argv) > 1 else "1"
    port = os.getenv("PORT", "5050")
    screen = webview.screens[0] if webview.screens else None
    w, h = 380, 640
    x = (screen.width - w - 24) if screen else None  # park it at the right edge
    webview.create_window(
        "Interview overlay", f"http://localhost:{port}/overlay/{sid}", js_api=Api(),
        width=w, height=h, x=x, y=80, on_top=True, frameless=True, transparent=True,
        easy_drag=False, resizable=True, min_size=(300, 300),
    )
    webview.start()


if __name__ == "__main__":
    main()
