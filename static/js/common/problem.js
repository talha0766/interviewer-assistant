// A coding problem's text -> readable HTML: the title, the statement in paragraphs, its numbered steps as a list,
// code (```fences``` and `inline`) as code, and the Examples / Constraints / Signature sections as headed lists.
// Used on the candidate's screen and in the workspace. The text is escaped first: nothing in it runs as HTML.
import { esc } from "./dom.js";

const HEADS = /\b(Examples?|Constraints|Function [Ss]ignature|Signature|Notes?|Follow[- ]up)\s*:/g;

export function problemHTML(text) {
  const codes = [];
  let t = String(text || "").replace(/\r/g, "")
    .replace(/```[\w+-]*\s*\n?([\s\S]*?)```/g, (_, code) => `\n\u0000${codes.push(code.replace(/^\n+|\s+$/g, "")) - 1}\u0000\n`);
  t = t.replace(HEADS, "\n§$1:\n");                                  // each section heading on its own line
  if (/(^|\s)1\.\s/.test(t) && /\s2\.\s/.test(t))                   // steps run together in one paragraph: one a line
    t = t.replace(/(\S)\s+(\d{1,2})\.\s+(?=\S)/g, "$1\n$2. ");
  t = t.split(/\n(?=§)/).map((part) => /^§(Examples?|Constraints|Notes?)/.test(part)   // list items run together
    ? part.replace(/\s+-\s+(?=\S)/g, "\n- ") : part).join("\n");

  const out = [];
  let list = null;                                                   // the open <ol> / <ul>, if any
  const close = () => { if (list) { out.push(`</${list}>`); list = null; } };
  const inline = (s) => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>");
  for (const raw of t.split("\n")) {
    const line = raw.trimEnd();
    if (!line.trim()) { close(); continue; }
    let m;
    if ((m = line.match(/^\u0000(\d+)\u0000$/))) { close(); out.push(`<pre class="pb-code"><code>${esc(codes[+m[1]])}</code></pre>`); }
    else if ((m = line.match(/^§(.+):$/))) { close(); out.push(`<div class="pb-h">${esc(m[1])}</div>`); }
    else if (!out.length && /^Coding problem/i.test(line)) out.push(`<div class="pb-title">${inline(line)}</div>`);
    else if ((m = line.match(/^\s*(\d{1,2})\.\s+(.*)$/))) {
      if (list !== "ol") { close(); out.push("<ol>"); list = "ol"; }
      out.push(`<li>${inline(m[2])}</li>`);
    } else if ((m = line.match(/^\s*[-*]\s+(.*)$/))) {
      if (list !== "ul") { close(); out.push("<ul>"); list = "ul"; }
      out.push(`<li>${inline(m[1]).replace(/\s+(Output|Explanation)\s*:/g, "<br>$1:")}</li>`);   // an example: one part a line
    } else if (list && /^\s{2,}\S/.test(raw)) {                        // "  Output: ..." under an example
      out[out.length - 1] = out[out.length - 1].replace(/<\/li>$/, `<br>${inline(line.trim())}</li>`);
    } else if (/^(def|class|function|public|int|func)\b|[{};]\s*$/.test(line.trim()) || /^\s{4}/.test(line)) {
      close(); out.push(`<pre class="pb-code"><code>${esc(line.trim())}</code></pre>`);
    } else { close(); out.push(`<p>${inline(line)}</p>`); }
  }
  close();
  return out.join("").replace(/<\/code><\/pre><pre class="pb-code"><code>/g, "\n");   // (one code block, not a block a line)
}
