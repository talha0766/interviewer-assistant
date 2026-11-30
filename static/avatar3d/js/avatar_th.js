// 3D avatar: wraps TalkingHead (met4citizen, MIT) in the same small interface the rest of the page uses
// (setState, unlock, speakAudio, speakText, stop, which), so conversation.js and mic.js don't care
// which avatar library is underneath.
//
//   import { Avatar3D } from "/js/avatar_th.js";
//   const av = new Avatar3D(el, { avatar: "avaturn", view: "upper", lipsyncOffsetMs: 0 });
//   await av.setAvatar("mpfb");  av.setView("full");  av.lipsyncOffsetMs = 80;
//
// Lip sync: the server sends, with each sentence's audio, the mouth shapes for its sounds and when they
// happen (worked out from Kokoro's phonemes). TalkingHead blends those shapes on the face in time with
// the audio it plays, and adds blinking, breathing, eye contact and hand gestures by itself.

import { TalkingHead } from "../vendor/talkinghead/talkinghead.mjs";
import { AVATARS, DEFAULT_AVATAR, DEFAULT_VIEW } from "./avatars.js";
import { buildRoom, PLAIN_LIGHTING, ROOM_LIGHTING } from "./room.js";
import { buildOffice } from "./office.js";

const DRAG_TO_TURN = false;   // the interviewer can't be turned or moved by dragging (an interview, not a viewer)

export const BACKGROUNDS = { room: "Living room", office: "Office", plain: "Plain" };
const BUILDERS = { room: buildRoom, office: buildOffice };   // 3D backgrounds; "plain" has none
// "photo:<file>": a photo from static/avatar3d/backgrounds/ behind the interviewer, shown as it is (never brightened),
// filling the picture and staying still, like a video-call app's background picture: the interviewer moves, not the
// room. The interviewer is only shown chest up or head with a photo (Waist up / Full body become Chest up), and the
// head view brings them only part of the way closer (PHOTO_HEAD_BACK), so they stay in scale with the room.
const PHOTO = /^photo:[\w.-]+\.(jpe?g|png|webp)$/i;
const PHOTO_VIEW = { mid: "upper", full: "upper" };
const PHOTO_HEAD_BACK = 1.2;   // m further back than TalkingHead's own head view (2 m out; chest up is 4.5 m)
const known = (name) => !!BACKGROUNDS[name] || PHOTO.test(name || "");

const CSS = `
.th { position:relative; width:100%; height:100%; border-radius:16px; overflow:hidden;
      background:radial-gradient(ellipse at 50% 35%, #2a2e36, #15171b 70%); }
.th-loading { position:absolute; inset:auto 0 12px 0; text-align:center; color:#8c93a0; font-size:13px; }
`;

// Words spread over the audio by length (a small lead-in and tail stay silent): rough but keeps the mouth moving.
function wordTimings(text, durMs, offsetMs) {
  const words = text.trim().split(/\s+/), lead = Math.min(150, durMs * 0.05), span = Math.max(1, durMs - lead * 2);
  const total = words.reduce((n, w) => n + w.length + 1, 0);
  const wtimes = [], wdurations = [];
  let t = lead;
  for (const w of words) { const d = (span * (w.length + 1)) / total; wtimes.push(Math.round(t + offsetMs)); wdurations.push(Math.round(d)); t += d; }
  return { words, wtimes, wdurations };
}

export class Avatar3D {
  constructor(el, { avatar = DEFAULT_AVATAR, view = DEFAULT_VIEW, background = "room", lipsyncOffsetMs = 0,
                    avatarLight = 1, roomLight = 1, onError = console.error } = {}) {
    if (!document.getElementById("th-css")) {
      const s = document.createElement("style"); s.id = "th-css"; s.textContent = CSS; document.head.appendChild(s);
    }
    this.root = document.createElement("div"); this.root.className = "th";
    this.status = document.createElement("div"); this.status.className = "th-loading";
    el.innerHTML = ""; el.append(this.root, this.status);
    this.onError = onError;
    this.state = "idle";
    this.is3D = true;
    this.utt = null;
    this.pending = null;               // resolves the current speakAudio() promise
    this.lipsyncOffsetMs = lipsyncOffsetMs;
    this.view = view;
    this.background = known(background) ? background : "room";
    this.avatarLight = avatarLight;    // 1 = the values in room.js; 0.5 = half as bright, 1.5 = half as bright again
    this.facing = { turn: 0, tilt: 0, cameraY: 0 };   // see setFacing()
    this.roomLight = roomLight;
    this.head = new TalkingHead(this.root, {
      lipsyncModules: ["en"],          // only used when no mouth shapes come with the audio
      lipsyncLang: "en",
      cameraView: PHOTO.test(background || "") ? PHOTO_VIEW[view] || view : view,   // (with a photo, see PHOTO_VIEW)
      cameraRotateEnable: false,       // the camera stays put, and the avatar can't be dragged round (see turnable)
      cameraPanEnable: false,
      cameraZoomEnable: false,
      // calm, like an interviewer: mostly looking at you, small head movements, little shifting about
      avatarIdleEyeContact: 0.75,
      avatarSpeakingEyeContact: 0.85,
      avatarIdleHeadMove: 0.15,
      avatarSpeakingHeadMove: 0.3,
      modelMovementFactor: 0.4,        // (the body's idle swaying and pose changes, damped)
    });
    this.stayStill();
    this.ready = this.setAvatar(avatar);
    this.ready.catch(() => {});
    this.turnable();
  }

