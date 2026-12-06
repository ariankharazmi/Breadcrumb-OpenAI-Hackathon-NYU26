// Breadcrumb demo dashboard. Polls /api/state and redraws. No framework, no build step.
const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clock = (ts) => (ts ? new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "—");
const STATUS = { AVL: ["Food available", "avl"], LOW: ["Running low", "low"], OUT: ["Out of food", "out"], CLS: ["Closed", "cls"] };
const SESSION = "sim-" + Math.random().toString(36).slice(2, 10);  // one simulated resident per browser tab
let lastOutbox = 0;
let lastLine = 0;
let qrKey = null;
const SHORT = { RIV: "Riverside", EAS: "Eastside", STM: "St. Mary’s", HAR: "Harbor", GRD: "Grand St" };

let S = null;          // latest state
let offset = 0;        // server clock minus browser clock, in seconds
let lastSeq = {};      // to flash directory rows that just changed

async function api(path, body) {
  const opts = body instanceof FormData ? { method: "POST", body }
    : body !== undefined ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}

function isFresh(ts) { return ts && (Date.now() / 1000 + offset - ts) <= S.fresh_minutes * 60; }

function statusPill(status, ts) {
  if (!status) return `<span class="pill stale">No update</span>`;
  if ((status === "AVL" || status === "LOW") && !isFresh(ts)) return `<span class="pill stale">No recent update</span>`;
  const [label, cls] = STATUS[status] || [status, "stale"];
  return `<span class="pill ${cls}">${label}</span>`;
}

// ---------- polling -----------------------------------------------------------------------------
async function poll() {
  try {
    S = await api("/api/state");
    offset = S.now - Date.now() / 1000;
    render();
  } catch (e) { console.warn(e); }
  setTimeout(poll, 500);
}

function render() {
  $("#app-name").textContent = S.app_name;
  const ai = $("#ai-badge");
  ai.textContent = S.ai.enabled ? `OpenAI ${S.ai.model}` : "Fallback (no key)";
  ai.className = S.ai.enabled ? "ok" : "muted";
  const cell = $("#net-cell");
  cell.textContent = S.mesh.cell_up ? "Up" : "Down";
  cell.className = S.mesh.cell_up ? "ok" : "bad";
  const up = S.mesh.nodes.filter((n) => n.internet).length;
  const mesh = $("#net-mesh");
  mesh.textContent = `${up} / ${S.mesh.nodes.length} with Wi-Fi`;
  mesh.className = up === S.mesh.nodes.length ? "ok" : "bad";

  const outage = S.mesh.nodes.some((n) => !n.internet) || !S.mesh.cell_up;
  const ob = $("#btn-outage");
  ob.textContent = outage ? "End outage (restore everything)" : "Start neighborhood outage";
  ob.classList.toggle("alert", outage);
  $("#btn-cell").textContent = `Cell network: ${S.mesh.cell_up ? "up" : "down"}`;

  renderEvents(); renderMeshStatic(); renderRadioLog(); renderDesks(); renderDirectory();
  renderSyncLog(); renderReplay(); renderMap(); renderOutbox(); renderLine(); renderPhone();
}

// ---------- 1. flyer ----------------------------------------------------------------------------
$("#flyer-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData();
  const file = $("#flyer-file").files[0];
  if (file) fd.append("file", file);
  fd.append("text", file ? "" : $("#flyer-text").value);
  const btn = e.submitter; btn.disabled = true; btn.textContent = "Reading…";
  try {
    const d = await api("/api/flyer/extract", fd);
    const f = $("#draft-form");
    for (const k of ["title", "organization", "address", "date", "start_time", "end_time"]) {
      f.elements[k].value = d[k] ?? "";
      f.elements[k].classList.toggle("unsure", (d.uncertain_fields || []).includes(k) || !d[k]);
    }
    f.elements.requirements.value = (d.requirements || []).join("\n");
    $("#draft-source").textContent = `Drafted by ${d._source}. Highlighted fields need a check.` + (d.notes ? ` ${d.notes}` : "");
    f.classList.remove("hidden");
  } catch (err) { alert(err.message); }
  btn.disabled = false; btn.textContent = "Read flyer";
});

$("#draft-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, v = (k) => f.elements[k].value.trim() || null;
  await api("/api/flyer/publish", {
    title: v("title"), organization: v("organization"), address: v("address"), date: v("date"),
    start_time: v("start_time"), end_time: v("end_time"),
    requirements: f.elements.requirements.value.split("\n").map((s) => s.trim()).filter(Boolean),
  });
  f.classList.add("hidden");
});

