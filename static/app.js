// Gardi rider app. One answer, right now: which coach has space.
const $ = (id) => document.getElementById(id);
const C = { green: "#22e07a", yellow: "#ffd400", orange: "#ff8a00", hot: "#ff5a00", none: "#3a3a3a" };
const LVL = { comfortable: C.green, moderate: C.yellow, busy: C.orange, crowded: C.hot };
const loadColor = (p) => p == null ? C.none : p >= 100 ? C.hot : p >= 80 ? C.orange : p >= 50 ? C.yellow : C.green;
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const fmtB = (b) => b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : (b / 1e3).toFixed(0) + " KB";
const clock = (h) => `${String(Math.floor(h)).padStart(2, "0")}:${String(Math.round((h % 1) * 60)).padStart(2, "0")}`;
const S = { meta: null, snap: null, station: "Baner", to: "Hinjewadi", dir: "maan" };
const idx = (name) => S.meta.stations.indexOf(name);
// direction comes from the trip: Civil Court has the higher index
const dirOf = (a, b) => (idx(b) > idx(a) ? "civil" : "maan");
// works at the site root and under a prefix such as how2me.me/gardi/
const ROOT = location.pathname.replace(/[^/]*$/, "").replace(/\/$/, "");
let BASE = ROOT, EDGE = false;

function toast(m) { const t = $("toast"); t.textContent = m; t.style.display = "block"; clearTimeout(t._h); t._h = setTimeout(() => (t.style.display = "none"), 6000); }
async function api(path, opts = {}) {
  const r = await fetch(BASE + path, { headers: opts.body && !(opts.body instanceof FormData) ? { "content-type": "application/json" } : {}, ...opts });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || r.statusText);
  return j;
}
async function busy(btn, fn, label = "") {
  const old = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spin"></span>${label}`;
  try { await fn(); } catch (e) { toast(e.message); } finally { btn.disabled = false; btn.innerHTML = old; }
}

// ------------------------------------------------------------ the answer: which coach to board
async function loadOcc() {
  const st = S.station, dir = S.dir;
  try {
    const r = await api(`/api/public/occupancy?station=${encodeURIComponent(st)}&direction=${dir}`);
    // a hidden coach has fewer than k reports, so it is nearly empty: the best choice
    const empty = r.coaches.find((c) => c.suppressed);
    const known = r.coaches.filter((c) => !c.suppressed);
    const best = empty || (known.length ? known.reduce((a, b) => (a.load_pct <= b.load_pct ? a : b)) : null);
    const label = (c) => c.coach.replace(" (women)", "");
    const col = (c) => (c.suppressed ? C.green : loadColor(c.load_pct));
    $("occ").innerHTML = best ? `
      <div class="k">Board</div>
      <div class="coach-big" style="color:${col(best)}">${esc(label(best))}</div>
      <div class="sub">${best.suppressed ? "almost empty" : best.load_pct + "% full"}${best.coach.includes("women") ? " · women's coach" : ""}</div>
      ${best.coach.includes("women") ? (() => { const g = [...r.coaches.slice(1)].sort((a, b) => (a.suppressed ? 0 : a.load_pct) - (b.suppressed ? 0 : b.load_pct))[0]; return `<div class="else">Everyone else: <b style="color:${col(g)}">${esc(g.coach)}</b> · ${g.suppressed ? "almost empty" : g.load_pct + "% full"}</div>`; })() : ""}
      <div class="next">Trains towards ${dir === "maan" ? "Maan" : "Civil Court"}: ${r.next.slice(0, 3).join(" · ") || "—"}</div>
      <div class="mini">${r.coaches.map((c) => `<div class="${c === best ? "best" : ""}">${esc(label(c))}<b style="color:${col(c)}">${c.suppressed ? "empty" : c.load_pct + "%"}</b></div>`).join("")}</div>
      <div class="tip" id="tip"><span class="spark">✦</span><span class="mut">Gemini is checking your route…</span></div>`
      : `<div class="skeleton">No data yet</div>`;
    if (best) loadTip(st, dir, S.to);
  } catch (e) { $("occ").innerHTML = `<p class="mut">${esc(e.message)}</p>`; }
}

