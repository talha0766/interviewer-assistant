# Meeting bot: the mock interviewer joins the call as a guest

The bot is a separate participant in the meeting (it shows up as "Interviewer", or whatever name you set).
Nobody shares a tab and nothing goes through your microphone.

How it works:

1. Attendee runs on your Mac in Docker. It sends a headless Chrome into the meeting as a guest.
2. That Chrome opens this app's mock page through a public HTTPS tunnel.
3. Attendee wires the page into the meeting:
   - the page's picture becomes the bot's camera;
   - the page's sound becomes the bot's microphone;
   - the meeting's audio is fed into the page as its microphone.
4. You run the interview from the **interviewer controls** window on your own screen.

```
your Mac:  app (5050) ← cloudflared tunnel ← https://xxxx.trycloudflare.com ← bot's Chrome (inside Attendee, Docker)
                                                                                 ↕ camera / mic
                                                                           Google Meet / Zoom / Teams
```

## One-time setup

### 1. Docker Desktop (done)
Use **Settings → General → Use Rosetta for x86_64/amd64 emulation** with the Apple Virtualization framework.
Attendee's image only exists for Intel (amd64), so it runs under Rosetta.

### 2. Attendee
```bash
cd ~/Desktop
git clone https://github.com/attendee-labs/attendee.git
cd attendee
docker compose -f dev.docker-compose.yaml build                         # about 5–15 min under Rosetta
docker compose -f dev.docker-compose.yaml run --rm attendee-app-local python init_env.py > .env
```
Open `attendee/.env`:

- The README asks for AWS details, used for storing recordings.
- First try leaving them as they are. The bot doesn't need recordings for this.
- If bots fail with an S3 / AWS error in the logs, tell me what it says and we'll point it at a local MinIO instead.

Start it. The `webpage-streamer` profile is the part that loads our page into the bot:
```bash
docker compose -f dev.docker-compose.yaml --profile webpage-streamer up
```
In a second terminal (first time only):
```bash
cd ~/Desktop/attendee
docker compose -f dev.docker-compose.yaml exec attendee-app-local python manage.py migrate
```
Then create an account and an API key:

1. Open http://localhost:8000 and sign up.
2. The confirmation link is printed in the first terminal's logs: `http://localhost:8000/accounts/confirm-email/...`. Paste it into the browser.
3. Log in and go to **API Keys → Create**. Copy the key.

You don't need the Zoom OAuth or Deepgram settings for Google Meet. Our app does its own listening with Gemini.

### 3. The app's `.env`
Add these to `interviewer_assistant_mock_v2/.env`:
```
ATTENDEE_URL=http://localhost:8000
ATTENDEE_API_KEY=paste-the-key-here
```
Treat the key like a password.

### 4. The tunnel
```bash
brew install cloudflared
```

## Each interview

1. **Terminal 1:** `cd ~/Desktop/attendee && docker compose -f dev.docker-compose.yaml --profile webpage-streamer up`
2. **Terminal 2:** `cd ~/Desktop/interviewer_assistant_mock_v2 && source .venv/bin/activate && python app.py`
3. **Terminal 3:** `cloudflared tunnel --url http://localhost:5050`. It prints an address like `https://random-words.trycloudflare.com`.
   - The address changes every time you start the tunnel.
   - Optional: put it in `.env` as `PUBLIC_URL=...` so you don't have to paste it.
4. Open the mock page for the interview as usual. Pick the settings: questions, coding, feedback.
   - Use the **2D interviewer**. 3D is very slow inside the emulated Chrome.
5. In the meeting settings (**Listen to: a meeting tab**), open **Send the interviewer to the meeting as a bot (Attendee)**:
   - paste the Meet link and the tunnel address;
   - press **Send bot**.
   - The interviewer controls window opens.
6. In Meet, the bot appears under **"With potential risks"**, because it's a guest that isn't signed in. Use **⋮ → Admit**.
   - Your Workspace must allow people without a Google account. Your Incognito test showed that it does.
7. The bot waits in the call. It starts the interview when someone speaks, or when you press **▶ Start the interview now** in the controls.
8. Run it from the controls as usual: Done, Repeat, Skip, Next, End.
   - The bot leaves the meeting after the wrap-up.
   - **Remove bot** on the mock page pulls it out at any time.

The scorecard, notes and history are saved on your Mac exactly as for a normal mock.

## What the outside world can reach

The tunnel makes the app reachable from the internet, so the app refuses anything that comes in through it, except:

- the one interview the bot was sent to;
- the calls that interview's page makes;
- and only with the bot's secret token.

The token is random, made per bot, and cleared when the bot leaves.

- Your workspace, other interviews and the bot controls answer **403** from outside.
- `http://localhost:5050` on your Mac works as before.
- Close the tunnel (Ctrl-C) when you're done.

## Not available in bot mode (yet)
- **Read code from the meeting.** The bot doesn't see the candidate's shared screen. Paste the candidate's code into the controls box instead.
- **Interviewer only toggle.** The bot always shows only the interviewer.

## If something goes wrong
| You see | Check |
|---|---|
| "Can't reach Attendee at http://localhost:8000" | Terminal 1 is running and the site opens in your browser. |
| "Can't open the interview page through https://…" | The tunnel (Terminal 3) is running, and you pasted its current address. |
| "Attendee said 401" | `ATTENDEE_API_KEY` in `.env`. Restart the app after changing `.env`. |
| Bot stuck at "waiting to be admitted" | Admit it in Meet under "With potential risks". |
| Bot is in the call but silent | Attendee's logs in Terminal 1, the webpage-streamer lines. The page needs about 20–40 s to load under emulation. |