function renderEvents() {
  $("#events").innerHTML = S.events.length ? S.events.map((ev) =>
    `<li><b>${esc(ev.title)}</b><br>${esc(ev.address)} · ${esc(ev.date)} · ${esc(ev.start_time)}–${esc(ev.end_time)}<br>
     <span class="note">${esc(ev.requirements)}</span></li>`).join("") : `<li class="note">Nothing published yet.</li>`;
}

// ---------- 2. mesh ------------------------------------------------------------------------------
const POS = { RIV: [150, 210], EAS: [430, 210], STM: [710, 210] };
const CLOUD = [430, 50];

function renderMeshStatic() {
  const svg = $("#mesh-svg");
  let html = `<g font-family="system-ui, -apple-system, Segoe UI, Roboto, Arial, sans-serif">`;
  for (const n of S.mesh.nodes) {           // internet uplinks to the directory
    const [x, y] = POS[n.site];
    html += `<line x1="${x}" y1="${y - 30}" x2="${CLOUD[0]}" y2="${CLOUD[1] + 20}" stroke="${n.internet ? "#1E6B34" : "#A3271D"}"
      stroke-width="2" stroke-dasharray="${n.internet ? "0" : "5 6"}"/>`;
    if (!n.internet) {
      const mx = (x + CLOUD[0]) / 2, my = (y - 30 + CLOUD[1] + 20) / 2;
      html += `<text x="${mx}" y="${my}" text-anchor="middle" font-size="16" font-weight="700" fill="#A3271D">✕</text>`;
    }
  }
  for (const [a, b] of S.mesh.links) {      // radio links
    const [x1, y1] = POS[a], [x2, y2] = POS[b];
    html += `<line x1="${x1 + 30}" y1="${y1}" x2="${x2 - 30}" y2="${y2}" stroke="#1F5FA8" stroke-width="2" stroke-dasharray="3 5"/>
      <text x="${(x1 + x2) / 2}" y="${y1 - 8}" text-anchor="middle" font-size="11" fill="#55595E">radio link</text>`;
  }
  html += `<rect x="${CLOUD[0] - 90}" y="${CLOUD[1] - 20}" width="180" height="40" fill="#22272B"/>
    <text x="${CLOUD[0]}" y="${CLOUD[1] + 5}" text-anchor="middle" fill="#F1F1EF" font-size="13" font-weight="700" letter-spacing="1">DIRECTORY</text>`;
  for (const n of S.mesh.nodes) {
    const [x, y] = POS[n.site];
    html += `<rect x="${x - 30}" y="${y - 30}" width="60" height="60" fill="#FFFFFF" stroke="${n.internet ? "#1E6B34" : "#A3271D"}" stroke-width="3"/>
      <text x="${x}" y="${y + 5}" text-anchor="middle" fill="#1C1F22" font-size="15" font-weight="700" font-family="ui-monospace, Menlo, Consolas, monospace">${n.site}</text>
      <text x="${x}" y="${y + 50}" text-anchor="middle" font-size="13" font-weight="700" fill="#1C1F22">${esc(n.name)}</text>
      <text x="${x}" y="${y + 68}" text-anchor="middle" font-size="12" fill="${n.internet ? "#1E6B34" : "#A3271D"}">
        ${n.internet ? "WI-FI UP · GATEWAY" : "WI-FI DOWN"}${n.queued ? ` · ${n.queued} QUEUED` : ""}</text>`;
  }
  html += `</g><g id="packets"></g>`;
  svg.innerHTML = html;
  drawPackets();
}

function drawPackets() {
  const g = document.getElementById("packets");
  if (!g || !S) return;
  const now = Date.now() / 1000 + offset;
  g.innerHTML = S.mesh.in_flight.map((p) => {
    const t = Math.min(1, Math.max(0, (now - p.start) / p.duration));
    const [x1, y1] = POS[p.from], [x2, y2] = POS[p.to];
    const x = x1 + (x2 - x1) * t, y = y1 + (y2 - y1) * t - 26;
    return `<g><rect x="${x - 7}" y="${y - 7}" width="14" height="14" fill="#1F5FA8"/>
      <text x="${x}" y="${y - 12}" text-anchor="middle" font-size="11" font-family="ui-monospace, Menlo, Consolas, monospace" fill="#1F5FA8">${p.bytes} B</text></g>`;
  }).join("");
}
(function loop() { drawPackets(); requestAnimationFrame(loop); })();

