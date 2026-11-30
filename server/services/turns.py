"""The mock interviewer's turn step: is a reply really an answer, or a clarifying question, a request to repeat,
"let me think", "I don't know"...? Gemini judges it in the same call that transcribes and grades the reply
(ai.hear_and_grade); obvious phrases are matched by fixed rules on top, so they can't be misjudged.
Prints one line per reply to the console."""
import difflib
import re

# (kind, pattern). Order matters: the first match wins ("I don't know what you mean" is a clarification).
RULES = [
    # "I don't understand (the question)": say it another way (once), not "let's move on" (it was moved on from).
    # First: "what do you mean, I don't understand" matched the plain clarify rule and got no rewording
    ("not_understood", r"\b(i )?(don'?t|do not|didn'?t|did not) (understand|get|follow)(\W*$|\W+(the|your|that|this|what|it|you)\b)"
                       r"|\bnot sure what you('re| are)? (mean|asking|looking for)\b"),
    # "I already answered that": their earlier reply on this question was the answer (decide(): graded, not asked again)
    ("answered", r"\b(i (already|just) (answered|said|told you|gave you|explained)|already (answered|gave you|told you|explained)"
                 r"|i'?ve (already )?answered|i answered (that|this|it|your question))\b"),
    # "wasn't this the first question?": the route checks it against the questions asked (a real repeat is dropped)
    ("asked_before", r"\b(already asked|asked (me )?(this|that|it) (already|before|earlier)|(wasn'?t|isn'?t) (this|that) the "
                     r"(first|same|last|previous) question|same question|you asked (me )?(this|that)( one)?( already| before| earlier)"
                     r"|didn'?t you (already )?ask (me )?(this|that))\b"),
    ("unclear", r"^\W*(um+|uh+|er+|hmm+|mm+|ah+|oh)\W*$"),                       # only a filler sound
    ("ack", r"^\W*(yes|yeah|yep|sure|okay|ok|alright|all right|right|got it|ready|i'?m ready|thank you|thanks|"
            r"sounds good|of course|definitely|absolutely|go ahead|cool)\W*(,?\W*(sure|okay|ok|thanks|yes))?\W*$"),
    ("meta", r"^\W*(hello|hi|hey)\W*\??\W*$"),                                    # "hello?" after silence
    # "so, yeah" on its own: thinking aloud (or writing something down), not an answer to grade or a mumble to redo
    # "I guess that's it": they're done (it got "go on" twice)
    ("done", r"^\W*(i guess,?\s*|so,?\s*|yeah,?\s*|and,?\s*)?(that'?s (it|all|about it|everything)|i'?m (done|finished)|that'?s my answer)\W*$"),
    ("think", r"^\W*(so|well)\W*((so|yeah|well|right|like|okay|ok|um+|uh+)\W*)*$"),
    # "I'm still writing the answer": a moment, not "I don't know" (it was taken as one, and the question dropped)
    ("think", r"\b(still (writing|typing|working|thinking|doing)|i'?m (writing|typing) (it|this|that|the)|let me (write|type|finish)"
              r"|not (done|finished) yet|almost (done|there|finished)|was (still )?(writing|typing) (the|my|it|an?))\b"),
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
SAYS_SOMETHING = 10        # words of 3+ letters: a reply this long isn't "unclear", whatever the model thought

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
    "unfinished": "Please go on.",
    # (a clarification reply that handed the question back, or said the same thing again)
    "clarify_open": "Sure. Pick the part you know best and walk me through it from start to finish: what it did, how "
                    "you built it, and one problem you had to solve.",
    "clarify_code": "Sure. Write it the way you normally would, say any assumptions out loud, and talk me through it "
                    "as you go.",
    "answered_none": "Sorry, I may have missed it. Could you give me the short version once more?",
    "rephrase": "Sure, let me put it more simply. Tell me about the part you worked on yourself: what it did, and how "
                "you built it.",
    "rephrase_code": "Sure. Read the problem on your screen, and tell me what the function should return for the first "
                     "example. Then we'll build it from there.",
}
# a clarification reply that hands the choice back to the candidate ("what part would you like me to focus on?")
ROLE_FLIP = re.compile(r"\b(you'?d like me to|would you like me to|you want me to (focus|talk|ask|cover|explain)|(like|want) me to "
                       r"(focus|explain|cover|clarify|go over)|what .{0,40}(you'?d|you would) like (me )?to (focus|hear|talk|explain|cover)"
                       # her asking THEM to explain their own question back (interview 2): "Could you rephrase that? I want
                       # to make sure I understand", "Could you clarify what you mean by stopwords and term weighting?"
                       r"|could you (please )?(rephrase|reword|clarify what you mean|explain what you mean)"
                       r"|what (do|did) you mean by|i want to make sure i understand( you| your question)?)\b", re.I)
