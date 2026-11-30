"""The claims tracker's call: the candidate's checkable claims (resume and interview), each with whether the
interviews so far back it up."""
import json

from .client import call, context
from .prompts import EVIDENCE_RULE
from .schemas import IDS, STR

KINDS = ["metric", "ownership", "scope", "skill", "credential", "timeline"]
STATUSES = ["supported", "vague", "contradicted", "unchecked"]
CLAIMS = {
    "type": "object",
    "properties": {"claims": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "claim": STR,
            "source": {"type": "string", "enum": ["resume", "interview", "both"]},
            "kind": {"type": "string", "enum": KINDS},
            "status": {"type": "string", "enum": STATUSES},
            "evidence": STR,
            "evidence_ids": IDS,
            "check_next": STR,
        },
        "required": ["claim", "source", "kind", "status", "evidence", "evidence_ids", "check_next"],
    }}},
    "required": ["claims"],
}


def claims(session, transcript, earlier=()):
    """-> [{claim, source, kind, status, evidence, evidence_ids, check_next}].
    earlier = claims tracked in earlier interviews with this candidate ([{claim, status, evidence}])."""
    prompt = (
        f"{context(session)}\n"
        + (f"CLAIMS TRACKED IN EARLIER INTERVIEWS WITH THIS CANDIDATE (status then):\n"
           f"{json.dumps(list(earlier)[:30], ensure_ascii=False)}\n\n" if earlier else "")
        + f"TRANSCRIPT OF THIS INTERVIEW:\n{transcript or '(nothing said yet)'}\n\n"
        "Track the candidate's CLAIMS: concrete, checkable statements about what they did or know, from the resume "
        "and from what they said in the interview. List the 6-15 that matter most for this role, most important first: "
        "numbers they give (\"cut latency 40%\", \"10M users\"), what they personally did versus the team "
        "(ownership), size and scope (\"led 5 engineers\", \"the whole pipeline\"), depth in a key skill or tool, "
        "credentials, and dates or durations. Not generic statements (\"I'm a team player\"), and one claim once "
        "(merge the resume's and the interview's version of the same claim: source both).\n"
        "status, from THIS interview's transcript (and the earlier interviews' statuses):\n"
        "- supported: they were asked about it, or brought it up, and gave concrete detail that holds together "
        "(how it worked, their own part, numbers and how they were measured, trade-offs).\n"
        "- vague: it came up but stayed general, evasive or second-hand; or they gave a polished overview with no "
        "detail when asked for one.\n"
        "- contradicted: something they said conflicts with it (the resume, another answer, or an earlier "
        "interview): say exactly what conflicts with what. Not understanding a question, not answering it or "
        "skipping it is not a contradiction (that's vague, or unchecked if it never got answered).\n"
        "- unchecked: it hasn't come up yet.\n"
        "A claim supported in an earlier interview stays supported unless this one contradicts it; one left "
        "unchecked or vague there and still not checked here stays so. evidence = one sentence on what they said "
        "about it (or why it's unchecked). check_next = for anything not supported, one question for the next "
        "interviewer to check it, phrased to be asked aloud and built from their own words; empty if supported."
        + EVIDENCE_RULE
    )
    out = call(prompt, CLAIMS)["claims"]
    return [c for c in out if (c.get("claim") or "").strip()][:20]