function renderRadioLog() {
  $("#radio-log").innerHTML = S.mesh.radio_log.slice(0, 25).map((r) => {
    const where = r.from ? `${r.site} ← ${r.from}` : r.site;
    return `<li><span class="t">${clock(r.at)}</span> <span class="tag ${r.decision}">${r.decision}</span><b>${where}</b><br>
      <code>${esc(r.packet)}</code> ${r.bytes} bytes<br><span class="note">${esc(r.reason)}</span></li>`;
  }).join("") || `<li class="note">No radio traffic yet.</li>`;
}

// ---------- desks vs directory ---------------------------------------------------------------------
function renderDesks() {
  const pantries = S.directory.filter((s) => s.kind === "pantry");
  $("#desks").innerHTML = S.mesh.nodes.map((n) => {
    const site = S.directory.find((s) => s.code === n.site);
    const rows = pantries.map((p) => {
      const v = n.view[p.code];
      return `<li title="${esc(p.name)}"><span class="code">${p.code}${v ? ` #${v.seq}` : ""}</span>${statusPill(v?.status, v?.ts)}</li>`;
    }).join("");
    const actions = site.kind === "pantry" ? `<div class="actions">
        <button class="btn small set-ok" data-status="AVL" data-site="${n.site}">Set: food available</button>
        <button class="btn small set-warn" data-status="LOW" data-site="${n.site}">Set: running low</button>
        <button class="btn small set-bad" data-status="OUT" data-site="${n.site}">Set: out of food</button></div>`
      : `<p class="note">Referral desk. No food stock.</p>`;
    return `<div class="desk"><h3><span class="id">${n.site}</span>${esc(n.name)}</h3><div class="body">
      <button class="pill net ${n.internet ? "online" : "offline"}" data-net="${n.site}" data-on="${!n.internet}"
        title="Simulation: click to ${n.internet ? "cut" : "restore"} this site’s Wi-Fi">${n.internet ? "Wi-Fi up · gateway" : "Wi-Fi down"}</button>
      ${n.queued ? `<p class="queued">${n.queued} QUEUED FOR UPLOAD</p>` : ""}
      <ul>${rows}</ul>${actions}</div></div>`;
  }).join("");
}

$("#desks").addEventListener("click", async (e) => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.status) await api(`/api/sites/${b.dataset.site}/status`, { status: b.dataset.status });
  if (b.dataset.net) await api(`/api/sites/${b.dataset.net}/internet`, { on: b.dataset.on === "true" });
});

function renderDirectory() {
  $("#directory").innerHTML = S.directory.map((s) => {
    const changed = lastSeq[s.code] !== undefined && lastSeq[s.code] !== s.seq;
    lastSeq[s.code] = s.seq;
    if (s.kind !== "pantry") return `<tr><td><b>${esc(s.name)}</b> <span class="addr">${s.code}</span></td><td colspan="4" class="via">Referral desk</td></tr>`;
    return `<tr class="${changed ? "flash" : ""}"><td><b>${esc(s.name)}</b> <span class="addr">${s.code}</span><br><span class="addr">${esc(s.address)}</span></td>
      <td>${statusPill(s.status, s.ts)}</td><td class="num">${s.seq ? "#" + s.seq : "—"}</td><td class="num">${clock(s.ts)}</td><td class="via">${esc(s.via)}</td></tr>`;
  }).join("");
  $("#fresh-note").textContent = `“Food available” counts only if staff confirmed it in the last ${S.fresh_minutes} minutes. Hours alone never count.`;
}

// ---------- 3. WhatsApp --------------------------------------------------------------------------
const CHIPS = [
  { label: "I need food near the library", text: "I need food near the library" },
  { label: "Necesito comida… (biblioteca)", text: "Necesito comida hoy. Estoy cerca de la biblioteca de Main St." },
  { label: "Location pin: Grand St", text: "Food please", pin: "Grand St" },
  { label: "anything else?", text: "anything else?" },
  { label: "thanks", text: "thanks" },
  { label: "hi", text: "hi" },
];
$("#chips").innerHTML = CHIPS.map((c, i) => `<button class="chip" data-i="${i}">${esc(c.label)}</button>`).join("");
$("#chips").addEventListener("click", (e) => {
  const b = e.target.closest(".chip"); if (!b) return;
  const c = CHIPS[+b.dataset.i];
  const pin = c.pin && S ? S.landmarks[c.pin] : null;
  sendChat(c.pin ? `[Location pin: ${c.pin}]\n${c.text}` : c.text, c.text, pin);
});
$("#chat-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const t = $("#chat-text").value.trim(); if (!t) return;
  $("#chat-text").value = ""; sendChat(t, t, null);
});

