# Interview Assistant (Flask + Gemini)

A web app the interviewer runs during the interview. It covers:

| # | Feature | Where |
|---|---|---|
| 1 | Questions from the JD, the company and each resume | `server/ai/questions.py` |
| 2 | Follow-up questions from what the candidate just said (manual or auto every ≥30 s) | `server/ai/questions.py` |
| 3 | Live transcription in 15 s chunks, or an uploaded recording | `server/ai/audio.py` + `static/js/workspace/recording.js` |
| 4 | Speaker ID: **online** mode uses your mic as the Interviewer and the call tab as the Candidate (exact). **In-person** mode has Gemini tell the speakers apart from what they say. Click a speaker label to correct it. | `server/ai/audio.py` `transcribe(source=mic/tab/room)` |
| 5 | Running notes, updated in the background as the candidate speaks | `server/services/notes.py` |
| 6 | Skills: level shown (0–5), where the evidence came from, which JD requirements are matched or missing | `server/ai/assessment.py` |
| 7–8 | Scorecard: overall score, hire recommendation, competencies with evidence, technical level, strengths, weaknesses, feedback for the candidate and for the hiring team. Download it as a Markdown report. | `server/ai/assessment.py`, `server/services/report.py` |
| 9 | Coding round: LeetCode (search by topic), Codewars (official API), Techie Delight (each page checked). Gemini picks the topics; problems that can't be found are dropped. | `server/coding_sources.py` |
| 10 | Candidate links: an optional warm-up question first, not recorded or scored, that lets them settle in and checks their microphone picks them up | `static/js/mock/flow.js` |
| 11 | Answer recordings: play back each spoken answer under its question in the workspace; kept for the days set on the Links page (or not at all) | `server/services/answer_audio.py` |
| 12 | Check question: when an answer looks pasted in or read out, the interviewer asks one question about what the candidate submitted (quoting their own words or code), whatever the follow-up setting, with pasting off for it; its grade says whether they could explain it (up to 3 per interview) | `server/services/answer_checks.py` |
| 13 | Claims tracker: the candidate's concrete claims from the resume and the interview (numbers, what they did, scale, key skills), each supported, vague, contradicted or not checked yet, with a question to check it; carried into the next interview with the same person | `server/services/claims.py` |

