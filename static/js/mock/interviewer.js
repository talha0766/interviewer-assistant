// The interviewer on screen: the 2D cartoon (avatar2d.js) or a 3D TalkingHead person (static/avatar3d/).
// In the meeting bot, a 3D choice shows a name card (namecard.js) with that person's voice instead.
// All share one interface: unlock(), setState(), speakAudio(), speakText(), stop().
// 3D ones also have react({mood, gesture}), calm(), setView(), setBackground(), setLight(), setFacing(), lipsyncOffsetMs.
//
// Turn / head tilt / camera height are saved per interviewer (each model sits differently):
// localStorage "mockFacing" = { avatarsdk: { turn: degrees, tilt: degrees, camY: -50..50 }, ... }
import { $, store, toast } from "../common/dom.js";
import { Avatar } from "./avatar2d.js";
import { NameCard } from "./namecard.js";
import { cfg, is3D, saveSettings, showSliders } from "./settings.js";
import { AV3D, BOT, S } from "./state.js";
import { load, setStatus } from "./ui.js";

export let av = null;          // live binding: importers always see the current interviewer
export let avReady = Promise.resolve();

const FACING_IDS = { turn: "sTurn", tilt: "sTilt", camY: "sCamY" };
const loadFacing = () => store.get("mockFacing", {}) || {};

function facingSliders(id) {                             // show this interviewer's saved values on the sliders
  const f = loadFacing()[id] || {};
  for (const [k, el] of Object.entries(FACING_IDS)) $("#" + el).value = f[k] || 0;
  showSliders();
}
function applyFacing() {                                 // sliders -> avatar (degrees -> radians; camera: right = up)
  if (!av?.is3D) return;
  const rad = (d) => (d * Math.PI) / 180;
  av.setFacing({ turn: rad(+$("#sTurn").value), tilt: rad(+$("#sTilt").value), cameraY: -$("#sCamY").value / 100 });
}
function saveFacing() {
  if (!av?.is3D) return;
  const all = loadFacing();
  all[av.kind.slice(3)] = Object.fromEntries(Object.entries(FACING_IDS).map(([k, el]) => [k, +$("#" + el).value]));
  store.set("mockFacing", all);
}

async function setupAvatar() {
  const want = cfg().interviewer, el = $("#avatar");
  document.body.classList.toggle("is3d", want.startsWith("3d:"));
  if (av?.kind === want) return;
  if (BOT && want.startsWith("3d:")) {                   // in the meeting bot: a name card with the same voice
    av = new NameCard(el, AV3D.names[want.slice(3)]);    // (the bot's browser can't draw 3D smoothly)
    av.kind = want;
    return;
  }
  if (want.startsWith("3d:")) {
    const id = want.slice(3);
    facingSliders(id);
    if (av?.is3D) { av.kind = want; applyFacing(); await av.setAvatar(id); return; }   // same 3D scene, another person
    av?.stop?.();
    el.classList.add("three");
    const { Avatar3D } = await import("/static/avatar3d/js/avatar_th.js");
    av = new Avatar3D(el, { avatar: id, view: cfg().view, background: cfg().background, lipsyncOffsetMs: cfg().lipsync,
                            avatarLight: cfg().avatarLight, roomLight: cfg().roomLight,
                            onError: (e) => console.warn("3D avatar:", e) });
    av.kind = want;
    applyFacing();                                       // stored now, applied when the model has loaded
    setStatus(`Loading ${AV3D.names[id] || "the interviewer"}…`);
    av.ready.then(() => !S.running && load().catch(() => {}),
                  () => toast("⚠ Couldn't load the 3D interviewer. Pick another one or the 2D cartoon in Settings.", 9000));
  } else {
    if (av?.is3D) { av.stop(); try { av.head.stop(); } catch {} }   // stop the 3D render loop
    el.classList.remove("three");
    av = new Avatar(el);
    av.kind = "2d";
  }
}

// (Re)builds the interviewer from Settings. Awaitable through avReady.
export function changeInterviewer() {
  avReady = setupAvatar().catch((e) => toast("⚠ " + e.message, 9000));
  return avReady;
}

export const interviewerName = () => (is3D() ? AV3D.names[cfg().interviewer.slice(3)] : "");

// Settings that act on the interviewer: who, view, background, lip sync, light, facing.
export function wireInterviewerSettings({ onChangeInterviewer }) {
  $("#sInterviewer").onchange = () => {
    if (S.running) { $("#sInterviewer").value = av.kind; toast("Change the interviewer between interviews."); return; }
    saveSettings(); onChangeInterviewer?.(); changeInterviewer();
  };
  $("#sView").onchange = () => { av?.setView?.(cfg().view); saveSettings(); };
  $("#sBackground").onchange = () => { av?.setBackground?.(cfg().background); saveSettings(); };
  $("#sLipsync").oninput = () => { if (av?.is3D) av.lipsyncOffsetMs = cfg().lipsync; showSliders(); };
  $("#sLipsync").onchange = saveSettings;
  for (const id of ["sAvatarLight", "sRoomLight"]) {      // lighting: same for every interviewer
    const el = $("#" + id);
    el.oninput = () => { av?.setLight?.({ avatar: cfg().avatarLight, room: cfg().roomLight }); showSliders(); };
    el.onchange = saveSettings;
    el.ondblclick = () => { el.value = 100; el.oninput(); saveSettings(); };   // double-click: back to 100%
  }
  for (const id of Object.values(FACING_IDS)) {           // facing: per interviewer
    const el = $("#" + id);
    el.oninput = () => { applyFacing(); showSliders(); };
    el.onchange = saveFacing;
    el.ondblclick = () => { el.value = 0; el.oninput(); saveFacing(); };
  }
  showSliders();
}
