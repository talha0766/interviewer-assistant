"""Prints the mock interview conversation in the terminal as it happens:
    [mock 3] Interviewer: Can you describe a challenging problem you faced...
    [mock 3] Candidate:   Yes, what would you like to know?"""
import sys
import textwrap

_COLOR = sys.stdout.isatty()
_C = {"Interviewer": "\033[36m", "Candidate": "\033[32m", "typed": "\033[33m"}   # cyan, green, yellow


def line(sid, who, text, typed=False):
    text = (text or "").strip()
    if not text:
        return
    label = f"{who}:".ljust(13)
    head = f"[mock {sid}] {label}"
    if typed or "\n" in text:            # code or other typed text: keep its lines, indented
        body = textwrap.indent(text, " " * len(head))
        out = f"{head}(typed)\n{body}"
        color = _C["typed"]
    else:
        out = head + " ".join(text.split())
        color = _C.get(who, "")
    print(f"{color}{out}\033[0m" if _COLOR and color else out, flush=True)