async function sendChat(shown, text, pin) {
  addBubble(shown, "in");
  const body = { text, session: SESSION };
  if (pin) { body.lat = pin[0]; body.lng = pin[1]; }
  try { addBubble((await api("/api/chat", body)).reply, "out"); } catch (e) { addBubble("Error: " + e.message, "out"); }
}
function renderOutbox() {
  for (const m of S.outbox) {
    if (m.session === SESSION && m.id > lastOutbox) { lastOutbox = m.id; addBubble(m.text, "out", "alert"); }
  }
}
function renderLine() {
  for (const m of S.line) {
    if (m.id <= lastLine) continue;
    lastLine = m.id;
    const label = m.dir === "in" ? `In · ${m.who}` : `Out · Breadcrumb → ${m.who}${m.kind === "alert" ? " · automatic alert" : ""}`;
    addBubble(m.text, m.dir, m.kind === "alert" ? "alert" : "phone", label, m.at);
  }
}

function renderPhone() {
  const p = S.phone;
  const waNumber = p.number.replace(/[^0-9]/g, "");
  const key = p.join + "|" + waNumber;
  if (key !== qrKey) {
    qrKey = key;
    const box = $("#qr");
    box.innerHTML = "";
    if (p.join && typeof QRCode !== "undefined") {
      new QRCode(box, { text: `https://wa.me/${waNumber}?text=${encodeURIComponent(p.join)}`, width: 204, height: 204, correctLevel: QRCode.CorrectLevel.M });
    } else {
      box.textContent = p.join ? "QR needs internet" : "Set TWILIO_SANDBOX_JOIN to show a QR code";
    }
    $("#phone-steps").innerHTML = `
      <li>Scan the code${p.join ? "" : " (or open WhatsApp)"} and send <code>${esc(p.join || "join <your-code>")}</code> to <code>${esc(p.number)}</code></li>
      <li>Text <code>I need food near the library</code>, or share a location pin</li>
      <li>Try <code>anything else?</code> or a voice note</li>`;
  }
  $("#phone-status").textContent =
    `Webhook: ${p.webhook || "set PUBLIC_URL to show it"} · Alerts to phones: ${p.alerts_enabled ? "on" : "off (add Twilio SID and token)"}`;
}

function addBubble(text, who, kind, labelOverride, at) {
  const div = document.createElement("div");
  div.className = `msg ${who}`;
  const label = document.createElement("span");
  label.className = "dir";
  if (kind === "alert") div.classList.add("alert");
  if (kind === "phone") div.classList.add("phone");
  const when = (at ? new Date(at * 1000) : new Date()).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  label.textContent = `${labelOverride || (who === "in" ? "In · simulator" : kind === "alert" ? "Out · Breadcrumb · automatic alert" : "Out · Breadcrumb")} · ${when}`;
  div.append(label, document.createTextNode(text.replace(/\*(.+?)\*/g, "$1")));
  $("#chat").appendChild(div); $("#chat").scrollTop = 1e9;
}

// ---------- 4. sync log + replay -----------------------------------------------------------------
function renderSyncLog() {
  $("#sync-log").innerHTML = S.sync_log.map((l) => `<li><span class="t">${clock(l.at)}</span> <span class="tag ${l.decision}">${l.decision}</span>
    <b>${l.kind === "alert" ? `Resident alert · ${l.site} ${STATUS[l.status]?.[0].toLowerCase() || ""}` : l.site ? `${l.site} #${l.seq} · ${STATUS[l.status]?.[0] || ""}` : "Flyer → scheduled event"}</b><br>
    ${esc(l.reason)}<br><span class="note">via ${esc(l.via)}</span></li>`).join("") || `<li class="note">No changes since the morning sync.</li>`;
}

function renderReplay() {
  const siteSel = $("#replay-site"), seqSel = $("#replay-seq");
  const sites = Object.keys(S.mesh.history).filter((k) => S.mesh.nodes.some((n) => n.site === k));
  const siteKey = sites.join();
  if (siteSel.dataset.key !== siteKey) {
    const keep = siteSel.value || "RIV";
    siteSel.innerHTML = sites.map((s) => `<option value="${s}">${esc(SHORT[s] || s)}</option>`).join("");
    siteSel.value = sites.includes(keep) ? keep : sites[0];
    siteSel.dataset.key = siteKey;
  }
  const seqs = S.mesh.history[siteSel.value] || [];
  const seqKey = siteSel.value + seqs.join();
  if (seqSel.dataset.key !== seqKey) {
    const keep = seqSel.value;
    seqSel.innerHTML = seqs.map((q) => `<option value="${q}">#${q}</option>`).join("");
    seqSel.value = seqs.includes(+keep) ? keep : (seqs.length > 1 ? seqs[seqs.length - 2] : seqs[0]);
    seqSel.dataset.key = seqKey;
  }
}
$("#replay-site").addEventListener("change", () => { $("#replay-seq").dataset.key = ""; renderReplay(); });
$("#replay-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try { await api("/api/replay", { site: $("#replay-site").value, seq: +$("#replay-seq").value }); } catch (err) { alert(err.message); }
});

