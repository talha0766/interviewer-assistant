// The interviewer as a name card: used inside the meeting bot instead of a 3D person, because the bot's browser
// is too slow to draw 3D smoothly. Initials in a circle, the name below, and a ring that glows while speaking.
// Nothing is drawn frame by frame: the glow is a CSS animation (mock.css, ".nc").
// Same interface as the 2D cartoon (avatar2d.js): unlock(), setState(), speakAudio(), speakText(), stop().
//
//   const av = new NameCard(document.getElementById("avatar"), "Sofia");

const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const initials = (name) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "AI";

class NameCard {
  constructor(el, name) {
    name = name || "Interviewer";
    el.innerHTML = `
<svg class="nc idle" viewBox="0 0 400 460" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="${esc(name)}">
  <defs><linearGradient id="nc-g" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#4f7cff"/><stop offset="1" stop-color="#7a4fd6"/></linearGradient></defs>
  <circle class="nc-glow" cx="200" cy="190" r="150"/>
  <circle class="nc-ring" cx="200" cy="190" r="150"/>
  <circle cx="200" cy="190" r="138" fill="url(#nc-g)"/>
  <text x="200" y="190" class="nc-init" text-anchor="middle" dominant-baseline="central">${esc(initials(name))}</text>
  <text x="200" y="400" class="nc-name" text-anchor="middle">${esc(name)}</text>
  <text x="200" y="440" class="nc-role" text-anchor="middle">Interviewer</text>
</svg>`;
    this.svg = el.querySelector("svg");
    this.state = "idle"; this.ctx = null; this.src = null; this.utt = null;
  }

  unlock() { this.ctx ||= new AudioContext(); return this.ctx.resume(); }

  setState(s) { this.svg.classList.remove(this.state); this.state = s; this.svg.classList.add(s); }

  // Plays WAV/MP3 bytes. Resolves when playback ends (or stop()). Mouth shapes (visemes) aren't needed here.
  async speakAudio(arrayBuffer) {
    await this.unlock();
    const buf = await this.ctx.decodeAudioData(arrayBuffer.slice(0));
    this.stop();
    const src = this.ctx.createBufferSource(); src.buffer = buf; src.connect(this.ctx.destination);
    this.src = src;
    const ended = new Promise((r) => (src.onended = r));
    src.start(); this.setState("speaking");
    await ended;
    if (this.src === src) this._done();
  }

  // Fallback: the browser's own voice.
  speakText(text) {
    this.stop();
    return new Promise((resolve) => {
      const u = new SpeechSynthesisUtterance(text);
      let over = false;
      const end = () => { if (over) return; over = true; clearTimeout(guard); if (this.utt === u) { this.utt = null; speechSynthesis.cancel(); this._done(); } resolve(); };
      const guard = setTimeout(end, 4000 + text.split(/\s+/).length * 450);   // some systems never fire onend
      u.onend = end; u.onerror = end;
      this.utt = u; this.setState("speaking"); speechSynthesis.speak(u);
    });
  }

  stop() {
    if (this.src) { const s = this.src; this.src = null; try { s.stop(); } catch {} }
    if (this.utt) { this.utt = null; speechSynthesis.cancel(); }
    this._done();
  }

  _done() { if (this.state === "speaking") this.setState("idle"); }
}

export { NameCard };
