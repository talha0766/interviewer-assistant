"""Downloads: the transcript (txt, md, srt, vtt, docx) and the structured summary (md, docx)."""
import io

from .. import db
from . import timing

TRANSCRIPT_TYPES = {
    "txt": "text/plain; charset=utf-8", "md": "text/markdown; charset=utf-8",
    "srt": "application/x-subrip; charset=utf-8", "vtt": "text/vtt; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
SUMMARY_TYPES = {k: TRANSCRIPT_TYPES[k] for k in ("md", "docx")}


def _clock(t, sep=","):
    ms = int(round((t or 0) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def _mmss(t):
    t = int(t or 0)
    return f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60:02d}:{t % 60:02d}"


def _cues(segs):
    """(start, end, segment) with an end time for subtitles: until the next line, or how long it takes to say."""
    out = []
    for i, s in enumerate(segs):
        start = s["t_start"] or 0
        said = max(1.5, len(s["text"].split()) / timing.WORDS_PER_SEC)
        nxt = segs[i + 1]["t_start"] if i + 1 < len(segs) else None
        end = start + said if nxt is None or nxt <= start else min(nxt, start + said)
        out.append((start, max(end, start + 0.5), s))
    return out


def _title(s):
    return f"Interview: {s['candidate_name']}" + (f", {s['role_title']}" if s.get("role_title") else "") + \
        (f" at {s['company']}" if s.get("company") else "")


def transcript(sid, fmt):
    """-> (bytes, filename). fmt in TRANSCRIPT_TYPES."""
    s, segs = db.get_session(sid), db.get_segments(sid)
    name = f"transcript_{(s['candidate_name'] or 'candidate').replace(' ', '_')}.{fmt}"
    if fmt == "txt":
        body = _title(s) + "\n\n" + "\n".join(f"[{_mmss(x['t_start'])}] {x['speaker']}: {x['text']}" for x in segs)
    elif fmt == "md":
        body = f"# {_title(s)}\n\n" + "\n\n".join(f"**{x['speaker']}** `{_mmss(x['t_start'])}`  \n{x['text']}" for x in segs)
    elif fmt == "srt":
        body = "\n".join(f"{i}\n{_clock(a)} --> {_clock(b)}\n{x['speaker']}: {x['text']}\n"
                         for i, (a, b, x) in enumerate(_cues(segs), 1))
    elif fmt == "vtt":
        body = "WEBVTT\n\n" + "\n".join(f"{_clock(a, '.')} --> {_clock(b, '.')}\n<v {x['speaker']}>{x['text']}\n"
                                         for a, b, x in _cues(segs))
    elif fmt == "docx":
        return _transcript_docx(s, segs), name
    else:
        raise ValueError(f"format must be one of {list(TRANSCRIPT_TYPES)}")
    return body.encode("utf-8"), name


def _transcript_docx(s, segs):
    from docx import Document
    from docx.shared import Pt, RGBColor
    doc = Document()
    doc.add_heading(_title(s), 1)
    for x in segs:
        p = doc.add_paragraph()
        t = p.add_run(f"{_mmss(x['t_start'])}  ")
        t.font.size, t.font.color.rgb = Pt(8), RGBColor(0x88, 0x88, 0x88)
        p.add_run(f"{x['speaker']}: ").bold = True
        p.add_run(x["text"])
    return _save(doc)


def _save(doc):
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- summary
def _qline(text, n=160):
    """A question as one short line: a coding problem's whole statement (with its examples) broke the list."""
    first = next((x.strip() for x in str(text or "").splitlines() if x.strip()), "")
    return first if len(first) <= n else first[:n].rsplit(" ", 1)[0] + "…"


def summary_markdown(sid, level=2):
    """The structured summary as Markdown (also used inside the full report). '' if there is none yet."""
    sm = db.get_artifact(sid, "summary")
    if not sm:
        return ""
    h = "#" * level
    L = [f"{h} Summary", sm["overview"], "", f"**Candidate:** {sm['background']}", "",
         f"**Recommendation:** {sm['recommendation']} - {sm['rationale']}", "", f"{h}# Questions and answers"]
    for i, q in enumerate(sm["questions"], 1):
        L += [f"{i}. **{_qline(q['question'])}** ({q['score']}/5, {q['verdict'].replace('_', ' ')})  ", f"   {q['answer_summary']}"]
    for title, key in (("Strengths", "strengths"), ("Concerns", "concerns")):
        L += ["", f"{h}# {title}"] + ([f"- **{p['point']}** - {p['evidence']}" for p in sm[key]] or ["None noted."])
    for title, key in (("Open questions", "open_questions"), ("Focus for the next round", "next_round_focus")):
        L += ["", f"{h}# {title}"] + [f"- {x}" for x in sm[key]]
    if sm.get("progress"):
        L += ["", f"{h}# Compared with earlier interviews", sm["progress"]]
    return "\n".join(L)


def summary(sid, fmt):
    """-> (bytes, filename) or None if no summary has been written."""
    s, sm = db.get_session(sid), db.get_artifact(sid, "summary")
    if not sm:
        return None
    name = f"summary_{(s['candidate_name'] or 'candidate').replace(' ', '_')}.{fmt}"
    if fmt == "md":
        return (f"# {_title(s)}\n\n" + summary_markdown(sid)).encode("utf-8"), name
    from docx import Document
    doc = Document()
    doc.add_heading(_title(s), 1)
    doc.add_paragraph(sm["overview"])
    p = doc.add_paragraph(); p.add_run("Candidate: ").bold = True; p.add_run(sm["background"])
    p = doc.add_paragraph(); p.add_run(f"Recommendation: {sm['recommendation']}. ").bold = True; p.add_run(sm["rationale"])
    doc.add_heading("Questions and answers", 2)
    for q in sm["questions"]:
        p = doc.add_paragraph(style="List Number")
        p.add_run(_qline(q["question"], 400)).bold = True
        p.add_run(f"  ({q['score']}/5, {q['verdict'].replace('_', ' ')})\n{q['answer_summary']}")
    for title, key in (("Strengths", "strengths"), ("Concerns", "concerns")):
        doc.add_heading(title, 2)
        for x in sm[key]:
            p = doc.add_paragraph(style="List Bullet"); p.add_run(x["point"]).bold = True; p.add_run(f" - {x['evidence']}")
    for title, key in (("Open questions", "open_questions"), ("Focus for the next round", "next_round_focus")):
        doc.add_heading(title, 2)
        for x in sm[key]:
            doc.add_paragraph(x, style="List Bullet")
    return _save(doc), name