async function loadTip(st, dir, to) {
  try {
    const t = await api(`/api/rider/tip?station=${encodeURIComponent(st)}&direction=${dir}&to=${encodeURIComponent(to)}`);
    if (st !== S.station || dir !== S.dir || !$("tip")) return;
    $("tip").innerHTML = `<span class="spark">✦</span><span>${esc(t.tip)}</span>`;
  } catch { $("tip")?.remove(); }
}

function setTrip(from, to) {
  if (from === to) to = S.station === from ? S.to : S.station; // never the same station twice
  if (from === to) to = S.meta.stations[idx(from) > 0 ? idx(from) - 1 : 1];
  S.station = from; S.to = to; S.dir = dirOf(from, to);
  $("st").value = from; $("to").value = to;
  $("ans").innerHTML = ""; $("q").placeholder = `Ask about ${from} → ${to}`; renderMap(); loadOcc();
}

// ------------------------------------------------------------ crowd along the line (tap a station to pick it)
function renderMap() {
  const s = S.snap; if (!s) return;
  const W = 1000, X0 = 30, dx = (W - 2 * X0) / (s.stations.length - 1), Y = 62, last = s.stations.length - 1;
  const si = s.stations.findIndex((x) => x.name === S.station), ti = s.stations.findIndex((x) => x.name === S.to);
  // % labels: your station, then the hottest stations, never two within 2 stops of each other
  const pick = si >= 0 ? [si] : [];
  s.stations.map((x, i) => [x.forecast_15m_pct, i]).filter(([p]) => p >= 100).sort((a, b) => b[0] - a[0])
    .forEach(([, i]) => { if (pick.length < 3 && pick.every((j) => Math.abs(j - i) > 2)) pick.push(i); });
  let g = `<defs><filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="5"/></filter></defs>`;
  g += `<line x1="${X0}" y1="${Y}" x2="${W - X0}" y2="${Y}" stroke="#ffffff" stroke-width="4" stroke-linecap="round" opacity=".18"/>`;
  if (si >= 0 && ti >= 0) g += `<line x1="${X0 + si * dx}" y1="${Y}" x2="${X0 + ti * dx}" y2="${Y}" stroke="#ffffff" stroke-width="6" stroke-linecap="round" opacity=".9"/>`;
  s.stations.forEach((st, i) => {
    const x = X0 + i * dx, col = LVL[st.level], hot = st.forecast_15m_pct >= 100, me = i === si, dest = i === ti;
    const r = 6 + Math.min(9, st.forecast_15m_pct / 18);
    if (hot) g += `<circle cx="${x}" cy="${Y}" r="${r + 6}" fill="${col}" opacity=".35" filter="url(#glow)"/>`;
    if (me || dest) g += `<circle cx="${x}" cy="${Y}" r="${r + 7}" fill="none" stroke="#fff" stroke-width="2" ${dest ? 'stroke-dasharray="4 3"' : ""}/>`;
    g += `<circle class="st-dot" data-i="${i}" cx="${x}" cy="${Y}" r="${r}" fill="${col}" stroke="#000" stroke-width="2.5"><title>${esc(st.name)} · ${st.forecast_15m_pct}% in 15 min</title></circle>`;
    g += `<rect class="st-hit" data-i="${i}" x="${x - dx / 2}" y="${Y - 26}" width="${dx}" height="52" fill="transparent"/>`;
    if (pick.includes(i)) g += `<text x="${x}" y="${Y - r - 13}" text-anchor="middle" font-size="16" font-weight="700" fill="${col}" font-family="Inter Tight,Inter,sans-serif">${st.forecast_15m_pct}%</text>`;
    // names: your From and To; the line's ends only when nothing else sits near them
    const nearTrip = [si, ti].some((k) => k >= 0 && Math.abs(k - i) <= 3);
    if (me || dest || ((i === 0 || i === last) && !nearTrip)) {
      const name = i === 0 && !me && !dest ? "Maan" : st.name;
      // adjacent From/To: push the labels apart so they never overlap
      const close = si >= 0 && ti >= 0 && Math.abs(si - ti) <= 2;
      const anchor = i === 0 ? "start" : i === last ? "end" : close && (me || dest) ? (i === Math.min(si, ti) ? "end" : "start") : "middle";
      const nx = anchor === "start" ? x - 6 : anchor === "end" ? x + 6 : x;
      g += `<text x="${nx}" y="${Y + 38}" text-anchor="${anchor}" font-size="16" font-weight="${me || dest ? 700 : 500}" fill="${me || dest ? "#fff" : "#8a8a8a"}" font-family="Inter,sans-serif">${esc((dest ? "→ " : "") + name)}</text>`;
    }
  });
  const doc = new DOMParser().parseFromString(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} 112">${g}</svg>`, "image/svg+xml");
  const m = $("mapSvg");
  m.replaceChildren(document.importNode(doc.documentElement, true));
  m.querySelectorAll("[data-i]").forEach((el) => el.addEventListener("click", () => setTrip(s.stations[+el.dataset.i].name, S.to)));
  // narrow screens scroll the map: keep your station centred
  if (m.scrollWidth > m.clientWidth && si >= 0) m.scrollLeft = ((X0 + si * dx) / W) * m.scrollWidth - m.clientWidth / 2;
  $("lineTitle").textContent = `Along the line · ${s.clock} + 15 min`;
}

