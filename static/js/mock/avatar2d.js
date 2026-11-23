// SVG mouth-swap avatar for the mock interviewer.
// One face, six mouth shapes (rest, closed, small, open, wide, o). While audio plays, its loudness picks
// the mouth (louder = more open); the balance of low vs. high frequencies picks round "o" vs. wide "ee".
// States (CSS classes on the <svg>): idle, speaking, listening (brows up, small nods), thinking (dots, eyes up).
//
//   import { Avatar } from "./avatar2d.js";
//   const av = new Avatar(document.getElementById("avatar"));
//   await av.unlock();                    // call once from a click (browsers block audio before a gesture)
//   await av.speakAudio(wavArrayBuffer);  // resolves when it finishes talking
//   await av.speakText("Hello");          // fallback: browser voice, approximate mouth movement
//   av.setState("listening"); av.stop();

const AVATAR_SVG = `
<svg class="av idle" viewBox="0 0 400 420" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Interviewer">
  <defs><clipPath id="av-clip"><circle cx="200" cy="210" r="200"/></clipPath></defs>
  <g clip-path="url(#av-clip)">
    <circle cx="200" cy="210" r="200" fill="#e7ecf8"/>
    <g class="av-body">
      <path d="M178 278 L178 326 Q200 342 222 326 L222 278 Z" fill="#d9a07c"/>
      <path d="M30 440 C42 352 108 318 200 318 C292 318 358 352 370 440 Z" fill="#2f3e5c"/>
      <path d="M166 321 L200 382 L234 321 Q200 334 166 321 Z" fill="#f4f6fb"/>
      <path d="M166 321 L200 382 L182 404 L148 332 Z" fill="#26324b"/>
      <path d="M234 321 L200 382 L218 404 L252 332 Z" fill="#26324b"/>
    </g>
    <g class="av-head">
      <ellipse cx="108" cy="205" rx="14" ry="22" fill="#e3ab86"/>
      <ellipse cx="292" cy="205" rx="14" ry="22" fill="#e3ab86"/>
      <ellipse cx="200" cy="195" rx="92" ry="108" fill="#efbf9b"/>
      <path d="M106 196 C96 112 148 68 205 70 C264 72 306 116 294 198 C288 162 272 132 242 120
               C212 140 158 142 128 126 C116 146 110 170 106 196 Z" fill="#3b2a20"/>
      <path class="av-brow" d="M148 162 Q167 151 186 159" stroke="#3b2a20" stroke-width="6" fill="none" stroke-linecap="round"/>
      <path class="av-brow" d="M214 159 Q233 151 252 162" stroke="#3b2a20" stroke-width="6" fill="none" stroke-linecap="round"/>
      <g class="av-eye">
        <ellipse cx="168" cy="190" rx="15" ry="10" fill="#fff"/>
        <g class="av-iris"><circle cx="168" cy="190" r="7" fill="#4a3426"/><circle cx="168" cy="190" r="3" fill="#111"/>
          <circle cx="170.5" cy="187.5" r="1.8" fill="#fff"/></g>
      </g>
      <g class="av-eye">
        <ellipse cx="232" cy="190" rx="15" ry="10" fill="#fff"/>
        <g class="av-iris"><circle cx="232" cy="190" r="7" fill="#4a3426"/><circle cx="232" cy="190" r="3" fill="#111"/>
          <circle cx="234.5" cy="187.5" r="1.8" fill="#fff"/></g>
      </g>
      <path d="M200 204 Q193 227 199 235 Q205 238 210 233" stroke="#c98c68" stroke-width="3.5" fill="none" stroke-linecap="round"/>
      <circle cx="148" cy="238" r="14" fill="#f1a98f" opacity=".35"/>
      <circle cx="252" cy="238" r="14" fill="#f1a98f" opacity=".35"/>
      <g class="av-mouth">
        <path data-m="rest" d="M180 258 Q200 272 220 258" stroke="#8f3b36" stroke-width="5" fill="none" stroke-linecap="round"/>
        <path data-m="closed" d="M182 262 Q200 266 218 262" stroke="#8f3b36" stroke-width="6" fill="none" stroke-linecap="round"/>
        <path data-m="small" d="M184 259 Q200 254 216 259 Q200 273 184 259 Z" fill="#5a1f1f" stroke="#8f3b36" stroke-width="3" stroke-linejoin="round"/>
        <g data-m="open">
          <path d="M180 256 Q200 248 220 256 Q216 284 200 286 Q184 284 180 256 Z" fill="#5a1f1f" stroke="#8f3b36" stroke-width="3" stroke-linejoin="round"/>
          <path d="M185 257 Q200 252 215 257 L214 262 Q200 259 186 262 Z" fill="#fff"/>
          <ellipse cx="200" cy="279" rx="10" ry="5" fill="#c4545a"/>
        </g>
        <g data-m="wide">
          <path d="M175 258 Q200 252 225 258 Q200 277 175 258 Z" fill="#5a1f1f" stroke="#8f3b36" stroke-width="3" stroke-linejoin="round"/>
          <path d="M182 258.5 Q200 255 218 258.5 L217 262 Q200 260 183 262 Z" fill="#fff"/>
        </g>
        <ellipse data-m="o" cx="200" cy="266" rx="10" ry="13" fill="#5a1f1f" stroke="#8f3b36" stroke-width="3"/>
      </g>
    </g>
    <g class="av-think" fill="#fff" stroke="#c7d1ea" stroke-width="2">
      <circle cx="300" cy="92" r="7"/><circle cx="324" cy="70" r="9"/><circle cx="352" cy="46" r="12"/>
    </g>
  </g>
</svg>`;

