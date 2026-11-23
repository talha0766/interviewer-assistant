// Link between the mock page and its controls window (/mock/<sid>/controls), over a BroadcastChannel.
// In a meeting the mock tab is presented and shows only the interviewer, so the person running the interview
// uses the controls window: Done / Repeat / Skip / Next / End, interviewer-only on or off, and the candidate's
// code (typed in, pasted from the meeting chat, or read from the candidate's shared screen).
import { api } from "../common/api.js";
import { $, toast } from "../common/dom.js";
import { toggleCameraView } from "./devices.js";
import { BOT, S, SID } from "./state.js";
import { problemShown } from "./ui.js";

const chan = "BroadcastChannel" in window ? new BroadcastChannel(`mock-${SID}`) : null;
export const hooks = { start: null };   // set by botmode.js: "Start" from the controls window
let controlsWin = null, lastSent = "";

// Opens (or focuses) the controls window -> true if it is open. Needs a click, or browsers block the pop-up;
// quiet = don't complain when blocked (the caller asks for a click instead).
export function openControls(quiet = false, remote = false) {
  if (controlsWin && !controlsWin.closed) { controlsWin.focus(); return true; }
  controlsWin = window.open(`/mock/${SID}/controls${remote ? "?remote=1" : ""}`, `mock-controls-${SID}`, "popup,width=440,height=760");
  if (!controlsWin && !quiet) toast("Allow pop-ups for this page (icon at the right of the address bar), then click 🎛 Controls.", 9000);
  return !!controlsWin;
}

// In a meeting (no bot): after the tab is shared, wait for ▶ Start in the controls window, so there's time to send
// the candidate's camera link and check that they're ready. Resolves when Start is pressed.
export function waitForStart() {
  return new Promise((resolve) => {
    hooks.start = () => { hooks.start = null; send(true); resolve(); };
    send(true);
  });
}

// Shows a big "Open the controls" button over the page and waits until the controls window is open.
export function controlsClick() {
  const box = $("#ctlGate");
  box.classList.remove("hidden");
  return new Promise((resolve) => {
    $("#ctlGateBtn").onclick = () => {
      if (openControls()) { box.classList.add("hidden"); resolve(); }
    };
  });
}

function snapshot() {
  const text = (id) => $("#" + id)?.textContent || "";
  return {
    running: S.running, listening: !!S.finish, choosing: !!S.choose,
    status: text("status"), timer: text("timer"), caption: text("caption"),
    question: S.n ? `Question ${S.n}` : "", coding: problemShown(),
    problem: problemShown() ? text("problem") : "",
    view: document.body.classList.contains("camview"), meeting: document.body.classList.contains("meeting"),
    typed: $("#typed")?.value || "", screen: !!liveVideo(), bot: BOT, waiting: !S.running && !!hooks.start,
  };
}

function send(force = false) {
  if (!chan) return;
  const s = JSON.stringify(snapshot());
  if (force || s !== lastSent) { lastSent = s; chan.postMessage({ type: "state", state: JSON.parse(s) }); }
}

// The meeting tab's video (shared together with its audio when the interview started).
function liveVideo() {
  const t = S.mic?._shared?.getVideoTracks()[0];
  return t && t.readyState === "live" ? t : null;
}

async function grabFrame() {
  const track = liveVideo();
  if (!track) throw new Error("the meeting tab isn't shared yet (start the interview first)");
  const v = document.createElement("video");
  v.muted = true; v.srcObject = new MediaStream([track]);
  await v.play(); await new Promise((r) => setTimeout(r, 200));
  const c = document.createElement("canvas"); c.width = v.videoWidth; c.height = v.videoHeight;
  c.getContext("2d").drawImage(v, 0, 0); v.pause(); v.srcObject = null;
  return new Promise((r) => c.toBlob(r, "image/png"));
}

function setTyped(text) {
  const box = $("#typed");
  box.value = text;
  box.dispatchEvent(new Event("input"));   // counts as the candidate starting to answer (response timing)
}

async function readScreen(image) {
  chan?.postMessage({ type: "reading" });
  try {
    const fd = new FormData();
    fd.append("image", image || await grabFrame(), "screen.png");
    const { code } = await api(`/api/mock/${SID}/screen-code`, { method: "POST", body: fd });
    if (!code) throw new Error("no code found on the screen");
    setTyped(code);
    chan?.postMessage({ type: "read", code });
  } catch (e) {
    chan?.postMessage({ type: "read", error: e.message });
  }
  send(true);
}

function handle(m) {
  switch (m.type) {
    case "hello": send(true); break;
    case "start": hooks.start?.(); break;
    case "done": case "skip": case "repeat": S.finish?.(m.type); break;
    case "next": case "retry": S.choose?.(m.type); break;
    case "end": $("#endBtn").click(); break;
    case "view": toggleCameraView(m.on); break;
    case "typed": setTyped(m.text || ""); break;
    case "readScreen": readScreen(m.image); break;
  }
}

export function wireRemote() {
  if (BOT) {   // inside the bot: the controls window is in another browser, so talk through the server
    setInterval(async () => {
      try {
        const r = await fetch(`/api/mock/${SID}/remote/state`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(snapshot()),
        });
        for (const m of (await r.json()).cmds || []) handle(m);
      } catch {}
    }, 1000);
    return;
  }
  if (!chan) return;
  chan.onmessage = ({ data: m }) => { handle(m); setTimeout(send, 50); };
  setInterval(send, 400);                    // changes, quickly
  setInterval(() => send(true), 1000);       // and a heartbeat, so the controls know this tab is alive
  window.addEventListener("beforeunload", () => chan.postMessage({ type: "closed" }));
}
