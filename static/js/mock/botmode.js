// The mock page running INSIDE the Attendee meeting bot (/mock/<sid>?bot=<token>). Nobody can click here:
// Attendee feeds the meeting's audio in as the microphone and sends this page's picture and sound into the
// meeting. So: take the settings from the mock page that sent the bot, show only the interviewer, wait until
// someone in the meeting speaks (or Start is pressed in the controls window), then run the interview.
import { api } from "../common/api.js";
import { toast } from "../common/dom.js";
import { toggleCameraView } from "./devices.js";
import { ensureMic, speechThreshold } from "./listen.js";
import { hooks } from "./remote.js";
import { applySettings } from "./settings.js";
import { S, SID } from "./state.js";
import { setStatus } from "./ui.js";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export async function loadBotSettings() {
  try { applySettings(await api(`/api/mock/${SID}/bot/settings`)); }
  catch (e) { toast("⚠ Couldn't load the interview settings: " + e.message, 9000); }
}

function level(an, buf) {
  an.getFloatTimeDomainData(buf);
  let sum = 0;
  for (const x of buf) sum += x * x;
  return Math.sqrt(sum / buf.length);
}

// Waits in the meeting, then calls start() once.
export async function runBot(start) {
  toggleCameraView(true);
  setStatus("Waiting for the candidate…");
  while (!(await ensureMic())) await sleep(5000);       // the bot grants the microphone by itself
  await new Promise((resolve) => {
    const buf = new Float32Array(S.micAn.fftSize);
    let heard = 0;
    const t = setInterval(() => {                         // someone said hello: 0.6 s of speech
      heard = level(S.micAn, buf) > speechThreshold() ? heard + 100 : 0;
      if (heard >= 600) finish();
    }, 100);
    function finish() { clearInterval(t); hooks.start = null; resolve(); }
    hooks.start = finish;                                 // or Start in the controls window
  });
  await sleep(1500);                                      // let them finish their hello
  start();
}
