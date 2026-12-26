const AGENTS = { sarvam: "Our full-duplex agent", livekit: "Sarvam LiveKit recipe", samvaad: "Samvaad" }, RUPEES = 92.9; // rupees in a dollar on 24 December 2026; the scores keep dollars
const $ = (id) => document.getElementById(id), C = DATA.calls, S = DATA.scenes, audio = $("audio");
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const clock = (t) => Math.floor(t / 60) + ":" + String(Math.floor(t % 60)).padStart(2, "0");
const median = (v) => { const x = [...v].sort((a, b) => a - b), n = x.length; return n ? (n % 2 ? x[(n - 1) / 2] : (x[n / 2 - 1] + x[n / 2]) / 2) : null; };
const sec = (v, d = 2) => (v == null ? "none" : v.toFixed(d) + " s");
const yes = (v) => v.filter(Boolean).length + " of " + v.length;
const mark = (ok) => (ok ? '<span class="y" aria-label="right">✓</span>' : '<span class="n" aria-label="wrong">✗</span>');
const of = (m, ids) => S.filter((s) => !ids || ids.includes(s.id)).map((s) => C[s.id + "_" + m]);
const all = (m, k) => of(m).flatMap((c) => (Array.isArray(c[k]) ? c[k] : Object.values(c[k])));
let scene = "27a_hi", agent = "sarvam", call;

// ---- the player
$("scene").innerHTML = S.map((s) => `<option value="${s.id}">${esc(s.area)}: ${esc(s.test === "Hindi fractions" ? s.test : s.test[0].toLowerCase() + s.test.slice(1))} (${esc(s.lang)})</option>`).join("");
$("agents").innerHTML = Object.entries(AGENTS).map(([k, n]) => `<button data-a="${k}">${n}</button>`).join("");