// ------------------------------------------------------------ ask Gardi, by text or voice
async function ask(audio) {
  const q = $("q").value.trim();
  const fd = new FormData();
  fd.append("question", audio ? "" : q);
  fd.append("speak_reply", "false");  // show text at once; voice follows
  if (audio) fd.append("audio", audio, "q.webm");
  fd.append("station", S.station); fd.append("to", S.to);  // Gemini answers for the trip you picked
  $("ans").innerHTML = `<div class="trip-ctx">✦ Gemini knows your trip: ${esc(S.station)} → ${esc(S.to)}</div><div class="msg user">${audio ? "🎙️ Voice question" : esc(q)}</div><div class="msg model"><span class="spin"></span></div>`;
  $("q").value = "";
  try {
    const r = await api("/api/rider/ask", { method: "POST", body: fd });
    $("ans").lastElementChild.textContent = r.text;
    if (r.text) api("/api/speak", { method: "POST", body: JSON.stringify({ text: r.text }) })
      .then(({ wav_b64 }) => wav_b64 && new Audio("data:audio/wav;base64," + wav_b64).play().catch(() => {})).catch(() => {});
  } catch (e) { $("ans").lastElementChild.textContent = e.message; }
}
$("askForm").onsubmit = (e) => { e.preventDefault(); if ($("q").value.trim()) ask(); };

// push-to-talk: Gemini hears the audio directly, in any of the three languages
let rec, chunks = [];
async function startRec(e) {
  e.preventDefault();
  try {
    const s = await navigator.mediaDevices.getUserMedia({ audio: true });
    rec = new MediaRecorder(s); chunks = [];
    rec.ondataavailable = (ev) => chunks.push(ev.data);
    rec.onstop = () => { s.getTracks().forEach((t) => t.stop()); ask(new Blob(chunks, { type: rec.mimeType || "audio/webm" })); };
    rec.start(); $("mic").classList.add("rec");
  } catch (err) { toast("Microphone unavailable: " + err.message); }
}
function stopRec() { if (rec && rec.state === "recording") { rec.stop(); $("mic").classList.remove("rec"); } }
$("mic").addEventListener("pointerdown", startRec);
$("mic").addEventListener("pointerup", stopRec);
$("mic").addEventListener("pointerleave", stopRec);

$("st").onchange = () => setTrip($("st").value, S.to);
$("to").onchange = () => setTrip(S.station, $("to").value);
$("swap").onclick = () => setTrip(S.to, S.station);

// ------------------------------------------------------------ share my coach (encrypted on this device)
async function tap(coach) {
  $("tapOut").innerHTML = `<span class="spin"></span>`;
  try {
    const r = await fetch(ROOT + "/edge/tap", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ station: S.station, coach, direction: S.dir }) }).then((x) => x.json());
    $("tapOut").innerHTML = `<p class="small">Encrypted on this device in <b>${r.encrypt_ms} ms</b>. Only <b>${fmtB(r.bytes)}</b> of noise left your phone.</p><div class="hex">${r.hex_preview.replace(/(.{2})/g, "$1 ")}</div>`;
  } catch (e) { $("tapOut").textContent = e.message; }
}

// ------------------------------------------------------------ drawers
function openDrawer(id) { $(id).hidden = false; $("scrim").hidden = false; }
function closeDrawers() { document.querySelectorAll(".drawer").forEach((d) => (d.hidden = true)); $("scrim").hidden = true; }
$("scrim").onclick = closeDrawers;
document.querySelectorAll("[data-close]").forEach((b) => (b.onclick = closeDrawers));
document.addEventListener("keydown", (e) => e.key === "Escape" && closeDrawers());
$("openPrivacy").onclick = () => { openDrawer("privacy"); renderProof(); };
$("openDemo").onclick = () => { openDrawer("demo"); renderEvents(); };