class Avatar {
  constructor(el) {
    el.innerHTML = AVATAR_SVG;
    this.svg = el.querySelector("svg");
    this.mouths = Object.fromEntries([...this.svg.querySelectorAll("[data-m]")].map((n) => [n.dataset.m, n]));
    this.irises = [...this.svg.querySelectorAll(".av-iris")];
    this.state = "idle"; this.shape = null; this.ctx = null; this.src = null; this.utt = null;
    this.setMouth("rest");
    this._blink();
    setInterval(() => {  // small eye movements so the face never looks frozen
      if (this.state === "idle") this.look((Math.random() - 0.5) * 6, (Math.random() - 0.5) * 3);
      else if (this.state === "speaking") this.look((Math.random() - 0.5) * 3, 0);
    }, 1800);
  }

  unlock() { this.ctx ||= new AudioContext(); return this.ctx.resume(); }

  setState(s) {
    this.svg.classList.remove(this.state); this.state = s; this.svg.classList.add(s);
    if (s === "thinking") this.look(-4, -4); else if (s === "listening") this.look(0, 0);
  }

  setMouth(m) {
    if (m === this.shape) return;
    if (this.shape) this.mouths[this.shape].classList.remove("on");
    this.mouths[m].classList.add("on"); this.shape = m;
  }

  look(x, y) { this.irises.forEach((i) => i.setAttribute("transform", `translate(${x} ${y})`)); }

  _blink() {
    this.svg.classList.add("blink");
    setTimeout(() => this.svg.classList.remove("blink"), 130);
    setTimeout(() => this._blink(), 2200 + Math.random() * 4000);
  }

  // Plays WAV/MP3 bytes and drives the mouth from the audio itself. Resolves when playback ends (or stop()).
  async speakAudio(arrayBuffer) {
    await this.unlock();
    const buf = await this.ctx.decodeAudioData(arrayBuffer.slice(0));
    this.stop();
    const src = this.ctx.createBufferSource(); src.buffer = buf;
    const an = this.ctx.createAnalyser(); an.fftSize = 1024; an.smoothingTimeConstant = 0.5;
    src.connect(an); an.connect(this.ctx.destination);
    this.src = src; this.setState("speaking");
    const time = new Float32Array(an.fftSize), freq = new Uint8Array(an.frequencyBinCount);
    const hz = this.ctx.sampleRate / an.fftSize;
    const lowEnd = Math.max(2, Math.round(900 / hz)), midEnd = Math.round(3000 / hz);
    let env = 0, peak = 0.08, last = 0;
    const ended = new Promise((r) => (src.onended = r));
    const frame = (now) => {
      if (this.src !== src) return;
      an.getFloatTimeDomainData(time);
      let sum = 0; for (const v of time) sum += v * v;
      env = Math.max(Math.sqrt(sum / time.length), env * 0.82);  // fast attack, slower release
      peak = Math.max(peak * 0.995, env);                           // adapts to how loud this voice is
      const lvl = env / peak;
      if (now - last > 65) {  // ~15 mouth changes per second max, so it doesn't flicker
        last = now;
        let m;
        if (lvl < 0.12) m = "closed";
        else if (lvl < 0.45) m = "small";
        else {
          an.getByteFrequencyData(freq);
          let lo = 0, hi = 0;
          for (let i = 1; i < lowEnd; i++) lo += freq[i];
          for (let i = lowEnd; i < midEnd; i++) hi += freq[i];
          lo /= lowEnd - 1; hi /= midEnd - lowEnd;
          m = lo > hi * 2.2 ? "o" : hi > lo * 0.7 ? "wide" : "open";
        }
        this.setMouth(m);
      }
      requestAnimationFrame(frame);
    };
    src.start(); requestAnimationFrame(frame);
    await ended;
    if (this.src === src) this._done();
  }

  // Fallback when no audio file is available: the browser's own voice. The mouth can't follow that audio,
  // so it pulses on each word the browser reports (or flaps steadily if the voice reports none).
  speakText(text) {
    this.stop();
    return new Promise((resolve) => {
      const u = new SpeechSynthesisUtterance(text);
      const v = speechSynthesis.getVoices().find((x) => /^en[-_]/i.test(x.lang) && /Google|Natural|Samantha|Daniel/.test(x.name));
      if (v) u.voice = v;
      let pulse = 0, words = false;
      u.onboundary = () => { words = true; pulse = 1; };
      this.setState("speaking");
      const tick = setInterval(() => {
        pulse = words ? pulse * 0.6 : Math.random();
        this.setMouth(pulse > 0.7 ? (Math.random() < 0.3 ? "o" : "open") : pulse > 0.4 ? (Math.random() < 0.5 ? "wide" : "small")
          : pulse > 0.15 ? "small" : "closed");
      }, 90);
      let over = false;
      const end = () => { if (over) return; over = true; clearInterval(tick); clearTimeout(guard); if (this.utt === u) { this.utt = null; speechSynthesis.cancel(); this._done(); } resolve(); };
      const guard = setTimeout(end, 4000 + text.split(/\s+/).length * 450);  // some systems never fire onend
      u.onend = end; u.onerror = end;
      this.utt = u; speechSynthesis.speak(u);
    });
  }

  stop() {
    if (this.src) { const s = this.src; this.src = null; try { s.stop(); } catch {} }
    if (this.utt) { this.utt = null; speechSynthesis.cancel(); }
    this._done();
  }

  _done() { this.setMouth("rest"); if (this.state === "speaking") this.setState("idle"); }
}

export { Avatar };
