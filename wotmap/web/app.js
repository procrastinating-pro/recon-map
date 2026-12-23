"use strict";

// Kratka minimapy jak w grze: wiersze A–K bez I, kolumny 1–0.
const ROWS = "ABCDEFGHJK";
const COLS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"];
const COUNTDOWN_S = 35; // od wykrycia temp.wotreplay do końca odliczania (w przybliżeniu)

const $ = (id) => document.getElementById(id);
const canvas = $("map");
const ctx = canvas.getContext("2d");

const st = {
  meta: null,
  live: { status: "off" },
  view: null,
  img: null,
  enabled: {},       // id warstwy -> bool
  marker: null,      // [x, z] w metrach
  lastLiveKey: null,
  dataVersion: null,
};

// ---------- API ----------
async function api(path) {
  const r = await fetch(path, { cache: "no-store" });
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

async function init() {
  st.meta = await api("/api/meta");
  $("clsSel").innerHTML = st.meta.classes
    .map((c) => `<option value="${c.id}">${c.label}</option>`).join("");
  $("clsSel").value = "1";
  $("mapSel").innerHTML = st.meta.maps.length
    ? st.meta.maps.map((m) =>
        `<option value="${m.name}">${esc(m.display)}${m.has_heatmap ? "" : " (brak danych)"}</option>`).join("")
    : `<option value="">— brak map: uruchom extract/build —</option>`;

  for (const id of ["mapSel", "clsSel", "teamSel", "phaseSel"]) {
    $(id).addEventListener("change", () => {
      if (id !== "phaseSel") $("follow").checked = false;
      st.marker = null;
      loadView();
    });
  }
  $("range").addEventListener("input", draw);
  $("view").addEventListener("input", draw);
  $("clearRange").addEventListener("click", () => { st.marker = null; draw(); });
  $("follow").addEventListener("change", () => { st.lastLiveKey = null; pollLive(); });
  canvas.addEventListener("click", onClick);
  canvas.addEventListener("mousemove", onHover);
  canvas.addEventListener("mouseleave", () => ($("hover").style.display = "none"));

  await loadView();
  pollLive();
  setInterval(pollLive, 2000);
  setInterval(() => { if ($("phaseSel").value === "auto") loadView(true); }, 15000);
}

function currentPhase() {
  const sel = $("phaseSel").value;
  if (sel !== "auto") return sel;
  if (st.live.status !== "battle" || !$("follow").checked) return "all";
  const t = Date.now() / 1000 - st.live.started - COUNTDOWN_S;
  const [early, mid] = st.meta.phase_bounds;
  return t < early ? "early" : t < mid ? "mid" : "late";
}

let loadSeq = 0;
async function loadView(quiet = false) {
  const name = $("mapSel").value;
  if (!name) { st.view = null; draw(); return; }
  const phase = currentPhase();
  const key = `${name}|${$("clsSel").value}|${$("teamSel").value}|${phase}`;
  if (quiet && st.view && st.view._key === key) return;
  const seq = ++loadSeq;
  const q = new URLSearchParams({ name, cls: $("clsSel").value, team: $("teamSel").value, phase });
  const view = await api(`/api/map?${q}`);
  if (seq !== loadSeq) return;
  view._key = key;
  if (!st.view || st.view.name !== view.name) {
    st.img = null;
    if (view.minimap) {
      const img = new Image();
      img.onload = () => { st.img = img; draw(); };
      img.src = view.minimap;
    }
  }
  st.view = view;
  renderLayerList();
  draw();
}

async function pollLive() {
  try { st.live = await api("/api/state?client=1"); } catch { st.live = { status: "error" }; }
  if (st.live.data_version !== undefined) {
    if (st.dataVersion !== null && st.live.data_version !== st.dataVersion) onDataUpdated(st.live.last_update);
    st.dataVersion = st.live.data_version;
  }
  const el = $("live");
  el.className = `live ${st.live.status}`;
  const L = st.live;
  if (L.status === "battle") {
    const cls = st.meta.classes[L.vehicle_class];
    el.textContent = L.team
      ? `W bitwie: ${L.map_display} · ${cls ? cls.short : "?"} · drużyna ${L.team}`
      : `W bitwie: ${L.map_display} · ${cls ? cls.short : "?"} · wybierz swój spawn`;
  } else if (L.status === "idle") {
    el.textContent = "W garażu – czekam na bitwę";
  } else if (L.status === "error") {
    el.textContent = `Błąd wykrywania: ${L.error || "brak połączenia"}`;
  } else {
    el.textContent = "Wykrywanie bitwy wyłączone (ustaw game_dir)";
  }

  if (L.status !== "battle" || !$("follow").checked) return;
  const key = `${L.map}|${L.team}|${L.vehicle_class}|${L.started}`;
  if (key === st.lastLiveKey) return;
  st.lastLiveKey = key;
  if (![...$("mapSel").options].some((o) => o.value === L.map)) {
    $("mapSel").insertAdjacentHTML("afterbegin", `<option value="${L.map}">${esc(L.map_display)} (brak danych)</option>`);
  }
  $("mapSel").value = L.map;
  if (L.team) $("teamSel").value = String(L.team);
  if (L.vehicle_class !== null && L.vehicle_class !== undefined) $("clsSel").value = String(L.vehicle_class);
  st.marker = null;
  loadView();
}

// Serwer dołożył nowe bitwy do heatmap: odśwież listę map i bieżący widok.
async function onDataUpdated(info) {
  const meta = await api("/api/meta");
  st.meta.maps = meta.maps;
  const cur = $("mapSel").value;
  $("mapSel").innerHTML = meta.maps.map((m) =>
    `<option value="${m.name}">${esc(m.display)}${m.has_heatmap ? "" : " (brak danych)"}</option>`).join("");
  if ([...$("mapSel").options].some((o) => o.value === cur)) $("mapSel").value = cur;
  if (st.view) st.view._key = null;
  await loadView();
  const n = $("updated");
  const maps = info && info.maps ? info.maps.slice(0, 4).join(", ") + (info.maps.length > 4 ? "…" : "") : "";
  const k = info && info.battles !== undefined ? info.battles : 1;
  const src = info && info.source === "import" ? " z importu" : "";
  n.textContent = `Heatmapy zaktualizowane${src}: +${k} ${battlesWord(k)}${maps ? ` (${maps})` : ""}`;
  n.hidden = false;
  clearTimeout(onDataUpdated.t);
  onDataUpdated.t = setTimeout(() => (n.hidden = true), 15000);
}

function battlesWord(k) {
  const d = k % 10, dd = k % 100;
  return k === 1 ? "bitwa" : d >= 2 && d <= 4 && (dd < 12 || dd > 14) ? "bitwy" : "bitew";
}

// ---------- warstwy ----------
function renderLayerList() {
  const v = st.view;
  const box = $("layers");
  if (!v || !v.layers.length) {
    box.innerHTML = `<div class="info">Brak heatmap dla tej mapy. Zbuduj je: <code>python -m wotmap build</code></div>`;
  } else {
    box.innerHTML = v.layers.map((l) => {
      if (!(l.id in st.enabled)) st.enabled[l.id] = l.default;
      const amount = l.unit === "count" ? `${l.total} zgon.` : `${Math.round(l.total / 60)} min`;
      const tip = `Pojazdów w danych: ${l.n}` + (l.unit === "count" ? "" : `, łączny czas: ${amount}`) +
        (l.damage ? `, zadane obrażenia: ${l.damage.toLocaleString("pl")} HP` : "") +
        (l.low ? ". Za mało danych – traktuj orientacyjnie." : "");
      return `<label class="layer ${l.total ? "" : "empty"}">
        <input type="checkbox" data-id="${l.id}" ${st.enabled[l.id] ? "checked" : ""}>
        <span class="sw" style="background:${l.color}"></span>${esc(l.label)}
        <small class="n ${l.low ? "low" : ""}" title="${esc(tip)}">n=${l.n}${l.low ? " ⚠" : ""}</small></label>`;
    }).join("");
    box.querySelectorAll("input").forEach((inp) =>
      inp.addEventListener("change", () => { st.enabled[inp.dataset.id] = inp.checked; draw(); }));
  }
  const b = v ? v.battles : [0, 0];
  const low = v && v.layers.some((l) => st.enabled[l.id] && l.low);
  $("info").textContent = v
    ? `Dane: ${b[0]} ${battlesWord(b[0])} ze spawnu 1, ${b[1]} ze spawnu 2. Faza: ${phaseLabel(currentPhase())}. ` +
      `n = ile pojazdów danej klasy jest w danych` +
      (low ? " (⚠ poniżej 10: mało wiarygodne, dodaj replaye: ./wot.sh import <folder>)" : "") +
      `. Wrogów widać w replayach tylko po wykryciu.`
    : "";
}

function phaseLabel(p) {
  return { early: "początek", mid: "środek", late: "koniec", all: "cała bitwa" }[p];
}

function hexRgb(hex) {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function layerCanvas(layer) {
  const g = layer.grid, n = g.length;
  const off = document.createElement("canvas");
  off.width = off.height = n;
  const octx = off.getContext("2d");
  const im = octx.createImageData(n, n);
  const [r, gg, b] = hexRgb(layer.color);
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    const v = g[y][x], i = (y * n + x) * 4;
    if (v < 0.06) continue;
    im.data[i] = r; im.data[i + 1] = gg; im.data[i + 2] = b;
    im.data[i + 3] = Math.round(Math.min(1, v) * 200);
  }
  octx.putImageData(im, 0, 0);
  return off;
}

// ---------- rysowanie ----------
function toPx(x, z) {
  const [minX, minZ, maxX, maxZ] = st.view.bounds;
  const S = canvas.width;
  return [((x - minX) / (maxX - minX)) * S, ((maxZ - z) / (maxZ - minZ)) * S];
}
function toWorld(px, py) {
  const [minX, minZ, maxX, maxZ] = st.view.bounds;
  const S = canvas.width;
  return [minX + (px / S) * (maxX - minX), maxZ - (py / S) * (maxZ - minZ)];
}
function metersToPx(m) {
  const [minX, , maxX] = st.view.bounds;
  return (m / (maxX - minX)) * canvas.width;
}

function draw() {
  const S = canvas.width;
  ctx.clearRect(0, 0, S, S);
  ctx.fillStyle = "#0b0c0e";
  ctx.fillRect(0, 0, S, S);
  const v = st.view;
  if (!v) return;
  if (st.img) ctx.drawImage(st.img, 0, 0, S, S);
  if (st.img) { ctx.fillStyle = "rgba(0,0,0,.3)"; ctx.fillRect(0, 0, S, S); } // kontrast dla heatmap
  else { ctx.fillStyle = "#22262b"; ctx.fillRect(0, 0, S, S); }

  if (v.bounds) {
    ctx.save();
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    for (const l of v.layers) if (st.enabled[l.id] && l.total) ctx.drawImage(layerCanvas(l), 0, 0, S, S);
    ctx.restore();
  }

  drawGrid();
  if (v.bounds) {
    drawPoints();
    drawMarker();
  }
}

function drawGrid() {
  const S = canvas.width, step = S / 10;
  ctx.save();
  ctx.strokeStyle = "rgba(255,255,255,.18)";
  ctx.lineWidth = 1;
  for (let i = 1; i < 10; i++) {
    ctx.beginPath(); ctx.moveTo(i * step, 0); ctx.lineTo(i * step, S); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(0, i * step); ctx.lineTo(S, i * step); ctx.stroke();
  }
  ctx.fillStyle = "rgba(255,255,255,.55)";
  ctx.font = "12px system-ui";
  for (let i = 0; i < 10; i++) {
    ctx.fillText(ROWS[i], 4, i * step + 14);
    ctx.fillText(COLS[i], i * step + step - 12, S - 5);
  }
  ctx.restore();
}

function drawPoints() {
  const v = st.view, own = $("teamSel").value, S = canvas.width;
  const color = (team) => (team === own ? "#34c759" : "#ff3b30");
  ctx.save();
  for (const [team, pts] of Object.entries(v.spawns || {})) {
    ctx.fillStyle = color(team);
    for (const [x, z] of pts) {
      const [px, py] = toPx(x, z);
      ctx.beginPath(); ctx.arc(px, py, 3, 0, Math.PI * 2); ctx.fill();
    }
  }
  for (const [team, pts] of Object.entries(v.bases || {})) {
    for (const [x, z] of pts) {
      const [px, py] = toPx(x, z);
      ctx.strokeStyle = color(team); ctx.lineWidth = 3;
      ctx.beginPath(); ctx.arc(px, py, S * 0.025, 0, Math.PI * 2); ctx.stroke();
      ctx.fillStyle = color(team); ctx.font = "bold 13px system-ui"; ctx.textAlign = "center";
      ctx.fillText(team === own ? "Twoja baza" : "Baza wroga", px, py - S * 0.032);
    }
  }
  ctx.restore();
}

function drawMarker() {
  if (!st.marker) return;
  const [px, py] = toPx(...st.marker);
  ctx.save();
  const circle = (m, color, dash) => {
    if (!(m > 0)) return;
    ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.setLineDash(dash);
    ctx.beginPath(); ctx.arc(px, py, metersToPx(m), 0, Math.PI * 2); ctx.stroke();
  };
  circle(+$("range").value, "#f5c542", []);
  circle(+$("view").value, "#64d2ff", [6, 6]);
  ctx.setLineDash([]);
  ctx.fillStyle = "#f5c542";
  ctx.beginPath(); ctx.arc(px, py, 5, 0, Math.PI * 2); ctx.fill();
  ctx.restore();
}

// ---------- interakcja ----------
function eventPx(e) {
  const r = canvas.getBoundingClientRect();
  return [((e.clientX - r.left) / r.width) * canvas.width, ((e.clientY - r.top) / r.height) * canvas.height];
}

function onClick(e) {
  if (!st.view || !st.view.bounds) return;
  st.marker = toWorld(...eventPx(e));
  draw();
}

function onHover(e) {
  const v = st.view, hover = $("hover");
  if (!v) return;
  const [px, py] = eventPx(e);
  const S = canvas.width;
  const sq = ROWS[Math.min(9, Math.floor((py / S) * 10))] + COLS[Math.min(9, Math.floor((px / S) * 10))];
  const parts = [sq];
  for (const l of v.layers) {
    if (!st.enabled[l.id] || !l.total) continue;
    const n = l.grid.length;
    const val = l.grid[Math.min(n - 1, Math.floor((py / S) * n))][Math.min(n - 1, Math.floor((px / S) * n))];
    if (val >= 0.06) parts.push(`${l.id}: ${Math.round(val * 100)}%`);
  }
  if (st.marker && v.bounds) {
    const [x, z] = toWorld(px, py);
    parts.push(`${Math.round(Math.hypot(x - st.marker[0], z - st.marker[1]))} m`);
  }
  hover.textContent = parts.join(" · ");
  const br = canvas.parentElement.getBoundingClientRect();
  hover.style.left = `${e.clientX - br.left + 14}px`;
  hover.style.top = `${e.clientY - br.top + 14}px`;
  hover.style.display = "block";
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

init().catch((err) => { $("info").textContent = `Błąd: ${err.message}`; });