async function renderProof() {
  let p; try { p = await api("/api/proof"); } catch { return; }
  const s = S.snap, sim = p.sim || {}, boot = p.boot || {}, r = p.last_report || {}, v = p.verification || {};
  $("pipe").innerHTML = `
    <div class="step"><span class="n">📱</span><div><b>Phones encrypt</b><span class="mut">${sim.report_bytes ? fmtB(sim.report_bytes) : "—"} of ciphertext each</span></div><span class="v">${s ? s.n_reports : "—"}</span></div>
    <div class="step"><span class="n">☁️</span><div><b>Cloud adds, blind</b><span class="mut">secret key: <span class="ok">${p.aggregator.has_secret_key ? "YES" : "none"}</span></span></div><span class="v">${s ? s.timings.aggregator_compute_ms + " ms" : "—"}</span></div>
    <div class="step"><span class="n">🔑</span><div><b>Key service decrypts totals</b><span class="mut">coaches under ${s ? s.k : 3} reports hidden</span></div><span class="v">${s ? s.timings.decrypt_ms + " ms" : "—"}</span></div>
    <div class="step pub"><span class="n">✦</span><div><b>Gemini guides riders</b><span class="mut">${esc(S.meta?.gemini_model || "")}</span></div><span class="v ok">no rider data</span></div>`;
  $("hex").textContent = r.has_report ? r.hex_preview.replace(/(.{2})/g, "$1 ") : "—";
  $("proofKv").innerHTML = `
    <dt>Report size</dt><dd>${r.bytes ? fmtB(r.bytes) : "—"}</dd>
    <dt>Server can decrypt</dt><dd style="color:var(--green)">${p.aggregator.is_private ? "yes" : "no"}</dd>
    <dt>Keys given to server</dt><dd>${boot.eval_keys_bytes ? fmtB(boot.eval_keys_bytes) + ", no secret" : "—"}</dd>
    <dt>Error vs plaintext</dt><dd>${v.forecast_err_max != null ? v.forecast_err_max.toExponential(1) : "—"}</dd>
    <dt>Live phone taps</dt><dd>${r.live_reports ?? 0}</dd>`;
}

async function renderEvents() {
  const list = await api("/api/events");
  $("events").innerHTML = list.length ? list.map((ev, i) => `<div class="event"><span class="evi">${ev.source?.startsWith("poster") ? "🖼️" : "📅"}</span><div><b>${esc(ev.name)}</b>
    <span class="mut">${esc(ev.station)} · ${esc(ev.start)} · ~${(ev.expected_crowd || 0).toLocaleString()}</span></div><button class="ghost icon x" data-i="${i}" aria-label="Remove">✕</button></div>`).join("") : `<p class="mut">None yet.</p>`;
  $("events").querySelectorAll(".x").forEach((b) => (b.onclick = async () => { await api(`/api/events/${b.dataset.i}`, { method: "DELETE" }); renderEvents(); }));
}

$("poster").onchange = async (e) => {
  const f = e.target.files[0]; if (!f) return; e.target.value = "";
  $("simInfo").innerHTML = `<span class="spin"></span> Gemini is reading the poster…`;
  const fd = new FormData(); fd.append("file", f);
  try {
    const ev = (await api("/api/poster", { method: "POST", body: fd })).event;
    $("simInfo").textContent = `Added ${ev.name} near ${ev.station} at ${ev.start}, about ${(ev.expected_crowd || 0).toLocaleString()} people. Simulate again to see the surge.`;
    renderEvents();
  } catch (err) { $("simInfo").textContent = err.message; }
};

$("hour").addEventListener("input", (e) => ($("clock").textContent = clock(+e.target.value)));
$("sim").onclick = (e) => busy(e.currentTarget, async () => {
  const r = await api("/api/simulate", { method: "POST", body: JSON.stringify({ riders: +$("riders").value, hour: +$("hour").value }) });
  const surge = Object.keys(r.sim.surge || {});
  $("simInfo").textContent = `${r.sim.riders} phones · ${r.sim.phone_encrypt_ms_each} ms each to encrypt` + (surge.length ? ` · event surge at ${surge.join(", ")}` : "");
  S.snap = r.snapshot; renderMap(); loadOcc(); closeDrawers();
}, " Encrypting…");
$("boot").onclick = (e) => busy(e.currentTarget, async () => {
  const r = await api(`/api/bootstrap?riders=${$("riders").value}&hour=${$("hour").value}`, { method: "POST" });
  $("simInfo").textContent = `New keypair in ${r.boot.keygen_ms} ms · ${fmtB(r.boot.eval_keys_bytes)} of evaluation keys sent to the server`;
  S.snap = r.snapshot; renderMap(); loadOcc();
});