  // An interviewer sits still: TalkingHead's idle animations turn the whole body up to ±17° every few seconds,
  // shift between poses (weight on one hip, a side lean) every 5-30 s and wave the hands while talking. Here she
  // keeps one straight pose, her body only sways a little (BODY_SWAY of TalkingHead's amount), and her hands rest.
  // Blinking, breathing, eye contact and small head movements stay, so she still looks alive.
  stayStill(BODY_SWAY = 0.2) {
    const h = this.head;
    h.poseName = "straight";                                  // the first pose, before any animation
    h.speakWithHands = () => {};                              // no hand gestures with every sentence
    const scale = (v) => (Array.isArray(v) ? v.map((x, i) => (typeof x === "number" && i < 2 ? x * BODY_SWAY : x)) : v * BODY_SWAY);
    const calm = (node) => {                                  // bodyRotateX/Y/Z ranges, wherever they are in the anim
      if (!node || typeof node !== "object") return;
      for (const [k, v] of Object.entries(node)) {
        if (/^bodyRotate[XYZ]$/.test(k) && Array.isArray(v)) node[k] = v.map(scale);
        else if (typeof v === "object") calm(v);
      }
    };
    for (const mood of Object.values(h.animMoods || {})) {
      mood.anims = (mood.anims || []).map((a) =>
        a?.name === "pose" ? { name: "pose", delay: [5000, 30000], vs: { pose: ["straight"] } } : a);
      mood.anims.forEach((a) => { if (a?.name === "head") calm(a); });
    }
  }

