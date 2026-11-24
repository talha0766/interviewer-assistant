"""The mock interviewer's turn step: is a reply really an answer, or a clarifying question, a request to repeat,
"let me think", "I don't know"...? Gemini judges it in the same call that transcribes and grades the reply
(ai.hear_and_grade); obvious phrases are matched by fixed rules on top, so they can't be misjudged.
Prints one line per reply to the console."""
import re

# (kind, pattern). Order matters: the first match wins ("I don't know what you mean" is a clarification).
RULES = [
    ("unclear", r"^\W*(um+|uh+|er+|hmm+|mm+|ah+|oh)\W*$"),                       # only a filler sound
    ("ack", r"^\W*(yes|yeah|yep|sure|okay|ok|alright|all right|right|got it|ready|i'?m ready|thank you|thanks|"
            r"sounds good|of course|definitely|absolutely|go ahead|cool)\W*(,?\W*(sure|okay|ok|thanks|yes))?\W*$"),
    ("meta", r"^\W*(hello|hi|hey)\W*\??\W*$"),                                    # "hello?" after silence
    ("clarify", r"\b(rephrase|put it (another|a different) way|say it differently|explain the question|not sure what you'?re asking"
                r"|what do you mean)\b"),
    ("repeat", r"\b(repeat|say (that|it|the question) again|pardon|come again|didn'?t (catch|hear)|missed (that|the question))\b"),
    ("clarify", r"(what (would|do) you (like|want) (to know|me to|to hear)|what (do )?you mean|what exactly|which (one|part|project)"
                r"|do you mean|could you clarify|can you clarify|clarify|more specific|how (much|detailed|long)"
                r"|should i (talk|focus|start|explain|describe)|are you asking|is it okay if|can i assume|can the input"
                r"|what kind of|in what sense)"),
    ("think", r"\b(let me think|give me a (second|sec|moment|minute)|one (second|sec|moment)|need a (second|moment|minute)"
              r"|thinking about it|let me see|hold on|just a (sec|second|moment)|wait a (sec|second|moment))\b"),
    ("meta", r"\b(can you hear me|hear me|my (audio|mic|microphone|internet|connection)|you('re| are) (breaking|frozen|cutting)"
             r"|lagging|is this working)\b"),
    ("skip", r"\b(skip|pass on (this|that)|come back to (it|this|that)|next question|move on)\b|^\W*(i'?ll )?pass\W*$"),
    ("check", r"\b(does that answer|is that (enough|okay|ok|alright|what you (wanted|were looking for))|should i (go on|continue|go deeper|elaborate))\b"),
    ("dont_know", r"^\W*(sorry,? )?(i )?(really |honestly )?(don'?t|do not) know\b|^\W*no idea\b|^\W*(i'?m )?not sure\W*$"
                  r"|^\W*i (have|had) no (idea|clue)\b"
                  r"|\b(don'?t|do not) (think i )?(have|know) (an|the|any) answer\b|\bcan'?t answer (that|this|it)\b"
                  r"|\b(don'?t|do not) think i (can|could) answer\b|\bno answer (to|for) (that|this)\b"),
]
MAX_RULE_WORDS = 25

# replies for when Gemini isn't asked (or fails)
CANNED = {
    "ack": "Great, go ahead.",
    "think": "Sure, take your time.",
    "meta": "Yes, I can hear you fine.",
    "skip": "Sure, let's move on.",
    "unclear": "Sorry, I didn't quite catch that. Could you say that again?",
    "dont_know": "No problem. How would you go about finding out, or where would you start?",
    "clarify": "Sure. I'm looking for one specific example: what the situation was, what you did, and how it turned out.",
    "clarify_coding": "Good question. Make a reasonable assumption, say it out loud, and go with it.",
    "check": "Thanks, that helps. Is there anything you'd like to add?",
    "unfinished": "Mm-hm, go on.",
}

CODE_HINT = re.compile(r"[(){}\[\]=;:<>]|\bdef\b|\breturn\b|\bfor\b.*\bin\b|\n")
QUESTIONY = ("?", "repeat", "pardon", "again", "think", "moment", "second", "hear me", "know", "mean", "skip",
             "come back", "sure", "ready", "go ahead", "clarify", "assume")


def looks_like_code(text: str) -> bool:
    return bool(CODE_HINT.search(text or ""))


def worth_checking(text: str) -> bool:
    """Only short replies (or short-ish ones that ask something) get checked, so normal answers aren't slowed down."""
    words, low = len(text.split()), text.lower()
    return 0 < words <= 25 or (words <= 60 and any(k in low for k in QUESTIONY))


def by_rule(text: str):
    if len(text.split()) > MAX_RULE_WORDS:
        return None
    low = text.lower()
    for kind, pat in RULES:
        if re.search(pat, low):
            return kind
    return None


FIXED = ("repeat", "think", "meta", "skip", "ack", "unclear")   # the rule alone decides the reply


def decide(q, text, judged=None):
    """The fixed rules on top of Gemini's judgment from the one-call path (hear_and_grade), without another call.
    judged = {kind, reply} from Gemini, or None (typed-only text: rules only). -> {kind, reply, source}."""
    rule = by_rule(text) if worth_checking(text) else None
    kind, reply, source = (judged or {}).get("kind") or "answer", ((judged or {}).get("reply") or "").strip(), "gemini"
    if rule in FIXED:
        reply = ("Sure. " + (q.get("spoken") or q.get("question") or "")) if rule == "repeat" else CANNED[rule]
        kind, source = rule, "rule"
    elif rule and kind != rule:
        source = f"rule ({rule}), gemini said {kind}"
        reply = reply if kind in ("clarify", "dont_know", "check") else ""
        kind = rule
    elif not judged:
        source = "typed"
    if kind == "skip":
        reply = CANNED["skip"]
    if kind != "answer" and not reply:
        key = "clarify_coding" if kind == "clarify" and q.get("coding") else kind
        reply = CANNED.get(key, CANNED["unclear"])
    if kind == "answer":
        reply = ""
    print(f"[turn] {kind:<9} via {source}: {text[:80]!r}", flush=True)
    return {"kind": kind, "reply": reply, "source": source}