// ------------------------------------------------------------ start: straight to the answer
(async () => {
  try {
    try { const i = await fetch(ROOT + "/edge/info").then((r) => (r.ok ? r.json() : null)); if (i?.edge) { EDGE = true; BASE = i.metro; } } catch {}
    S.meta = await api("/api/meta");
    const opts = S.meta.stations.map((s) => `<option>${esc(s)}</option>`).join("");
    $("st").innerHTML = opts; $("to").innerHTML = opts;
    $("st").value = S.station; $("to").value = S.to; S.dir = dirOf(S.station, S.to);
    $("shareBody").innerHTML = EDGE
      ? `<p class="mut small">Which coach are you in? This phone encrypts it before sending.</p><div class="coin">${[1, 2, 3].map((c) => `<button onclick="tap(${c})">Coach ${c}</button>`).join("")}</div><div id="tapOut"></div>`
      : `<p class="mut small">Sharing runs in the Gardi phone app, which encrypts on the device (<code>python -m gardi.rider_edge serve</code>). Our FHE library has no browser build yet; next is SEAL in WebAssembly or the Android/iOS app.</p>`;
    S.snap = S.meta.has_snapshot ? await api("/api/snapshot") : (await api("/api/bootstrap?riders=500&hour=9", { method: "POST" })).snapshot;
    $("hour").value = S.snap.hour; $("clock").textContent = S.snap.clock;
    renderMap(); loadOcc();
  } catch (e) { $("occ").innerHTML = `<p class="mut">${esc(e.message)}</p>`; }
})();
if (matchMedia("(max-width: 520px)").matches) $("q").placeholder = "Ask in मराठी, हिंदी, English";

// ------------------------------------------------------------ plan my day
const DEFAULT_TRIPS = [
  { start: "Baner", end: "Hinjewadi", at: "09:00" },
  { start: "Hinjewadi", end: "Balewadi Stadium", at: "18:15" },
  { start: "Balewadi Stadium", end: "Baner", at: "21:45" },
];
// 24-hour quarter hours while trains run, so the time reads the same on every phone
const TIMES = Array.from({ length: (23 - 6) * 4 }, (_, k) => clock(6 + k / 4));
let TRIPS = (() => { try { return JSON.parse(localStorage.getItem("gardi.trips")) || DEFAULT_TRIPS; } catch { return DEFAULT_TRIPS; } })();
const saveTrips = () => localStorage.setItem("gardi.trips", JSON.stringify(TRIPS)); // stays on this phone

function renderTrips() {
  const opts = (v) => S.meta.stations.map((s) => `<option ${s === v ? "selected" : ""}>${esc(s)}</option>`).join("");
  $("trips").innerHTML = TRIPS.map((t, i) => `
    <div class="trip" data-i="${i}">
      <select class="t-at" aria-label="Time">${TIMES.map((x) => `<option ${x === t.at ? "selected" : ""}>${x}</option>`).join("")}</select>
      <div class="t-route">
        <select class="t-start" aria-label="From">${opts(t.start)}</select>
        <span class="t-arrow">→</span>
        <select class="t-end" aria-label="To">${opts(t.end)}</select>
      </div>
      <button class="ghost icon t-x" aria-label="Remove trip" ${TRIPS.length < 2 ? "disabled" : ""}>✕</button>
    </div>`).join("");
  $("trips").querySelectorAll(".trip").forEach((row) => {
    const i = +row.dataset.i;
    row.querySelector(".t-at").onchange = (e) => { TRIPS[i].at = e.target.value; saveTrips(); };
    row.querySelector(".t-start").onchange = (e) => { TRIPS[i].start = e.target.value; saveTrips(); };
    row.querySelector(".t-end").onchange = (e) => { TRIPS[i].end = e.target.value; saveTrips(); };
    row.querySelector(".t-x").onclick = () => { TRIPS.splice(i, 1); saveTrips(); renderTrips(); };
  });
  $("addTrip").disabled = TRIPS.length >= 6;
}
$("addTrip").onclick = () => {
  const last = TRIPS[TRIPS.length - 1];
  TRIPS.push({ start: last ? last.end : S.station, end: last ? last.start : S.to, at: "20:00" });
  saveTrips(); renderTrips();
};