## Setup
You need **Python 3.10 or newer**, **ffmpeg**, **Chrome** and a **Gemini API key** (free at
https://aistudio.google.com/apikey). On a Mac with Homebrew: `brew install python ffmpeg`.

```bash
# 1. get the code
git clone https://github.com/talha0766/interviewer-assistant.git
cd interviewer-assistant

# 2. a virtual environment, so the packages don't mix with the rest of your computer
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate  (run this in every new terminal)
pip install -r requirements.txt

# 3. your settings: open .env and fill in GEMINI_API_KEY and ADMIN_PASSWORD
cp .env.example .env

# 4. optional but recommended: the 3D interviewers' voice (about 350 MB) and the camera-check files (about 30 MB)
python setup_models.py               # --small for a 140 MB voice model instead

# 5. start it
python app.py                        # then open http://localhost:5050 in Chrome and sign in with ADMIN_PASSWORD
```

What the terminal should say when it starts:
- `[config] Gemini API key loaded` — if it says the key is missing, check `.env`.
- `[config] Groq API key loaded` — only if you added `GROQ_API_KEY` (optional, see below).
- `[kokoro] voice ready, exact lip sync` — if it says `no model`, run step 4 (the app still works, with a Gemini voice).

Good to know:
- **`.env` and `.secret_key` are private.** Never commit or send them. `interviews.db` holds candidates' resumes and
  transcripts, and `debug/` holds camera pictures: keep those private too. `.gitignore` already leaves all of them out.
- **After changing a file, restart** `python app.py` (Ctrl+C, then run it again). `DEBUG=1` in `.env` restarts by
  itself and shows Flask's debugger, but only use that while working on the code, never while candidates use links.
- **Candidates outside your network** need a public address: run `bash tunnel.sh` (needs `cloudflared`,
  `brew install cloudflared`) and put the address it prints in the links page's public address.
- **Back up** `interviews.db` now and then (copy it while the app is stopped). It's the only copy of your interviews.
- Every setting is listed, with its default, in `.env.example`.

## Admin side and interview links
Everything on this page (the workspace, question generator, notes, coverage, Integrity tab, reports, mock interview
settings, meeting controls, bot) is the **admin side**: sign in with `ADMIN_PASSWORD` from `.env`. The login lasts
`ADMIN_HOURS` (default 12). The cookie is signed with `.secret_key`, made on first start: keep it private like `.env`.

Candidates never see the admin side. In **🔗 Links** you create a link with the job and the interview
settings (interviewer, number of questions, follow-ups, coding, optional expiry date and number of candidates) and
send it. The candidate opens it, enters their name and email, uploads their resume, agrees to how it works, and takes
the interview with the virtual interviewer. At the end they see their scores, strengths, what to improve and overall
feedback, nothing else: their browser never receives model answers, hiring notes, the recommendation or integrity
flags. Each one shows up here as its own interview (marked 🔗 in the list) with everything.

For candidates outside your network, use the tunnel address (`bash tunnel.sh`) as the links page's public address.

A link's expiry date and number of candidates can be changed later (**Limits** on the link). Through the tunnel, five
wrong admin passwords lock that visitor out for 15 minutes, and 30 within an hour lock all logins through the tunnel
for an hour (the terminal says so). Signing in on this computer is never locked.

**Backups:** once a day the database is copied to `backups/` (the newest 14 kept; `BACKUP_KEEP` and
`BACKUP_EVERY_HOURS` in `.env`). To restore one: stop the app, copy it over `interviews.db`, delete
`interviews.db-wal` and `interviews.db-shm` if they're there, and start the app. Answer recordings (`answer_audio/`)
aren't in it; they're kept for the days set on the Links page.

## Using it
1. **+ New** → company, role, company info, JD, then one or more resumes. Each resume becomes its own interview.
2. **Generate** questions. Click **Ask now** on the question you're asking; follow-ups are generated for that question.
3. Tick the consent box, then **Start recording**.
   - *Online call*: Chrome asks you to share a tab. Pick the Meet/Zoom/Teams tab and turn on **Share tab audio**.
   - *In-person*: one mic picks up both people.
4. Notes fill in automatically. Use **Evaluate & score** at the end, then **Download report**.

## Mock interview (practice mode)
Open an interview and click **🎙 Mock**. A simple 2D avatar asks this interview's unasked questions out loud (or generates new ones from the JD and your resume). You answer into your mic, and after each answer you get a grade, coaching, a stronger example answer, and **Try again**. The avatar asks follow-ups, and at the end it writes a practice scorecard.
- **Voice:** *Kokoro* (default) runs on your computer in the browser. It's free and needs no API calls; the model (~90 MB) downloads once from Hugging Face and the browser keeps it. *Gemini* voices use your API key (`GEMINI_TTS_MODEL`, default `gemini-3.8-flash-tts`). If Kokoro fails, the app uses Gemini; if Gemini also fails, it uses the browser's own voice.
- **Lip sync:** `static/js/mock/avatar2d.js` picks one of six mouth drawings from how loud the voice is at each moment. To change the look, edit the SVG in that file.
- Answers end when you press **Done** / Space, or after a pause (set in Settings).
- Opening the mock page marks that interview as *practice*, so its scorecard is written as coaching for you.

### 3D interviewers
Settings → **Interviewer** offers four 3D people (TalkingHead, from the avatar-3d app) or the simple 2D cartoon.
3D ones talk with real lip sync, blink, gesture, wave hello and give a thumbs-up for strong answers. View
(head / chest / waist / full body), background (office / living room / plain, or a photo: any .jpg / .png / .webp put in `static/avatar3d/backgrounds/`) and a lip-sync offset slider
(for Bluetooth headphones) are in Settings too.
- **Voice:** Kokoro runs on this server (`server/voice/kokoro.py`) and also works out the timed mouth shapes
  (`server/voice/visemes.py`, copied from avatar-3d). It needs `pip install kokoro-onnx numpy` and the model files:
  `python setup_models.py` downloads them, or set `KOKORO_MODELS_DIR` in `.env` to a folder that has them.
  Without them the 3D interviewers use a Gemini voice with rougher lip sync from the text.
- Names and voices: `NAME_AVATARSDK=…`, `VOICE_AVATARSDK=am_michael` etc. in `.env` (same as avatar-3d).
- Licences (`static/avatar3d/avatars/LICENSES.txt`): only `mpfb.glb` is free for commercial use.

## Exact lip sync for the 3D interviewers
Kokoro models from kokoro-onnx's **model-files-v1.1** release report when each sound is spoken, so the mouth moves
exactly with the voice (the same idea as HeadTTS). Older models don't, and the timing is estimated from the audio.
1. `pip install -U "kokoro-onnx>=0.6.1"` (in the .venv)
2. `python setup_models.py` downloads `kokoro-v1.0.onnx` (326 MB) and `voices-v1.0.bin` from
   https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.1 into the `models` folder. It is picked
   automatically and runs faster than the int8 file (`--small` gets the int8 one, 114 MB).
3. Restart. The terminal says `voice ready, exact lip sync`.
The Lip sync slider in the mock's Settings still shifts the timing if your speakers add a delay.

## Code layout
`python app.py` still starts everything. The code is split into small modules, one area per file:

```
app.py                     starts the server (create_app from server/)
setup_models.py            downloads the Kokoro voice and camera-check model files (not kept in git)
overlay.py                 the pinned see-through overlay window (pywebview)
server/
  config.py                every setting, read from .env
  db.py  extract.py  coding_sources.py
  ai/                      client.py (call: Groq first, then Gemini + backup model), groq.py, schemas.py, prompts.py,
                           questions.py, hear.py, audio.py, assessment.py, claims.py, coding.py, speech.py
  voice/                   kokoro.py + visemes.py (3D interviewers' voice and mouth shapes)
  services/                grading.py, notes.py, recording.py, report.py, mock.py, bot.py, roles.py, deferred.py,
                           answer_checks.py (integrity checks on one answer), voice_ahead.py,
                           answer_audio.py (answer recordings), backup.py (daily database copies),
                           claims.py (claims tracker),
                           integrity.py (entry point) + integrity_store, _files, _link, _pictures, _timeline
  routes/                  Flask blueprints: pages, sessions, questions, transcript, analysis, mock (+ mock_answer.py),
                           bot, voice, integrity, admin, candidate, roles, compare, recordings
templates/                 index.html, overlay.html, mock.html, mock_controls.html, check.html
static/
  style.css  mock.css  overlay.css
  js/common/               dom.js, api.js, render.js, recorder.js (shared by every page)
  js/workspace/            main.js + state, render, sessions, questions, recording, screen, windows
  js/overlay/main.js
  js/mock/                 main.js + state, settings, interviewer, avatar2d, voice, kokoro-worker,
                           listen, flow, feedback, ui, namecard (bot), integrity + controls_integrity
  js/integrity/            face.js (MediaPipe face checks), yolox.js (YOLOX-Tiny phone check), check.js (the candidate's camera page)
  avatar3d/                TalkingHead 3D interviewers (unchanged)
```
The browser files are plain ES modules (no build step). In the mock page's console, `window.mock` gives you
`S` (state), `av` (the interviewer) and `showProblem()`.

## Notes
- Models are set in `.env`. The default is `gemini-3.5-flash` for everything. Any Gemini model that accepts audio works for transcription.
- **Groq (optional, faster; the free plan works).** Put `GROQ_API_KEY` in `.env` and the interview's live calls go to
  Groq first: the reply to a spoken answer (Whisper writes it down, Groq decides the reply and grades it in a few
  seconds), the next question, the coding problem and code on a shared screen. Transcription of one speaker (your
  mic, the call tab) uses Groq's Whisper too. Gemini does the background work (notes, coverage, claims, scorecard),
  listens to each answer afterwards for another voice, typing and reading out, and takes over whenever Groq is used
  up. On the free plan each Groq model has its own allowance, so the app moves through `GROQ_MODEL`'s list (resting a
  model for as long as Groq says) and keeps requests small (`GROQ_CTX_CHARS` of the resume and JD).
  `GROQ_USE=all` sends every text call to Groq (for a paid plan). Answers then go to Groq as well as Google: tell
  candidates both are used.
- LeetCode's GraphQL endpoint is unofficial and may change. If it fails, the app shows a link to the topic page instead of failing.
- Only titles, metadata and links to coding problems are shown, not the full problem text.
- Recording laws differ by place. Always get the candidate's consent and tell them AI is being used.
- Treat the scorecard as decision support, not the decision itself. The prompts tell Gemini to use only evidence and to ignore protected characteristics.