  // (Off: DRAG_TO_TURN.) Drag left/right on the avatar to turn it around; the room stays still. When you let go it turns
  // back to face you after a moment (SPRING_DELAY_MS; set to Infinity to make it stay where you leave it).
  turnable() {
    const SPRING_DELAY_MS = 1500, SPEED = 0.01;   // SPEED: radians turned per pixel dragged
    let yaw = 0, dragging = false, lastX = 0, releasedAt = 0;
    const el = this.root;
    if (DRAG_TO_TURN) { el.style.cursor = "grab"; el.style.touchAction = "pan-y"; }
    if (DRAG_TO_TURN) el.addEventListener("pointerdown", (e) => {
      dragging = true; lastX = e.clientX; el.setPointerCapture(e.pointerId); el.style.cursor = "grabbing";
    });
    el.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      yaw += (e.clientX - lastX) * SPEED; lastX = e.clientX;
    });
    const up = () => { if (dragging) { dragging = false; releasedAt = performance.now(); el.style.cursor = "grab"; } };
    el.addEventListener("pointerup", up); el.addEventListener("pointercancel", up);
    const tick = () => {
      if (!dragging && yaw !== 0 && performance.now() - releasedAt > SPRING_DELAY_MS) {
        yaw *= 0.92;                                // ease back to facing the camera
        if (Math.abs(yaw) < 0.002) yaw = 0;
      }
      if (this.head.armature) this.head.armature.rotation.y = this.facing.turn + yaw;
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }

  // The avatar id: the server uses it to pick the name and voice.
  get which() { return this.id; }

  // Loads another avatar. Anything asked to speak meanwhile waits for it (see speakAudio), so a switch in
  // the middle of an answer doesn't lose the rest of the answer.
  setAvatar(id) {
    const preset = AVATARS[id] ? id : DEFAULT_AVATAR;
    this.stopSpeakingNow();   // the sentence being spoken is cut short; the next ones follow in the new voice
    this.id = preset;
    this.mood = AVATARS[preset].avatarMood || "neutral";   // showAvatar sets it from the preset
    clearTimeout(this.calmTimer);
    this.loading = this._load(preset).finally(() => { if (this.loadingId === preset) this.loading = null; });
    this.loadingId = preset;
    return this.loading;
  }

  async _load(preset) {
    const { label, licence, ...cfg } = AVATARS[preset];
    this.status.textContent = `Loading ${label}…`;
    try {
      await this.head.showAvatar({ ...cfg, lipsyncLang: "en" }, (ev) => {
        if (ev.lengthComputable) this.status.textContent = `Loading ${label}… ${Math.round(100 * ev.loaded / ev.total)}%`;
      });
      this.head.avatar.baseline ||= {};
      this.baseTilt = this.head.avatar.baseline.headRotateX || 0;   // this model's own head tilt (avatars.js)
      this.setFacing(this.facing);
      this.setView(this.view);               // frame this model (its height differs from the last one)
      this.setBackground(this.background);   // loading an avatar clears the 3D scene, so add the room again
      this.status.textContent = "";
    } catch (e) {
      this.status.textContent = `Couldn't load ${label}`;
      this.onError(e);
      throw e;
    }
  }

  // "room" / "office": a 3D room, lit with ROOM_LIGHTING (room.js). "photo:<file>": the photo, with the same room
  // lighting on the avatar. "plain": the dark backdrop with TalkingHead's default lights.
  setBackground(name) {
    this.background = known(name) ? name : "room";
    const photo = PHOTO.test(this.background);
    this.root.style.background = photo
      ? `center / cover no-repeat url("/static/avatar3d/backgrounds/${encodeURIComponent(this.background.slice(6))}"), #2a2e36` : "";
    const scene = this.head.scene;
    if (!scene) return;
    const old = scene.getObjectByName("background");
    if (old) scene.remove(old);
    const build = BUILDERS[this.background];
    if (build) { const bg = build(); bg.name = "background"; scene.add(bg); }
    if (this.head.armature) this.setView(this.view);   // (a photo changes the framing, see PHOTO_VIEW)
    this.applyLighting();
  }

  // Reactions from the answer: change mood (face and posture) and/or play a hand gesture.
  //   moods:    neutral happy sad angry fear disgust love
  //   gestures: handup index ok thumbup thumbdown shrug namaste
  react({ mood, gesture } = {}) {
    if (!this.head.armature) return;
    clearTimeout(this.calmTimer);
    if (mood && mood !== this.mood) {
      try { this.head.setMood(mood); this.mood = mood; } catch (e) { this.onError(e); }
    }
    if (gesture) {
      try { this.head.playGesture(gesture, 3, Math.random() < 0.5); } catch (e) { this.onError(e); }   // either hand
    }
  }

  // The interviewer's visible reaction, chosen by the model that hears the candidate's reply (server/ai/hear.py
  // EMOTE_RULE): none nod smile thinking thumbup ok index shrug handup. Acted with TalkingHead's own gestures and
  // animated emojis ("yes" is its nod). In a screening (screening = true) nothing that gives a grade away: a thumbs-up
  // or OK becomes a nod.
  emote(name, { screening = false } = {}) {
    if (!name || name === "none" || !this.head.armature) return;
    if (screening && (name === "thumbup" || name === "ok")) name = "nod";
    const [gesture, secs, mood] = {
      nod: ["yes", 1.6], smile: ["😊", 2.5, "happy"], thinking: ["🤔", 2.5],
      thumbup: ["thumbup", 2.5, "happy"], ok: ["ok", 2.5, "happy"], index: ["index", 2],
      shrug: ["shrug", 2, "happy"], handup: ["handup", 2.5, "happy"],
    }[name] || [];
    if (!gesture) return;
    clearTimeout(this.calmTimer);
    try {
      if (mood && mood !== this.mood) { this.head.setMood(mood); this.mood = mood; }
      this.head.playGesture(gesture, secs, Math.random() < 0.5);
    } catch (e) { this.onError(e); }
    this.calm(4000);
  }

  // After an answer: go back to the avatar's usual mood a few seconds later.
  calm(afterMs = 4000) {
    clearTimeout(this.calmTimer);
    this.calmTimer = setTimeout(() => this.react({ mood: AVATARS[this.id]?.avatarMood || "neutral" }), afterMs);
  }

  // The page's Avatar light and Room light sliders. Avatar light scales the lights; the room's colours are
  // scaled the other way to cancel that out, so the room only changes with Room light.
  setLight({ avatar = this.avatarLight, room = this.roomLight } = {}) {
    this.avatarLight = avatar; this.roomLight = room;
    this.applyLighting();
  }

  applyLighting() {
    const scene = this.head.scene;
    if (!scene) return;
    const bg = scene.getObjectByName("background");
    const base = bg || PHOTO.test(this.background) ? ROOM_LIGHTING : PLAIN_LIGHTING;
    const a = Math.max(this.avatarLight, 0.05);
    this.head.setLighting({ ...base,
      lightAmbientIntensity: base.lightAmbientIntensity * a, lightDirectIntensity: base.lightDirectIntensity * a });
    scene.environmentIntensity = a;   // TalkingHead's built-in studio reflection (1 = its default)
    bg?.traverse((o) => {
      for (const m of [].concat(o.material || [])) {
        if (!m.color) continue;
        m.userData.baseColor ||= m.color.clone();   // the colour as built, so repeated changes don't add up
        m.color.copy(m.userData.baseColor).multiplyScalar(this.roomLight / a);
      }
    });
  }

  setView(view) {
    this.view = view;
    const photo = PHOTO.test(this.background), shown = photo ? PHOTO_VIEW[view] || view : view;
    const opt = { cameraY: this.facing.cameraY, ...(photo && shown === "head" ? { cameraDistance: PHOTO_HEAD_BACK } : {}) };
    try { this.head.setView(shown, opt); } catch (e) { this.onError(e); }
  }

  // Straighten an avatar that doesn't face the camera properly (each model sits a little differently):
  //   turn    radians, body turned left (-) / right (+)
  //   tilt    radians added to the model's own head tilt: negative = chin up, positive = chin down
  //   cameraY camera height in TalkingHead's units: positive = lower camera, negative = higher (try ±0.3)
  setFacing({ turn = this.facing.turn, tilt = this.facing.tilt, cameraY = this.facing.cameraY } = {}) {
    const moved = cameraY !== this.facing.cameraY;
    this.facing = { turn, tilt, cameraY };
    if (!this.head.armature) return;
    this.head.avatar.baseline.headRotateX = (this.baseTilt || 0) + tilt;   // TalkingHead reads this every frame
    if (moved) this.setView(this.view);
  }

  // Browsers only allow audio after a click: resume TalkingHead's audio during the click.
  async unlock() {
    try { await this.head.audioCtx?.resume(); } catch { /* it tries again when it speaks */ }
  }

  setState(s) {
    this.state = s;
    if (!this.head.armature) return;
    if (s === "listening") this.head.lookAtCamera(800);   // looks at you while you talk
  }

  // arrayBuffer: WAV from /api/tts.  visemes: {v, t, d} from the X-Visemes header (or null).
  // text (optional): the words being said. Used when there are no visemes (e.g. a voice without mouth-shape
  // data): each word gets a slot in proportion to its length and TalkingHead works out the shapes from the text.
  async speakAudio(arrayBuffer, visemes, text = "") {
    this.stopPending();
    while (this.loading) { try { await this.loading; } catch { break; } }   // avatar still loading after a switch
    if (!this.head.armature) return { duration: 0, mouthChanges: null, lipSync: "no avatar" };
    const audio = await this.head.audioCtx.decodeAudioData(arrayBuffer.slice(0));
    const durMs = Math.round(audio.duration * 1000);
    const timed = !!(visemes && visemes.v && visemes.v.length);
    this.setState("speaking");
    const t0 = performance.now();
    const done = new Promise((resolve) => {
      const finish = () => { if (this.pending === finish) this.pending = null; clearTimeout(timer); resolve(); };
      const timer = setTimeout(finish, durMs + 2500);   // safety net if the end marker never fires
      this.pending = finish;
      const off = this.lipsyncOffsetMs;
      const msg = { audio, markers: [() => finish()], mtimes: [durMs] };
      // TalkingHead only reads visemes and markers when a words list is present, so pass an empty one.
      Object.assign(msg, { words: [], wtimes: [], wdurations: [] });
      if (timed) Object.assign(msg, { visemes: visemes.v, vtimes: visemes.t.map((t) => t + off), vdurations: visemes.d });
      else if (text.trim()) Object.assign(msg, wordTimings(text, durMs, off));
      this.head.speakAudio(msg);
    });
    await done;
    if (this.state === "speaking") this.setState("idle");
    return { duration: +((performance.now() - t0) / 1000).toFixed(2),
             mouthChanges: timed ? visemes.v.length : null, lipSync: timed ? "phonemes" : text.trim() ? "text" : "none" };
  }

  // Fallback when the server's voice fails: the browser's own voice, with TalkingHead's gestures but no lip sync.
  speakText(text) {
    this.stop();
    return new Promise((resolve) => {
      const u = new SpeechSynthesisUtterance(text);
      this.setState("speaking");
      try { this.head.speakWithHands(); } catch {}
      const end = () => { if (this.utt === u) this.utt = null; if (this.state === "speaking") this.setState("idle"); resolve(); };
      u.onend = end; u.onerror = end;
      this.utt = u; speechSynthesis.speak(u);
      setTimeout(end, 4000 + text.split(/\s+/).length * 450);   // some systems never fire onend
    });
  }

  stopPending() { const p = this.pending; this.pending = null; p?.(); }

  stopSpeakingNow() {
    try { this.head.stopSpeaking(); } catch {}
    this.head.animQueue = (this.head.animQueue || []).filter((x) => x.template?.name !== "markers");
    this.stopPending();
    if (this.utt) { this.utt = null; speechSynthesis.cancel(); }
  }

  stop() {
    this.stopSpeakingNow();
    if (this.state === "speaking") this.state = "idle";
  }
}