# the end of a reply that's still going (for "unfinished"): a connecting word, a comma, a dash or dots
STILL_GOING = re.compile(r"(\b(and|so|but|or|because|then|the|a|an|to|of|with|which|that|like|is|was|are|if|when|for|"
                         r"um|uh)|[,\-–—]|\.\.\.|…)\W*$", re.I)
HUM = re.compile(r"^\W*(m+-?h+m+|uh-?huh|mhm+|hmm+)\W*", re.I)
COMPLETE_WORDS = 6         # a reply this long that ends a sentence normally is an answer, not "unfinished"
                           # (15 let "...as well as the asynchronous polling." get "Please continue.")
WRITE_CODE = re.compile(r"\b(write|implement|code up)\b.{0,60}\b(function|code|class|script|program|method|query)\b", re.I)
HEAR_YOU = re.compile(r"^\W*(yes,?\s*)?i can hear you( (clearly|fine|well|perfectly|just fine))?[^.!?]*[.!?]\s*", re.I)
SOUND_ASKED = re.compile(r"\b(hear|audio|mic|microphone|sound|voice|connection|internet|lag|frozen|breaking|cutting)\b", re.I)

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


def _said_before(q):
    """Did they already say something real on this question (an earlier turn with 10+ words of 3+ letters)?"""
    return any(len(re.findall(r"[A-Za-z]{3,}", t.get("said") or "")) >= SAYS_SOMETHING
               for t in q.get("turns") or [] if t.get("kind") in ANSWERISH)


# turns that can hold (part of) an answer; a question about the interview, a request to repeat, or "wasn't this the
# same question from the last interview?" can't ("then pressed Skip" graded that one 0/5 as an answer)
ANSWERISH = ("unfinished", "check", "think", "answer", None)


def _same(a, b):
    a, b = re.sub(r"[^a-z0-9 ]+", "", (a or "").lower()).split(), re.sub(r"[^a-z0-9 ]+", "", (b or "").lower()).split()
    return bool(a) and difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def straight(t):
    """Curly quotes and apostrophes as plain ones (the model writes ’; the rules are written with ')."""
    return (t or "").replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')


