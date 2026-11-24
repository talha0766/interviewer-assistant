// The Settings panel: read it (cfg), remember it in this browser (localStorage "mockSettings").
import { $, store } from "../common/dom.js";
import { BOT } from "./state.js";

const FIELDS = ["sInterviewer", "sView", "sBackground", "sLipsync", "sAvatarLight", "sRoomLight", "sCount", "sFollow", "sSilence", "sFeedback", "sVoice",
                "sFocus", "sCaptions", "sWarmup", "sCover", "sCoding", "sCodingLevel", "sListen", "sOutput", "sMicSens", "botMeet", "botPublic"];
const prop = (id) => ($("#" + id).type === "checkbox" ? "checked" : "value");

// In a meeting (Listen to = meeting tab) the candidate can't click or type on this page, so the run is
// hands-free: feedback only at the end and spoken answers end on a pause. A coding answer ends from the controls
// window, which also takes the candidate's code (pasted from the chat or read from their shared screen).
// The bot (BOT) is in a meeting too: it hears the meeting as its microphone, and nobody can click on its page.
const inMeeting = () => BOT || $("#sListen").value === "tab";

export const cfg = () => ({
  count: +$("#sCount").value || 8, follow: +$("#sFollow").value,
  silence: inMeeting() ? (+$("#sSilence").value || 6) : +$("#sSilence").value,
  feedback: inMeeting() ? "end" : $("#sFeedback").value, voice: $("#sVoice").value, focus: $("#sFocus").value.trim(),
  captions: $("#sCaptions").checked, warmup: !!$("#sWarmup")?.checked, coding: $("#sCoding").checked, codingLevel: $("#sCodingLevel").value,
  cover: $("#sCover").checked, listen: !BOT && inMeeting() ? "tab" : "mic", meeting: inMeeting(), bot: BOT,
  micSens: $("#sMicSens").value || "normal",
  interviewer: $("#sInterviewer").value, view: $("#sView").value, background: $("#sBackground").value,
  lipsync: +$("#sLipsync").value, avatarLight: +$("#sAvatarLight").value / 100, roomLight: +$("#sRoomLight").value / 100,
});
export const is3D = () => cfg().interviewer.startsWith("3d:");

export function restoreSettings() {
  const saved = store.get("mockSettings", {}) || {};
  FIELDS.forEach((id) => { if (id in saved) $("#" + id)[prop(id)] = saved[id]; });
}

// The settings the mock page had when the bot was sent (the bot's browser has none of its own).
export const BOT_FIELDS = FIELDS.filter((id) => !["sListen", "sOutput", "botMeet", "botPublic"].includes(id));
export function currentSettings() { return Object.fromEntries(BOT_FIELDS.map((id) => [id, $("#" + id)[prop(id)]])); }
export function applySettings(saved) { BOT_FIELDS.forEach((id) => { if (id in (saved || {})) $("#" + id)[prop(id)] = saved[id]; }); }

export function saveSettings() {
  store.set("mockSettings", Object.fromEntries(FIELDS.map((id) => [id, $("#" + id)[prop(id)]])));
}

// Meeting mode on/off: marks the page and greys out the settings it overrides.
export function showMeeting() {
  const on = inMeeting();
  document.body.classList.toggle("meeting", on);
  $("#sFeedback").disabled = on;
}

// Value labels next to the sliders.
export function showSliders() {
  $("#sAvatarLightVal").textContent = `${$("#sAvatarLight").value}%`;
  $("#sRoomLightVal").textContent = `${$("#sRoomLight").value}%`;
  $("#sTurnVal").textContent = `${$("#sTurn").value}°`;
  $("#sTiltVal").textContent = `${$("#sTilt").value}°`;
  $("#sCamYVal").textContent = $("#sCamY").value;
  const ms = cfg().lipsync;
  $("#lipsyncVal").textContent = `${ms > 0 ? "+" : ""}${ms} ms`;
}
