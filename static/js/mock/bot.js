// "Send the interviewer to the meeting as a bot" on the mock page: sends it through Attendee
// (POST /api/mock/<sid>/bot), shows its state (joining, waiting to be admitted, in the meeting...),
// and opens the controls window, which drives the bot's page through the server.
import { api } from "../common/api.js";
import { $ } from "../common/dom.js";
import { interviewerName } from "./interviewer.js";
import { openControls } from "./remote.js";
import { currentSettings, saveSettings } from "./settings.js";
import { SID } from "./state.js";

const OVER = ["", "ended", "fatal_error", "left", "finished"];
let timer = null;

function show(st) {
  const active = !!st.state && !OVER.includes(st.state);
  $("#botStatus").textContent = st.error ? "⚠ " + st.error
    : st.state ? `Bot: ${st.text}` + (st.state === "waiting_room"
      ? '. Admit it in the meeting: Participants panel, possibly under "With potential risks" (⋮ → Admit entry).' : "")
    : "";
  $("#botSend").disabled = active;
  $("#botLeave").disabled = !active;
  if (active && !timer) timer = setInterval(poll, 3000);
  if (!active && timer) { clearInterval(timer); timer = null; }
}

async function poll() {
  try { show(await api(`/api/mock/${SID}/bot`)); } catch {}
}

export function wireBot() {
  $("#botSend").onclick = async () => {
    saveSettings();
    openControls(false, true);          // from the click (pop-ups need one): the controls for the bot
    $("#botStatus").textContent = "Checking the tunnel and sending the bot…";
    $("#botSend").disabled = true;
    try {
      show(await api(`/api/mock/${SID}/bot`, { json: {
        meeting_url: $("#botMeet").value.trim(), public_url: $("#botPublic").value.trim(),
        settings: currentSettings(), bot_name: interviewerName(),
      } }));
    } catch (e) { show({ error: e.message }); }
  };
  $("#botLeave").onclick = async () => {
    try { show(await api(`/api/mock/${SID}/bot/leave`, { json: {} })); } catch (e) { show({ error: e.message }); }
  };
  poll();
}