def decide(q, text, judged=None):
    """The fixed rules on top of Gemini's judgment from the one-call path (hear_and_grade), without another call.
    judged = {kind, reply} from Gemini, or None (typed-only text: rules only). -> {kind, reply, source}."""
    text = straight(text)               # (curly apostrophes: "you’d like me to explain" got past the checks)
    rule = by_rule(text) if worth_checking(text) else None
    kind, reply, source = (judged or {}).get("kind") or "answer", straight((judged or {}).get("reply") or "").strip(), \
        (judged or {}).get("by") or "gemini"      # (which model heard it: "groq" on the fast path)
    if rule == "answered":
        # "I already answered that": with a real earlier reply on this question, that reply is the answer (graded with
        # it; "go on" and two more askings made a candidate who had answered look obstructive). Without one: ask once.
        if _said_before(q):
            kind, reply, source = "answer", "", "rule (already answered)"
        else:
            kind, reply, source = "clarify", CANNED["answered_none"], "rule (already answered, but nothing earlier)"
        print(f"[turn] {kind:<9} via {source}: {text[:80]!r}", flush=True)
        return {"kind": kind, "reply": reply, "source": source}
    if rule == "done":
        # "That's it": with something said before on this question, that's the answer, graded; on its own, the same
        if _said_before(q):
            print(f"[turn] answer    via rule (they're done): {text[:80]!r}", flush=True)
            return {"kind": "answer", "reply": "", "source": "rule (they're done)"}
        return {"kind": "answer", "reply": "", "source": "rule (they're done, nothing before)"}
    if rule == "not_understood" and re.search(r"\b(repeat|say (that|it) again|one more time)\b", text or "", re.I):
        rule = "repeat"                 # "I didn't understand, can you repeat it?": they asked for it again, as it was
    if rule == "not_understood":
        # once per question: a simpler way of asking (the model's, if it gave one); a second time, "don't know"
        clarified = any(t.get("kind") in ("clarify", "rephrase") for t in q.get("turns") or [])
        if not clarified:
            mine = reply if kind == "clarify" and reply and not ROLE_FLIP.search(reply) else ""
            reply = mine or (CANNED["rephrase_code"] if q.get("coding") else CANNED["rephrase"])
            print(f"[turn] clarify   via rule (didn't understand: said another way): {text[:80]!r}", flush=True)
            return {"kind": "clarify", "reply": reply, "source": "rule (didn't understand)",
                    **({} if mine else {"narrow": True})}   # (a stock line: the caller asks for one that fits)
        print(f"[turn] dont_know via rule (didn't understand again): {text[:80]!r}", flush=True)
        return {"kind": "dont_know", "reply": CANNED["dont_know"], "source": "rule (didn't understand, already said another way)"}
    if rule == "asked_before":                  # the route checks it against the questions already asked
        print(f"[turn] asked_before via rule: {text[:80]!r}", flush=True)
        return {"kind": "asked_before", "reply": reply, "source": "rule"}
    take_time = False
    if rule == "think" and "?" in (text or "") and kind in ("meta", "clarify") and reply:
        # a question and a moment ("Will this count as the coding problem? Give me a moment."): answer the question,
        # then give them the moment
        rule, take_time = None, True
    if rule in FIXED:
        reply = ("Sure. " + (q.get("spoken") or q.get("question") or "")) if rule == "repeat" else CANNED[rule]
        kind, source = rule, "rule"
    elif rule and kind != rule:
        source = f"rule ({rule}), gemini said {kind}"
        reply = reply if kind in ("clarify", "dont_know", "check") else ""
        kind = rule
    elif not judged:
        source = "typed"
    if not rule and kind in ("unclear", "repeat") and len(re.findall(r"[A-Za-z]{3,}", text or "")) >= SAYS_SOMETHING:
        # A real reply that speech recognition garbled in places ("Sso", "Sya.t") is still a reply: grade what was
        # said rather than "Sorry, I didn't catch that" twice in a row. (A real "repeat that" is matched by the rules.)
        source = f"{kind} from {source}, but it says something"
        kind, reply = "answer", ""
    if (kind == "unfinished" and not rule and len(re.findall(r"[A-Za-z]{3,}", text or "")) >= COMPLETE_WORDS
            and not STILL_GOING.search((text or "").strip())):
        # a full reply that ends a sentence normally ("...a trade-off from using dense embeddings.") is an answer:
        # "go on" after it read as not listening
        source = f"unfinished from {source}, but it ends a sentence"
        kind, reply = "answer", ""
    repeated = kind == "clarify" and reply and any(_same(reply, t.get("reply")) for t in q.get("turns") or [])
    if kind == "clarify" and reply and (ROLE_FLIP.search(reply) or repeated):
        # the interviewer decides what to hear: never "what would you like me to focus on?", nor the same words twice
        source += " (reply replaced: it handed the question back or repeated itself)"
        if repeated and "?" not in (text or ""):
            # not a question from them (background talk heard as one, "C.I.: That was a good idea."): ask again
            kind, reply = "unclear", CANNED["unclear"]
        else:                                  # a reply that fits the question ("walk me through" made no sense
            reply = (CANNED["clarify_coding"] if q.get("coding")   # for "write a short Python function")
                     else CANNED["clarify_code"] if WRITE_CODE.search(q.get("question") or "") else CANNED["clarify_open"])
            if any(_same(reply, t.get("reply")) for t in q.get("turns") or []):
                reply = "Sure. " + (q.get("spoken") or q.get("question") or "")
    if kind == "meta" and reply and HEAR_YOU.search(reply) and not SOUND_ASKED.search(text or ""):
        # "I can hear you clearly" to "will this count as the coding problem?": only said when they asked about sound
        rest = HEAR_YOU.sub("", reply).strip()
        source += " (dropped 'I can hear you': they didn't ask about sound)"
        reply = (rest[:1].upper() + rest[1:] if rest
                 else "Let me give you the question again. " + (q.get("spoken") or q.get("question") or ""))
    if reply and HUM.match(reply):          # never "Mm-hm" (Kokoro says it badly, and it reads as not listening)
        reply = HUM.sub("", reply).strip()
        reply = (reply[:1].upper() + reply[1:]) if reply else CANNED.get(kind, "Please go on.")
    if take_time and reply and kind in ("meta", "clarify"):
        reply = reply.rstrip() + " Take your time."
    if kind == "skip":
        reply = CANNED["skip"]
    if kind != "answer" and not reply:
        key = "clarify_coding" if kind == "clarify" and q.get("coding") else kind
        reply = CANNED.get(key, CANNED["unclear"])
    if kind == "answer":
        reply = ""
    print(f"[turn] {kind:<9} via {source}: {text[:80]!r}", flush=True)
    out = {"kind": kind, "reply": reply, "source": source}
    if kind == "clarify" and reply in (CANNED["clarify_open"], CANNED["clarify_code"]):
        out["narrow"] = True                    # a stock line: the caller asks for one that fits the question
    return out