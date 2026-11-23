# Running the mock interviewer in a meeting (Google Meet, Zoom or Teams in Chrome)

No installs and no bot. Everything happens in Chrome on the computer that runs the app.

## Each interview

1. Start the app (`python app.py`), open the interview in the workspace and click **Mock interview**.
2. On the mock page, open **Settings → In a meeting** and set **Listen to: a meeting tab**.
3. Join the meeting in another tab (ideally in its own window next to the mock page) and **mute your mic** there.
4. On the mock page, click **▶ Start interview**. Chrome asks what to share: pick the **meeting tab** under
   "Chrome tab" and tick **Share tab audio**. The interviewer now hears the meeting, and the mock tab switches to
   **Interviewer only** (no settings, questions or feedback on it).
5. In the meeting, click **Present → A tab**, pick the **mock interview tab** and tick **Share tab audio**.
   The candidate now sees and hears the interviewer.
6. The interviewer waits until you're ready: send the candidate's camera link if you want one (see Integrity
   checks below), then press **▶ Start the interview now** in the controls window.

The interview runs hands-free: answers end when the candidate pauses, and there is no coding problem.
When it ends, press **Esc** on the mock tab to see the scorecard (stop presenting first if the candidate
shouldn't see it). The transcript, notes and scorecard are also in the workspace.

## Good to know

- **Mute your own mic in the meeting** (or wear headphones). Otherwise your mic picks up the interviewer's voice
  from your speakers and the candidate hears it twice.
- **Keep the mock tab visible.** Chrome stops drawing tabs that are hidden, minimized or fully covered, and the
  interviewer would freeze. Keep the mock page and the meeting in separate windows side by side.
- **Esc** on the mock tab shows the controls again (End interview etc.). The **🖥 Interviewer only** button
  goes back.
- "Stop sharing" on the meeting tab's audio stops the interview; start again to share it again.

## Integrity checks (meeting video + the candidate's camera link)

Two sources watch the candidate. Their flags are merged in the controls window (**Integrity checks**, live) and in
the downloadable report (**Integrity checks** section). They are flags for you to review, not verdicts.

- **Meeting video (automatic, no setup for the candidate).** The meeting tab you share for listening is watched
  too. **Pin the candidate large** in the meeting window (after you start presenting, Meet makes the presentation
  big; pin the candidate instead) and keep that window big and visible. It checks: no face, more than one person,
  head turned away. About 720p, so not eye direction or phones (too many false alarms at that size).
- **The candidate's camera link (optional, sharper).** In the controls window, paste the tunnel address (the same
  `bash tunnel.sh` address the bot uses) and click **🔗 Copy candidate link**. Send it in the meeting chat or the
  invite. The candidate reads what is checked, agrees, and allows the camera, then keeps the page open (its own
  window is best). It adds eye direction, short glances, a phone in view, camera covered, and a second monitor. Their video stays in
  their browser; only flags are sent.
- **The answers' audio (automatic).** Each spoken answer is already sent to Gemini to be transcribed; the same
  call now also flags **another voice or whispering**, **typing sounds**, an answer that **sounds read out** (even
  pace, no fillers, no pauses to think, often after a long silence) and an answer that **sounds AI-written**. When an
  answer sounds read out or AI-written, the interviewer's next follow-up asks for specifics a script won't have
  (a number they measured, what broke first, an alternative they rejected). Follow-ups must be on in Settings.
- **Together:** a flag seen by both is marked **✓ both**. No face in the meeting while the link camera sees them =
  **meeting video off**, not absence. The link camera seeing no one while the meeting shows them = **another device
  or pointed away**. If the link page is closed or stops, you see **⚠ camera link stopped**.
- The first time, the app downloads Google's MediaPipe files (about 30 MB) into `models/mediapipe/`. Like the other
  models, don't share that folder.
- Tell candidates their video is analysed, also when you only use the meeting video. Face analysis counts as
  biometric processing in some places (the EU, some US states).

## Optional: interviewer as a camera instead of a presentation

The candidate then sees the interviewer in a normal video tile. Needs two free apps on a Mac:

1. **BlackHole** (virtual audio cable): `brew install blackhole-2ch`, then restart Chrome.
2. **OBS Studio**: `brew install --cask obs`. Allow Screen Recording when macOS asks. Add a
   **macOS Screen Capture** source (method: Window) for the mock interview window, right-click it →
   **Transform → Fit to screen**, then click **Start Virtual Camera**.
3. On the mock page: **Settings → In a meeting → Advanced → Voice goes to: BlackHole 2ch**.
4. In the meeting's settings: **Microphone: BlackHole 2ch**, **Camera: OBS Virtual Camera**. Don't present the tab.

You won't hear the interviewer on your computer in this mode: its voice goes only to BlackHole.