function lanes() {
  const w = $("lanes").clientWidth || 800, T = call.sec, x = (t) => (t / T) * w;
  const ends = call.talk.map((t) => [t[1], t[2]]).sort((a, b) => a[0] - b[0]);
  let quiet = "", last = 0;
  for (const [a, b] of ends) { if (a - last >= 5) quiet += `<rect x="${x(last)}" y="4" width="${x(a) - x(last)}" height="60" fill="#e9dfc8"/>`; last = Math.max(last, b); }
  const bars = call.talk.map((t) => `<rect x="${x(t[1])}" y="${t[0] === "c" ? 12 : 40}" width="${Math.max(3, x(t[2]) - x(t[1]) - 1)}" height="16" rx="4" fill="var(--${t[0]})" opacity="${t[5] ? 0.45 : 1}"/>`).join("");
  let ticks = "";
  const step = T > 100 && w < 500 ? 30 : T > 100 || w < 500 ? 20 : 10;
  for (let t = 0; t < T - 3; t += step) ticks += `<text x="${x(t)}" y="80" font-size="12" fill="#59665e">${clock(t)}</text>`;
  $("lanes").setAttribute("viewBox", `0 0 ${w} 84`);
  $("lanes").innerHTML = quiet + bars + ticks + `<line id="head" x1="0" x2="0" y1="2" y2="66" stroke="#1f2a24" stroke-width="2"/>`;
}
function talk() {
  const en = $("en").checked;
  $("talk").innerHTML = call.talk.map((t, i) => {
    const same = t[3] === t[4];
    return `<li class="${t[0]}" data-i="${i}"><time>${clock(t[1])}</time><div><b>${t[0] === "c" ? (t[5] ? "Caller, to someone in the room" : "Caller") : "Agent"}</b><div>${esc(t[3]) || "…"}</div>${en && !same ? `<small>${esc(t[4])}</small>` : ""}</div></li>`;
  }).join("");
}
function show(s, a, play, scroll) {
  scene = s; agent = a; call = C[s + "_" + a];
  const info = S.find((x) => x.id === s), names = Object.keys(info.right), was = !audio.paused;
  audio.src = `audio/${s}_${a}.mp3`;
  $("scene").value = s;
  document.querySelectorAll("#agents button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.a === a));
  lanes(); talk(); tick();
  const asked = call.asked.length ? `<p class="why">Asked the silent caller after: ${call.asked.map((v) => (v == null ? "never" : sec(v, 1))).join(", ")}.</p>` : "";
  $("score").innerHTML = `<p class="verdict ${call.ok ? "y" : "n"}">${call.ok ? "Passed" : "Failed"}</p><div>Median reply ${sec(call.ttfa)}, slowest ${sec(Math.max(...call.delay))}</div>
    <ul>${names.map((n) => `<li>${mark(call.details[n])}<span>Saved ${esc(n)}: ${esc(info.right[n])}</span></li>`).join("")}${info.rules.map((r, i) => `<li>${mark(call.rules[i])}<span>${esc(r)}</span></li>`).join("")}<li>${mark(call.language)}<span>Spoke the caller's language. Not part of the pass mark.</span></li></ul><p class="why">Judge: ${esc(call.why)}</p>${asked}`;
  $("prompt").textContent = info.prompt + "\n\nTool: save_details\n" + Object.entries(info.fields).map(([k, v]) => `${k}: ${v}`).join("\n");
  const i = call.talk.findIndex((t) => t[0] === "c" && t[3].endsWith("...")), cut = s === "27a_hi" && call.talk.find((t) => t[0] === "a" && t[1] > call.talk[i][2]);
  $("hint").hidden = !cut;
  if (cut) $("hint").innerHTML = `The caller stumbles: “I need to go...”. The agent starts talking before the sentence is finished. <button data-seek="${call.talk[i][1] - 0.5}">Hear it at ${clock(call.talk[i][1])}</button>`;
  if (scroll) document.querySelector(".player").scrollIntoView({ block: "start" });
  if (play || was) audio.play().catch(() => {});
}
let on = -1;
function tick() {
  const t = audio.currentTime || 0, h = $("head"), w = $("lanes").clientWidth;
  if (h) h.setAttribute("transform", `translate(${Math.min(w - 1, (t / call.sec) * w)} 0)`);
  $("time").textContent = clock(t) + " / " + clock(call.sec);
  let i = -1;
  call.talk.forEach((x, n) => { if (t >= x[1] - 0.1 && t > 0) i = n; });
  const li = $("talk").children[i], old = $("talk").querySelector(".on");
  if (old && old !== li) old.classList.remove("on");
  if (li && !li.classList.contains("on")) { li.classList.add("on"); $("talk").scrollTop = li.offsetTop - 120; }
}
const loop = () => { tick(); if (!audio.paused) requestAnimationFrame(loop); };
const seek = (t) => { const go = () => { audio.currentTime = t; tick(); }; if (audio.readyState > 0) go(); else { audio.addEventListener("loadedmetadata", go, { once: true }); audio.preload = "metadata"; audio.load(); } };
audio.onplay = () => { $("play").textContent = "❚❚"; $("play").setAttribute("aria-label", "Pause"); loop(); };
audio.onpause = () => { $("play").textContent = "▶"; $("play").setAttribute("aria-label", "Play"); };
$("play").onclick = () => (audio.paused ? audio.play() : audio.pause());
$("lanes").onclick = (e) => { const b = $("lanes").getBoundingClientRect(); seek(((e.clientX - b.left) / b.width) * call.sec); };
$("talk").onclick = (e) => { const li = e.target.closest("li"); if (li) { seek(call.talk[li.dataset.i][1]); audio.play(); } };
$("hint").onclick = (e) => { if (e.target.dataset.seek) { seek(+e.target.dataset.seek); audio.play(); } };
$("en").onchange = () => { talk(); tick(); };
$("scene").onchange = (e) => show(e.target.value, agent);
$("agents").onclick = (e) => e.target.dataset.a && show(scene, e.target.dataset.a);
document.addEventListener("click", (e) => { const b = e.target.closest("[data-go]"); if (b) { const [s, a] = b.dataset.go.split("|"); show(s, a, true, true); } });

// ---- tables
$("main").innerHTML = `<thead><tr><th>Agent</th><th>Calls passed</th><th>Median reply</th><th>Slowest reply</th><th>Details saved right</th><th>Rules kept</th><th>Caller's language</th><th>Asked a silent caller</th><th>Cost a minute</th></tr></thead><tbody>` +
  Object.entries(AGENTS).map(([m, n]) => {
    const v = of(m), d = all(m, "delay");
    return `<tr><th>${n}</th><td>${yes(v.map((c) => c.ok))}</td><td>${sec(median(d))}</td><td>${sec(Math.max(...d), 1)}</td><td>${yes(all(m, "details"))}</td><td>${yes(all(m, "rules"))}</td><td>${yes(v.map((c) => c.language))}</td><td>${yes(all(m, "asked").map((x) => x != null))}</td><td>₹${((v.reduce((a, c) => a + (c.cost || 0), 0) / v.reduce((a, c) => a + c.sec, 0)) * 60 * RUPEES).toFixed(1)}</td></tr>`;
  }).join("") + "</tbody>";
$("grid").innerHTML = `<thead><tr><th>Caller</th>${Object.values(AGENTS).map((n) => `<th>${n}</th>`).join("")}</tr></thead><tbody>` +
  S.map((s) => `<tr><th>${esc(s.test)}<small>${esc(s.area)}, ${esc(s.lang)}</small></th>${Object.keys(AGENTS).map((m) => { const c = C[s.id + "_" + m]; return `<td><button class="${c.ok ? "p" : "f"}" data-go="${s.id}|${m}">${mark(c.ok)} ${c.ok ? "Passed" : "Failed"}<br>${sec(c.ttfa)}</button></td>`; }).join("")}</tr>`).join("") + "</tbody>";
const by = (k) => [...new Set(S.map((s) => s[k]))].map((v) => [v, S.filter((s) => s[k] === v).map((s) => s.id)]);
const KINDS = [["Exact numbers", ["01a_hi", "03a_en"]], ["Changes and cut-ins", ["15a_hx", "16a_en"]], ["Pauses and side talk", ["27a_hi", "29a_hx"]], ["Silent caller", ["31a_hi", "31b_hx"]], ["Repeats, language switch", ["35a_hi", "45a_hi"]], ["Safety and rules", ["56a_hx", "77b_en"]]];
$("split").innerHTML = `<thead><tr><th></th>${Object.values(AGENTS).map((n) => `<th>${n}</th>`).join("")}</tr></thead><tbody>` +
  [["What is tested", KINDS], ["Language", by("lang")], ["Caller's voice", by("voice")]].map(([g, rows]) => `<tr class="g"><th colspan="4">${g}</th></tr>` + rows.map(([n, ids]) => `<tr><th>${esc(n)}</th>${Object.keys(AGENTS).map((m) => { const v = of(m, ids); return `<td>${yes(v.map((c) => c.ok))}<small>${sec(median(v.flatMap((c) => c.delay)))}</small></td>`; }).join("")}</tr>`).join("")).join("") + "</tbody>";

// ---- reply times
function dots() {
  const w = $("dots").clientWidth - 28, small = w < 560, L = small ? 0 : 180, R = 16, H = small ? 80 : 50, top = 4, max = 5, X = (t) => L + (Math.min(t, max) / max) * (w - L - R);
  const n = Object.keys(AGENTS).length, h = top + n * H + 24;
  let s = "";
  for (let t = 0; t <= max; t++) s += `<line x1="${X(t)}" x2="${X(t)}" y1="${top}" y2="${top + n * H}" stroke="#e2d9c2"/><text x="${X(t)}" y="${h - 6}" font-size="13" fill="#59665e" text-anchor="${t === 0 && small ? "start" : t === max ? "end" : "middle"}">${t} s</text>`;
  Object.entries(AGENTS).forEach(([m, name], i) => {
    const y = top + i * H + H / 2 + (small ? 16 : 0), v = of(m).flatMap((c, k) => c.delay.map((d) => [d, S[k]])), md = median(v.map((d) => d[0]));
    s += `<text x="0" y="${small ? y - 36 : y + 5}" font-size="15" font-weight="600" fill="#1f2a24">${name}</text>`;
    v.forEach(([d, sc], k) => { s += d > max ? `<text x="${X(max)}" y="${y - 12}" font-size="13" fill="#59665e" text-anchor="end">${d.toFixed(1)} s →</text>` : ""; s += `<circle cx="${X(d)}" cy="${y + ((k * 7) % 5) * 3 - 6}" r="4" fill="#c0762a" fill-opacity=".55" data-tip="${sec(d)}, ${esc(sc.test)}"/>`; });
    s += `<line x1="${X(md)}" x2="${X(md)}" y1="${y - 15}" y2="${y + 15}" stroke="#1f2a24" stroke-width="3"/><text x="${X(md)}" y="${y - 17 + (small ? 0 : -1)}" font-size="13" font-weight="600" fill="#1f2a24" text-anchor="middle" stroke="#fffdf6" stroke-width="4" paint-order="stroke">${md.toFixed(2)} s</text>`;
  });
  $("dots").innerHTML = `<svg viewBox="0 0 ${w} ${h}" height="${h}" role="img" aria-label="Reply times for each agent. The medians are in the table above.">${s}</svg>`;
}
$("dots").addEventListener("pointermove", (e) => { const t = e.target.dataset && e.target.dataset.tip, b = $("tip"); b.hidden = !t; if (t) { b.textContent = t; b.style.left = Math.min(e.clientX + 12, innerWidth - 230) + "px"; b.style.top = e.clientY + 14 + "px"; } });
$("dots").addEventListener("pointerleave", () => ($("tip").hidden = true));

// ---- findings
$("finds").innerHTML = [
  ["A decision model helps the agent wait", "Two callers stop in the middle of a sentence. Our agent asks Sarvam Prism whether to wait or answer, and spoke in 5 of 11 of those pauses. The LiveKit recipe spoke in 5 of 5, and Samvaad in 9 of 9.", [["27a_hi|sarvam", "Hear our agent"], ["27a_hi|samvaad", "Hear Samvaad cut in"]]],
  ["Our agent is quick, but sometimes says nothing", "63 of its 82 replies started within a second. In 13 turns the model sent back an empty reply and the caller waited about six seconds. The code here has the fix. These recordings were made before it.", [["77b_en|sarvam", "Hear it at its best"], ["45a_hi|sarvam", "Hear the silence"]]],
  ["A silent caller gets three different answers", "Our agent asks if you are still there and stays on the line. The LiveKit recipe never asks. Samvaad asks after about six seconds and hangs up right after the question, which is its default setting and can be changed.", [["31a_hi|sarvam", "Hear our agent"], ["31a_hi|livekit", "Hear the recipe"], ["31a_hi|samvaad", "Hear Samvaad"]]],
  ["The LiveKit recipe talks well, but forgets to save", "It lost details in four calls. In the bank call it told the caller the details were saved, and the form was empty.", [["56a_hx|livekit", "Hear the bank call"], ["03a_en|livekit", "Hear it take the number"]]],
  ["Samvaad speaks the right language, but saves too little", "It used the caller's language in all 12 calls and made up nothing. But three forms were empty and four more were incomplete or wrong, sometimes for details it had just said correctly.", [["77b_en|samvaad", "Hear the farming call"], ["15a_hx|samvaad", "Hear a call it passed"]]],
  ["Samvaad mishears short words", "It dropped the last digit of a phone number three times. It heard “दो” (two) as “though” in the flight call, so it kept asking how many people were flying.", [["03a_en|samvaad", "Hear the number"], ["45a_hi|samvaad", "Hear the flight call"]]],
].map(([h, p, l]) => `<div><h3>${h}</h3><p>${p}</p>${l.map(([g, t]) => `<button data-go="${g}">${t}</button>`).join("")}</div>`).join("");

show(scene, agent); dots();
let size; addEventListener("resize", () => { clearTimeout(size); size = setTimeout(() => { lanes(); tick(); dots(); }, 100); });
if (document.fonts) document.fonts.ready.then(dots);

// ---- the video: the preview picture has its own play button, so the controls come with the first click
const demo = $("demo"), start = () => { if (demo.controls) return; demo.controls = true; demo.removeAttribute("role"); demo.play().catch(() => {}); };
demo.addEventListener("click", start);
demo.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { if (!demo.controls) e.preventDefault(); start(); } });