// ---------- top controls --------------------------------------------------------------------------
$("#btn-outage").addEventListener("click", () => {
  const on = !(S.mesh.nodes.some((n) => !n.internet) || !S.mesh.cell_up);
  api("/api/outage", { on });
});
$("#btn-cell").addEventListener("click", () => api("/api/cell", { on: !S.mesh.cell_up }));
$("#btn-reset").addEventListener("click", async () => {
  await api("/api/reset", {}); $("#chat").innerHTML = ""; lastSeq = {}; mapState.heatKey = ""; lastLine = 0; lastOutbox = 0;
});

// ---------- coordinator map ------------------------------------------------------------------------
const mapState = { map: null, markers: {}, heat: null, heatKey: "" };
function renderMap() {
  if (typeof L === "undefined") {
    $("#map").innerHTML = `<p class="note" style="padding:16px">Map tiles unavailable offline. Site statuses are in the directory table.</p>`;
    return;
  }
  if (!mapState.map) {
    mapState.map = L.map("map", { scrollWheelZoom: false }).setView([40.7175, -73.9915], 15);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: "© OpenStreetMap contributors", maxZoom: 19 }).addTo(mapState.map);
  }
  for (const s of S.directory) {
    const fresh = s.status === "AVL" && isFresh(s.ts);
    const fresh2 = (s.status === "AVL" || s.status === "LOW") && isFresh(s.ts);
    const color = s.kind !== "pantry" ? "#1F5FA8" : s.status === "OUT" ? "#C0392B" : fresh2 ? (s.status === "LOW" ? "#E08A00" : "#2E8B47") : "#9AA0A6";
    const label = s.kind !== "pantry" ? "Referral desk" : s.status === "OUT" ? "Out of food" : fresh2 ? (STATUS[s.status][0]) : "No recent update";
    let m = mapState.markers[s.code];
    if (!m) { m = mapState.markers[s.code] = L.circleMarker([s.lat, s.lng], { radius: 10, weight: 2, color: "#1C1F22", fillOpacity: 1 }).addTo(mapState.map); }
    m.setStyle({ fillColor: color });
    m.bindTooltip(`<b>${esc(s.name)}</b><br>${label}`);
  }
  const key = S.unmatched.length + ":" + (S.unmatched[0]?.at || "");
  if (key !== mapState.heatKey) {
    mapState.heatKey = key;
    if (mapState.heat) mapState.map.removeLayer(mapState.heat);
    const pts = S.unmatched.map((r) => [r.lat, r.lng, 0.8]);
    mapState.heat = L.heatLayer
      ? L.heatLayer(pts, { radius: 34, blur: 26, minOpacity: 0.35, gradient: { 0.3: "#FFD27A", 0.7: "#E08A00", 1: "#B34700" } }).addTo(mapState.map)
      : L.layerGroup(pts.map((p) => L.circle([p[0], p[1]], { radius: 60, stroke: false, fillColor: "#E08A00", fillOpacity: 0.35 }))).addTo(mapState.map);
  }
}

poll();

// ---------- coordinator briefing -------------------------------------------------------------------
$("#btn-briefing").addEventListener("click", async (e) => {
  const btn = e.target; btn.disabled = true; btn.textContent = "Writing…";
  try {
    const b = await api("/api/briefing", {});
    $("#briefing-text").textContent = b.text;
    $("#briefing-source").textContent = `${new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })} · written by ${b.source} from the directory, audit log and unmatched requests`;
    $("#briefing").classList.remove("hidden");
  } catch (err) { alert(err.message); }
  btn.disabled = false; btn.textContent = "Generate coordinator briefing";
});
