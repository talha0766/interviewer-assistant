"""Would the typed code run? A quick look without running it (Python only): a syntax error, or a name used that is
never defined (`score` for `scores`, `threshold` with the argument named `thresehold`). The grade, the summary,
the notes and the scorecard all see the result, so the report doesn't call broken code "clean"."""
import ast
import builtins
import difflib
import re

_BUILTINS = set(dir(builtins)) | {"__name__", "__file__"}


def language(q):
    m = re.match(r"\s*Coding problem \(([^)]+)\)", (q or {}).get("question") or "")
    return m.group(1).strip().lower() if m else ""


def problems(code, lang="python"):
    """-> short sentences, [] when nothing is found (or it isn't Python)."""
    if not code or (lang and lang not in ("python", "python3", "py")):
        return []
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return [f"a syntax error on line {e.lineno}: {e.msg}"]
    defined = set(_BUILTINS)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            a = node.args
            for arg in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg]:
                if arg:
                    defined.add(arg.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            defined.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for al in node.names:
                defined.add((al.asname or al.name).split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            defined.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            defined.update(node.names)
        elif isinstance(node, ast.arg):
            defined.add(node.arg)
        elif isinstance(node, ast.MatchAs) and node.name:
            defined.add(node.name)
    out, seen = [], set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in defined and node.id not in seen:
            seen.add(node.id)
            near = difflib.get_close_matches(node.id, sorted(defined - _BUILTINS), n=1, cutoff=0.7)
            out.append(f"`{node.id}` is used on line {node.lineno} but never defined"
                       + (f" (`{near[0]}` was meant?)" if near else "") + ", so it would stop with a NameError")
    return out[:4]


def note(probs):
    """-> one line for prompts and reports ("" when the code looks runnable)."""
    return ("the code as typed would not run: " + "; ".join(probs)) if probs else ""
