// Other windows opened from the workspace: the always-on-top overlay and the mock interview tab.
import { $, toast } from "../common/dom.js";
import { state } from "./state.js";

async function openOverlay() {
  if (!state.sid) return toast("Open an interview first");
  const url = `/overlay/${state.sid}`;
  if ("documentPictureInPicture" in window) {
    const pip = await documentPictureInPicture.requestWindow({ width: 380, height: 620 });
    pip.document.body.style.cssText = "margin:0;height:100vh";
    const f = pip.document.createElement("iframe");
    f.src = url; f.style.cssText = "border:0;width:100%;height:100%";
    pip.document.body.append(f);
  } else {
    window.open(url, "overlay", "width=380,height=620");
    toast("This browser can't keep windows on top. Run `python overlay.py` for a pinned, see-through window.", 8000);
  }
}

function openMock() {
  if (!state.sid) return toast("Open (or create) an interview first: its JD and resume drive the questions");
  if (state.recorders.length) return toast("Stop recording first");
  // its own tab (navigating this one away would close the Float overlay), always the same tab, never a pile of them;
  // the mock page's "← Workspace" closes that tab and Chrome returns here
  window.open(`/mock/${state.sid}`, "mock-interview")?.focus();
}

export function wireWindows() {
  $("#floatBtn").onclick = openOverlay;
  $("#mockBtn").onclick = openMock;
}