function renderPlan(r) {
  const pct = (p) => (p == null ? "almost empty" : p + "% full");
  const colP = (p) => (p == null ? C.green : loadColor(p));
  const card = (t) => {
    const shift = t.shift_min >= 5 ? `${t.shift_min} min later` : t.shift_min <= -5 ? `${-t.shift_min} min earlier` : "";
    const womenTip = !t.coach.includes("women") && (t.women_pct ?? 0) + 15 < (t.coach_pct ?? 0) ? ` <span class="mut">· women: Coach 1, ${pct(t.women_pct)}</span>` : "";
    return `<div class="tl">
      <div class="tl-time"><b>${esc(t.leave_at)}</b>${shift ? `<span class="chip shift">${shift}</span>` : ""}</div>
      <div class="tl-body">
        <div class="tl-route">${esc(t.start)} <span class="mut">→</span> ${esc(t.end)} <span class="mut tl-arr">arrive ${esc(t.arrive_at)}</span></div>
        <div class="tl-coach">Board <b style="color:${colP(t.coach_pct)}">${esc(t.coach)}</b> · ${pct(t.coach_pct)}${womenTip}</div>
        <div class="tl-busy mut">Busiest on the way: ${esc(t.busiest.station)} <b style="color:${loadColor(t.busiest.pct)}">${t.busiest.pct}%</b></div>
        ${t.note ? `<div class="tl-note"><span class="spark">✦</span>${esc(t.note)}</div>` : ""}
      </div></div>`;
  };
  const byGemini = r.trips.every((t) => t.picked_by === "gemini");
  $("planOut").innerHTML = `
    ${r.summary ? `<div class="plan-sum"><div><div class="by"><span class="spark">✦</span> Planned by Gemini · ${esc(r.model || "")}</div><p>${esc(r.summary)}</p></div><button class="sm" id="hearPlan"><span class="i">🔊</span>Hear my plan</button></div>`
      : `<div class="plan-sum"><p class="mut">Gemini is unavailable right now (${esc(r.gemini_error || "no answer")}), so Gardi picked the emptiest train near each time.</p></div>`}
    ${r.summary && !byGemini ? `<p class="mut small">Some trips were picked by Gardi because Gemini's answer did not match a real train.</p>` : ""}
    <div class="timeline">${r.trips.map(card).join("")}</div>`;
  if ($("hearPlan")) $("hearPlan").onclick = (e) => busy(e.currentTarget, async () => {
    const text = [r.summary, ...r.trips.map((t) => `${t.leave_at}, ${t.start} to ${t.end}: board ${t.coach}. ${t.note || ""}`)].join(" ");
    const { wav_b64 } = await api("/api/speak", { method: "POST", body: JSON.stringify({ text }) });
    new Audio("data:audio/wav;base64," + wav_b64).play().catch(() => {});
  }, " Getting voice…");
  $("planOut").scrollIntoView({ behavior: "smooth", block: "start" });
}
$("prefs").value = localStorage.getItem("gardi.prefs") || "";
$("prefs").onchange = () => localStorage.setItem("gardi.prefs", $("prefs").value);
$("planBtn").onclick = (e) => busy(e.currentTarget, async () => {
  const bad = TRIPS.find((t) => t.start === t.end || !t.at);
  if (bad) throw new Error("Each trip needs a time and two different stations");
  localStorage.setItem("gardi.prefs", $("prefs").value);
  renderPlan(await api("/api/plan", { method: "POST", body: JSON.stringify({ trips: TRIPS, prefs: $("prefs").value }) }));
}, " Gemini is planning your day…");

function showTab(day) {
  $("tabNow").classList.toggle("on", !day); $("tabDay").classList.toggle("on", day);
  $("nowView").hidden = day; $("dayView").hidden = !day;
  if (day && S.meta) renderTrips();
  if (!day) renderMap(); // the map measures itself, so redraw once visible
}
$("tabNow").onclick = () => showTab(false);
$("tabDay").onclick = () => showTab(true);
