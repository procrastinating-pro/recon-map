"use strict";

// Kratka minimapy jak w grze: wiersze A–K bez I, kolumny 1–0.
const ROWS = "ABCDEFGHJK";
const COLS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"];
const COUNTDOWN_S = 35; // od wykrycia temp.wotreplay do końca odliczania (w przybliżeniu)
const VIEW_CAP = 445;   // gra nie pokazuje wrogów dalej niż 445 m, niezależnie od bonusów
const SPG = 4;
const TIERS = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI"];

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
  specs: {},         // "nacja:tag" -> parametry z plików gry
  vehicle: null,     // wybrany pojazd (z bitwy albo ręcznie)
  labels: new Map(), // etykieta z listy -> "nacja:tag"
  seen: {},          // jak często dany pojazd trafia się w bitwach (macierz starć)
  los: null,         // pole widzenia / zasięg arty z punktu analizy
  origin: null,      // punkt analizy: kliknięty, Twoja pozycja, spawn albo najlepsza pozycja (auto)
  originKey: null,
  command: null,     // widok dowódcy: miejsca dla sojuszników (tylko arta)
  commandPick: null, // etykieta miejsca wyróżnionego kliknięciem w panelu
  mxDistUser: false, // dystans w macierzy ustawiony ręcznie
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
  try { st.specs = await api("/api/vehicles"); } catch { st.specs = {}; }
  try { st.seen = await api("/api/seen"); } catch { st.seen = {}; }
  initMatrix();
  $("styleSel").value = localStorage.getItem("style") || "tactical";
  $("styleSel").addEventListener("change", () => { localStorage.setItem("style", $("styleSel").value); draw(); });
  // wersja 2 ustawień: wszystko domyślnie włączone (stare odznaczenia z localStorage kasujemy raz)
  if (localStorage.getItem("optsVersion") !== "2") {
    for (const k of ["optSymbols", "optPhase", "optOwnPhase", "optLos", "optLivePos", "layers"]) localStorage.removeItem(k);
    localStorage.setItem("optsVersion", "2");
  }
  for (const id of ["optSymbols", "optPhase", "optOwnPhase", "optLos", "optTier", "optCommand"]) {
    const saved = localStorage.getItem(id);
    if (saved !== null) $(id).checked = saved === "1";
    $(id).addEventListener("change", () => {
      localStorage.setItem(id, $(id).checked ? "1" : "0");
      if (id === "optLos") updateLos(); else if (id === "optTier") loadView();
      else if (id === "optCommand") updateCommand(); else draw();
    });
  }
  $("optLivePos").checked = localStorage.getItem("optLivePos") !== "0";
  $("optLivePos").addEventListener("change", () => {
    localStorage.setItem("optLivePos", $("optLivePos").checked ? "1" : "0");
    pollLive();
  });
  fillVehicleList();
  $("vehIn").addEventListener("change", () => {
    const key = findVehicle($("vehIn").value);
    if (key) { $("follow").checked = false; selectVehicle(key); }
  });
  $("viewBonus").value = localStorage.getItem("viewBonus") || "0.1";
  $("viewBonus").addEventListener("change", () => {
    localStorage.setItem("viewBonus", $("viewBonus").value);
    applyRanges();
    renderMatrix();
    updateLos();
  });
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
  $("view").addEventListener("input", () => {
    draw();
    clearTimeout(st.losTimer);
    st.losTimer = setTimeout(updateLos, 250);
  });
  $("clearRange").addEventListener("click", () => { st.marker = null; refreshOrigin(true); });
  $("follow").addEventListener("change", () => { st.lastLiveKey = null; pollLive(); });
  canvas.addEventListener("click", onClick);
  canvas.addEventListener("mousemove", onHover);
  canvas.addEventListener("mouseleave", () => {
    for (const id of ["hover", "crossX", "crossY"]) $(id).style.display = "none";
  });

  const saved = localStorage.getItem("vehicle");
  if (saved && st.specs[saved]) selectVehicle(st.labels.get(vehicleLabel(saved, st.specs[saved])) || saved, false);
  await loadView();
  pollLive();
  setInterval(pollLive, 2000);
  setInterval(renderHud, 1000);
  setInterval(() => { if ($("phaseSel").value === "auto") loadView(true); }, 15000);
}

function fillVehicleList() {
  const entries = Object.entries(st.specs).filter(([, v]) => v.name)
    .sort((a, b) => a[1].name.localeCompare(b[1].name, "pl"));
  st.labels.clear();
  // Gra ma warianty o tej samej nazwie (_IGR, _StoryMode, _NewOnBoarding), często z jednym pociskiem.
  // Bierzemy ten z replayów, a bez nich o najkrótszym tagu, czyli zwykły czołg.
  const better = (a, b) => (st.seen[a] || 0) - (st.seen[b] || 0) || b.length - a.length;
  for (const [key, v] of entries) {
    const label = vehicleLabel(key, v), old = st.labels.get(label);
    if (!old || better(key, old) > 0) st.labels.set(label, key);
  }
  $("vehList").innerHTML = [...st.labels.keys()].map((label) => `<option value="${esc(label)}"></option>`).join("");
}

function currentPhase() {
  const sel = $("phaseSel").value;
  if (sel !== "auto") return sel;
  if (st.live.status !== "battle" || !$("follow").checked) return "all";
  const t = Date.now() / 1000 - st.live.started - COUNTDOWN_S;
  const [early, mid] = st.meta.phase_bounds;
  return t < early ? "early" : t < mid ? "mid" : "late";
}

// Górny pasek: co jest na mapie i czas trwającej bitwy (przybliżony, jak automatyczna faza).
function renderHud() {
  const v = st.view, L = st.live;
  $("hudMap").textContent = v ? v.display : "—";
  $("hudTeam").textContent = v ? $("teamSel").value : "—";
  $("hudPhase").textContent = v ? phaseLabel(currentPhase()) : "—";
  $("hudBattles").textContent = v ? v.battles[0] + v.battles[1] : "—";
  const clock = $("hudClock"), on = L.status === "battle" && L.started;
  clock.classList.toggle("on", !!on);
  if (!on) { clock.textContent = "--:--"; return; }
  const t = Math.round(Date.now() / 1000 - L.started - COUNTDOWN_S), a = Math.abs(t);
  clock.textContent = `${t < 0 ? "−" : ""}${String(Math.floor(a / 60)).padStart(2, "0")}:${String(a % 60).padStart(2, "0")}`;
}

let loadSeq = 0;
async function loadView(quiet = false) {
  const name = $("mapSel").value;
  if (!name) { st.view = null; renderHud(); draw(); return; }
  const phase = currentPhase();
  const veh = st.vehicle && st.specs[st.vehicle];
  const params = { name, cls: $("clsSel").value, team: $("teamSel").value, phase,
                   tier: veh && veh.level ? veh.level : 0, veh: st.vehicle || "",
                   tw: $("optTier").checked ? 1 : 0 };
  // skład bitwy: balistyka prawdziwej wrogiej arty (albo informacja, że jej nie ma)
  const roster = liveRoster();
  if (roster && roster.team && st.live.map === name && String(roster.team) === $("teamSel").value) {
    params.espg = roster.enemies.filter((r) => r.class === SPG && r.vehicle).map((r) => r.vehicle).join(",");
  }
  const key = Object.values(params).join("|");
  if (quiet && st.view && st.view._key === key) return;
  const seq = ++loadSeq;
  const q = new URLSearchParams(params);
  const view = await api(`/api/map?${q}`);
  if (seq !== loadSeq) return;
  view._key = key;
  if (!st.view || st.view.name !== view.name) {
    st.img = null;
    st.los = null;
    st.mxDistUser = false;
    if (view.minimap) {
      const img = new Image();
      img.onload = () => { st.img = img; draw(); };
      img.src = view.minimap;
    }
  }
  st.view = view;
  st.command = null;
  renderHud();
  renderLayerList();
  renderMatrix();
  renderPlan();
  refreshOrigin(true);
}

async function pollLive() {
  const pos = $("optLivePos").checked ? "&pos=1" : "";
  try { st.live = await api(`/api/state?client=1${pos}`); } catch { st.live = { status: "error" }; }
  if (st.live.data_version !== undefined) {
    if (st.dataVersion !== null && st.live.data_version !== st.dataVersion) onDataUpdated(st.live.last_update);
    st.dataVersion = st.live.data_version;
  }
  const el = $("live");
  el.className = `live ${st.live.status}`;
  const L = st.live;
  if (L.status === "battle") {
    const cls = st.meta.classes[L.vehicle_class], spec = st.specs[L.vehicle];
    const who = spec ? vehicleLabel(L.vehicle, spec) : cls ? cls.short : "?";
    el.textContent = L.team
      ? `W bitwie: ${L.map_display} · ${who} · drużyna ${L.team}`
      : `W bitwie: ${L.map_display} · ${who} · wybierz swój spawn`;
  } else if (L.status === "idle") {
    el.textContent = "W garażu – czekam na bitwę";
  } else if (L.status === "error") {
    el.textContent = `Błąd wykrywania: ${L.error || "brak połączenia"}`;
  } else {
    el.textContent = "Wykrywanie bitwy wyłączone (ustaw game_dir)";
  }

  renderHud();
  renderRoster();
  const rosterKey = L.roster ? `${L.roster.team}|${L.roster.enemies.length}` : "";
  if (rosterKey !== st.rosterKey) { st.rosterKey = rosterKey; renderMatrix(); loadView(true); updateCommand(); }
  refreshOrigin();
  if (L.status !== "battle" || !$("follow").checked) return;
  if (L.vehicle && L.vehicle !== st.vehicle && st.specs[L.vehicle]) { selectVehicle(L.vehicle, false); loadView(true); }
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

// ---------- pojazd i zasięgi ----------
function vehicleLabel(key, v) {
  const cls = st.meta.classes[v.class];
  return `${v.name} (${TIERS[v.level] || "?"}${cls ? " " + cls.short : ""})`;
}

function findVehicle(text) {
  if (st.labels.has(text)) return st.labels.get(text);
  const t = text.trim().toLowerCase();
  if (!t) return null;
  const hits = [...st.labels.values()].filter((k) => st.specs[k].name.toLowerCase() === t);
  return hits.length === 1 ? hits[0] : null;
}

// Pojazd z bitwy albo z listy: ustawia klasę i okręgi zasięgu z parametrów gry.
function selectVehicle(key, reload = true) {
  const v = st.specs[key];
  if (!v) return;
  st.vehicle = key;
  localStorage.setItem("vehicle", key);
  $("vehIn").value = vehicleLabel(key, v);
  const clsChanged = v.class !== null && v.class !== undefined && $("clsSel").value !== String(v.class);
  if (clsChanged) $("clsSel").value = String(v.class);
  applyRanges();
  st.mxDistUser = false;
  renderMatrix();
  if (reload) loadView(); else refreshOrigin(true);
}

function viewRange(v) {
  return v.view ? Math.min(VIEW_CAP, Math.round(v.view * (1 + +$("viewBonus").value))) : null;
}

function applyRanges() {
  const v = st.vehicle && st.specs[st.vehicle];
  if (!v) { $("vehInfo").textContent = ""; return; }
  if (v.range) $("range").value = v.range;
  const view = viewRange(v);
  if (view) $("view").value = view;
  const parts = [];
  if (v.gun) parts.push(v.gun);
  if (v.range) parts.push(`zasięg ${v.range} m`);
  if (v.view) parts.push(`widzenie ${v.view} m bazowo${view !== v.view ? ` → ${view} m` : ""}`);
  if (v.shell_speed) parts.push(`pocisk ${Math.round(v.shell_speed)} m/s`);
  $("vehInfo").textContent = parts.join(" · ");
  draw();
}

// Czas lotu pocisku na odległość d (płaski teren, niski tor jak w grze). null = poza zasięgiem.
function flightTime(v, d) {
  if (!v || !v.shell_speed) return null;
  if (v.range && d > v.range) return null;
  const g = v.gravity || 9.81, sp = v.shell_speed;
  const s2 = (d * g) / (sp * sp);
  if (s2 > 1) return null;
  const theta = 0.5 * Math.asin(s2);
  return d / (sp * Math.cos(theta));
}

// Serwer dołożył nowe bitwy do heatmap: odśwież listę map i bieżący widok.
async function onDataUpdated(info) {
  const meta = await api("/api/meta");
  st.meta.maps = meta.maps;
  try { st.specs = await api("/api/vehicles"); fillVehicleList(); } catch { /* zostają poprzednie */ }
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
  n.textContent = info && info.source === "extract"
    ? "Zaktualizowano mapy i pojazdy z plików gry"
    : `Heatmapy zaktualizowane${src}: +${k} ${battlesWord(k)}${maps ? ` (${maps})` : ""}`;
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
      if (!(l.id in st.enabled)) st.enabled[l.id] = true;   // wszystkie warstwy włączone na start
      const amount = l.unit === "count" ? `${l.total} zgon.` : `${Math.round(l.total / 60)} min`;
      const tip = `Pojazdów w danych: ${l.n}` + (l.unit === "count" ? "" : `, łączny czas: ${amount}`) +
        (l.damage ? `, zadane obrażenia: ${l.damage.toLocaleString("pl")} HP` : "") +
        (l.low ? ". Za mało danych – traktuj orientacyjnie." : "");
      return `<label class="layer ${l.total ? "" : "empty"}">
        <input type="checkbox" data-id="${l.id}" ${st.enabled[l.id] ? "checked" : ""}>
        ${l.style === "marks" ? `<span class="sw mark" style="color:${l.color}">×</span>`
                              : `<span class="sw" style="background:${l.color}"></span>`}${esc(l.label)}
        <small class="n ${l.low ? "low" : ""}" title="${esc(tip)}">n=${l.n}${l.low ? " ⚠" : ""}</small></label>`;
    }).join("");
    box.querySelectorAll("input").forEach((inp) =>
      inp.addEventListener("change", () => { st.enabled[inp.dataset.id] = inp.checked; draw(); }));
  }
  const b = v ? v.battles : [0, 0];
  const low = v && v.layers.some((l) => st.enabled[l.id] && l.low);
  $("info").textContent = v
    ? `Dane: ${b[0]} ${battlesWord(b[0])} ze spawnu 1, ${b[1]} ze spawnu 2. ${tierText(v.tier_info)}` +
      `Faza: ${phaseLabel(currentPhase())}.` + (low ? " ⚠ = mało danych, dodaj replaye." : "")
    : "";
  $("info").title = "n = ile pojazdów danej klasy jest w danych. ⚠ = poniżej 10 (po zważeniu): mało wiarygodne, " +
    "dodaj replaye: ./wot.sh import <folder>. Wrogów widać w replayach tylko po wykryciu.";
}

function tierText(t) {
  if (!t) return "";
  const lvl = TIERS[t.tier] || t.tier;
  const cls = st.meta.classes[$("clsSel").value];
  const own = t.vehicles ? `Czołgi ${cls ? cls.short : ""} z poziomu ${lvl}: ${t.vehicles_same} z ${t.vehicles}` +
    `${t.vehicles_same < t.vehicles ? ", pozostałe liczą się słabiej" : ""}. ` : "";
  if (t.same === t.battles) return `Wszystkie z Twojego poziomu (${lvl}). ${own}`;
  return own + (t.same ? `Bitwy z Twojego poziomu (${lvl}): ${t.same}, pozostałe liczą się słabiej. `
                : `Żadna nie jest z Twojego poziomu (${lvl}), traktuj orientacyjnie. `);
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
  const artyReach = st.los && st.los.kind === "reach" && st.origin && $("optLos").checked;
  if (st.img) ctx.drawImage(st.img, 0, 0, S, S);
  if (st.img) { ctx.fillStyle = "rgba(0,0,0,.3)"; ctx.fillRect(0, 0, S, S); } // kontrast dla heatmap
  else { ctx.fillStyle = "#22262b"; ctx.fillRect(0, 0, S, S); }

  if (v.bounds) {
    ctx.save();
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    const reach = reachCircle();
    const tactical = $("styleSel").value === "tactical";
    for (const l of v.layers) {
      if (!st.enabled[l.id] || !l.total) continue;
      if (l.style === "marks") continue; // znaczniki rysujemy na wierzchu, po heatmapach
      if (artyReach && l.id === "cover") continue; // przy zasięgu arty sam kontur, niżej
      const paint = tactical ? () => drawTacticalLayer(l) : (() => {
        const img = layerCanvas(l);
        return () => ctx.drawImage(img, 0, 0, S, S);
      })();
      if (reach && (l.id === "targets" || l.id === "counter")) {
        // arta: cele poza zasięgiem działa przygaszone, w zasięgu pełne
        ctx.globalAlpha = 0.22;
        paint();
        ctx.globalAlpha = 1;
        ctx.save();
        ctx.beginPath(); ctx.arc(reach[0], reach[1], reach[2], 0, Math.PI * 2); ctx.clip();
        paint();
        ctx.restore();
      } else {
        paint();
      }
    }
    ctx.restore();
  }

  if (artyReach && v.bounds) {
    drawReach(st.los);
    for (const l of v.layers) if (l.id === "cover" && st.enabled[l.id] && l.total) drawCoverOutline(l);
  }
  drawGrid();   // po zasięgu arty, żeby litery i cyfry kratki zostały czytelne
  if (v.bounds) {
    if (st.los && st.los.kind !== "reach" && st.origin && $("optLos").checked) {
      drawLos(st.los, toPx(...st.origin.xy), metersToPx(st.los.r));
    }
    const tac = v.tactical || {};
    const arr = tac.arrival || {};
    if ($("optOwnPhase").checked) drawPhaseLines(arr.own, FRIEND, "LF");
    if ($("optPhase").checked) drawPhaseLines(arr.enemy, HOSTILE, "LF");
    for (const l of v.layers) if (l.style === "marks" && st.enabled[l.id] && l.total) drawMarks(l);
    if ($("optSymbols").checked && tac.symbols) drawSymbols(tac.symbols, toPx);
    drawCommand();
    drawPoints();
    drawMarker();
  }
}

// Warstwa zdarzeń (zgony): "×" w komórce, większy i mocniejszy przy większej liczbie.
function drawMarks(layer) {
  const g = layer.grid, n = g.length, S = canvas.width, cell = S / n;
  ctx.save();
  ctx.lineCap = "round";
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    const v = g[y][x];
    if (v <= 0) continue;
    const cx = (x + 0.5) * cell, cy = (y + 0.5) * cell, r = 3.5 + 3.5 * Math.min(1, v);
    ctx.globalAlpha = 0.55 + 0.45 * Math.min(1, v);
    for (const [w, color] of [[4.5, "rgba(0,0,0,.75)"], [2, layer.color]]) {
      ctx.lineWidth = w; ctx.strokeStyle = color;
      ctx.beginPath();
      ctx.moveTo(cx - r, cy - r); ctx.lineTo(cx + r, cy + r);
      ctx.moveTo(cx + r, cy - r); ctx.lineTo(cx - r, cy + r);
      ctx.stroke();
    }
  }
  ctx.restore();
}

function reachCircle() {
  if (!st.origin || $("clsSel").value !== String(SPG) || !(+$("range").value > 0)) return null;
  const [px, py] = toPx(...st.origin.xy);
  return [px, py, metersToPx(+$("range").value)];
}

function drawGrid() {
  const S = canvas.width, step = S / 10;
  ctx.save();
  ctx.strokeStyle = "rgba(214,224,200,.16)";
  ctx.lineWidth = 1;
  for (let i = 1; i < 10; i++) {
    ctx.beginPath(); ctx.moveTo(i * step, 0); ctx.lineTo(i * step, S); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(0, i * step); ctx.lineTo(S, i * step); ctx.stroke();
  }
  // krzyżyki na przecięciach i podziałka na brzegach, jak na mapie sztabowej
  ctx.strokeStyle = "rgba(226,234,214,.55)";
  ctx.beginPath();
  for (let i = 1; i < 10; i++) for (let j = 1; j < 10; j++) {
    const x = i * step, y = j * step;
    ctx.moveTo(x - 4, y); ctx.lineTo(x + 4, y); ctx.moveTo(x, y - 4); ctx.lineTo(x, y + 4);
  }
  for (let i = 1; i < 50; i++) {
    const p = (i * step) / 5, len = i % 5 ? 4 : 9;
    ctx.moveTo(p, 0); ctx.lineTo(p, len); ctx.moveTo(p, S); ctx.lineTo(p, S - len);
    ctx.moveTo(0, p); ctx.lineTo(len, p); ctx.moveTo(S, p); ctx.lineTo(S - len, p);
  }
  ctx.stroke();
  ctx.restore();
  for (let i = 0; i < 10; i++) {
    haloText(ROWS[i], 16, (i + 0.5) * step, "#d6dfc8", 13);
    haloText(COLS[i], (i + 0.5) * step, S - 16, "#d6dfc8", 13);
  }
  ctx.save();
  ctx.restore();
}

function drawPoints() {
  const v = st.view, own = $("teamSel").value, S = canvas.width;
  const color = (team) => (team === own ? FRIEND : HOSTILE);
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
      const c = team === own ? FRIEND : HOSTILE;
      ctx.lineWidth = 6; ctx.strokeStyle = "rgba(0,0,0,.8)";
      ctx.beginPath(); ctx.arc(px, py, S * 0.025, 0, Math.PI * 2); ctx.stroke();
      ctx.lineWidth = 3; ctx.strokeStyle = c; ctx.setLineDash(team === own ? [] : [6, 4]);
      ctx.beginPath(); ctx.arc(px, py, S * 0.025, 0, Math.PI * 2); ctx.stroke();
      ctx.setLineDash([]);
      haloText(team === own ? "OBJ · TWOJA BAZA" : "OBJ · BAZA WROGA", px, py - S * 0.034, c, 12);
    }
  }
  ctx.restore();
}

function drawMarker() {
  const o = st.origin;
  if (!o) return;
  const [px, py] = toPx(...o.xy);
  ctx.save();
  const circle = (m, color, dash) => {
    if (!(m > 0)) return;
    ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.setLineDash(dash);
    ctx.beginPath(); ctx.arc(px, py, metersToPx(m), 0, Math.PI * 2); ctx.stroke();
  };
  circle(+$("range").value, "#ffffff", []);
  circle(+$("view").value, "#64d2ff", [6, 6]);
  ctx.setLineDash([]);
  ctx.fillStyle = o.kind === "live" ? FRIEND : "#ffffff";
  ctx.strokeStyle = "#000"; ctx.lineWidth = 2;
  ctx.beginPath(); ctx.arc(px, py, o.kind === "live" ? 7 : 5, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
  ctx.restore();
  if (o.kind === "live") haloText("TY", px, py - 14, FRIEND, 12);
  else if (o.kind === "spawn") haloText("SPAWN", px, py - 12, "#ffffff", 10);
  // na żywo: Twoja pozycja zawsze widoczna, nawet gdy analiza jest z innego punktu
  const L = liveHere();
  if (L && L.position && o.kind !== "live") {
    const [lx, ly] = toPx(...L.position);
    ctx.save();
    ctx.fillStyle = FRIEND; ctx.strokeStyle = "#000"; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(lx, ly, 7, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    ctx.restore();
    haloText("TY", lx, ly - 14, FRIEND, 12);
  }
}

// ---------- interakcja ----------
function eventPx(e) {
  const r = canvas.getBoundingClientRect();
  return [((e.clientX - r.left) / r.width) * canvas.width, ((e.clientY - r.top) / r.height) * canvas.height];
}

function onClick(e) {
  if (!st.view || !st.view.bounds) return;
  st.marker = toWorld(...eventPx(e));
  refreshOrigin(true);
}

function liveHere() {
  const L = st.live;
  return L && L.status === "battle" && st.view && L.map === st.view.name ? L : null;
}

function liveRoster() {
  const L = st.live;
  return L && L.status === "battle" && L.roster ? L.roster : null;
}

// Skąd liczyć pole widzenia / tor lotu: bez klikania. Kolejność: kliknięty punkt → Twoja
// pozycja na żywo (opcja) → Twój spawn w trwającej bitwie → najlepsza pozycja (arta: największe
// pokrycie celów, inne klasy: P1).
function analysisOrigin() {
  const v = st.view;
  if (!v || !v.bounds) return null;
  if (st.marker) return { xy: st.marker, kind: "click", label: "kliknięty punkt" };
  const L = liveHere();
  if (L && L.position && $("optLivePos").checked) return { xy: L.position, kind: "live", label: "Twoja pozycja (na żywo)" };
  if (L && L.spawn) return { xy: L.spawn, kind: "spawn", label: "Twój spawn" };
  const tac = v.tactical || {};
  if ($("clsSel").value === String(SPG) && tac.auto_reach) {
    return { xy: tac.auto_reach.xy, kind: "auto", label: `${tac.auto_reach.label} – najwięcej celów w zasięgu`,
             reach: tac.auto_reach };
  }
  const p1 = (tac.symbols || []).find((s) => s.side === "friend" && s.label === "P1");
  return p1 ? { xy: p1.xy, kind: "auto", label: "P1 – najlepsza pozycja Twojej klasy" } : null;
}

function refreshOrigin(force = false) {
  const o = analysisOrigin();
  const veh = st.vehicle || "";
  const key = o ? `${o.kind}|${Math.round(o.xy[0] / 10)}|${Math.round(o.xy[1] / 10)}|${$("clsSel").value}|${veh}` : "";
  if (!force && key === st.originKey) { draw(); return; }
  st.originKey = key;
  st.origin = o;
  $("origin").textContent = o ? `Liczone z: ${o.label}${o.kind === "click" ? " (Wyczyść = automatycznie)" : ""}` : "";
  updateLos();
  updateCommand();
}

// Arta z wybranym pojazdem: zamiast pola widzenia liczymy, dokąd pocisk doleci torem lotu.
function artyVehicle() {
  if ($("clsSel").value !== String(SPG)) return null;
  const veh = st.vehicle && st.specs[st.vehicle];
  if (veh && veh.class === SPG && veh.shell_speed && veh.gravity) return veh;
  // bez wybranej arty: typowa SPG (mediana) z poziomu wybranego pojazdu albo wszystkich
  const lvl = veh && veh.level;
  let spg = Object.values(st.specs).filter((v) => v.class === SPG && v.shell_speed && v.gravity);
  if (lvl && spg.some((v) => v.level === lvl)) spg = spg.filter((v) => v.level === lvl);
  if (!spg.length) return null;
  const med = (k) => spg.map((v) => v[k]).sort((a, b) => a - b)[spg.length >> 1];
  return { shell_speed: med("shell_speed"), gravity: med("gravity"), elevation: 45 };
}

// Kliknięty punkt: pole widzenia (ucięte do 445 m), a dla arty zasięg ognia po torze lotu.
let losSeq = 0;
async function updateLos() {
  const v = st.view, o = st.origin;
  if (!$("optLos").checked || !o || !v || !v.has_terrain) { st.los = null; draw(); return; }
  const seq = ++losSeq;
  const base = { name: v.name, x: o.xy[0].toFixed(1), z: o.xy[1].toFixed(1) };
  const arty = artyVehicle();
  try {
    if (arty && o.reach) {
      st.los = { ...o.reach, kind: "reach" };   // policzone już na serwerze razem z pokryciem celów
    } else if (arty) {
      const q = new URLSearchParams({ ...base, v: arty.shell_speed, g: arty.gravity, elev: arty.elevation || 45 });
      const res = await api(`/api/reach?${q}`);
      if (seq !== losSeq) return;
      st.los = { ...res, kind: "reach" };
    } else {
      const r = Math.max(100, Math.min(VIEW_CAP, +$("view").value || VIEW_CAP));
      const res = await api(`/api/los?${new URLSearchParams({ ...base, r })}`);
      if (seq !== losSeq) return;
      st.los = { ...res, r, kind: "los" };
    }
  } catch { st.los = null; }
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
  const hint = arrivalHint(v.tactical, px / S, py / S);
  if (hint) parts.push(hint);
  if (st.origin && v.bounds) {
    const [x, z] = toWorld(px, py);
    const d = Math.hypot(x - st.origin.xy[0], z - st.origin.xy[1]);
    parts.push(`${Math.round(d)} m`);
    const veh = st.vehicle && st.specs[st.vehicle];
    const code = st.los && st.los.kind === "reach" ? reachAt(st.los, px / S, py / S) : null;
    if (code === "2") parts.push("tor zasłania teren lub budynek – nie doleci");
    else if (code === "0") parts.push("poza zasięgiem");
    else if (veh && String(veh.class) === $("clsSel").value) {
      const t = flightTime(veh, d);
      parts.push(t === null ? "poza zasięgiem" : `lot ~${t.toFixed(1)} s`);
    }
  }
  hover.textContent = parts.join(" · ");
  const br = canvas.parentElement.getBoundingClientRect();
  hover.style.left = `${e.clientX - br.left + 14}px`;
  hover.style.top = `${e.clientY - br.top + 14}px`;
  hover.style.display = "block";
  // przy prawym i dolnym brzegu podpowiedź przechodzi na drugą stronę kursora
  const cx = e.clientX - br.left, cy = e.clientY - br.top;
  if (cx + 14 + hover.offsetWidth > br.width) hover.style.left = `${Math.max(0, cx - 14 - hover.offsetWidth)}px`;
  if (cy + 14 + hover.offsetHeight > br.height) hover.style.top = `${cy - 14 - hover.offsetHeight}px`;
  $("crossX").style.left = `${(cx / br.width) * 100}%`;
  $("crossY").style.top = `${(cy / br.height) * 100}%`;
  $("crossX").style.display = $("crossY").style.display = "block";
}

// ---------- plan na start i skład bitwy ----------
function fmtS(t) {
  return t === null || t === undefined ? "?" : `${Math.floor(t / 60)}:${String(Math.round(t % 60)).padStart(2, "0")}`;
}

function renderPlan() {
  const box = $("plan"), tac = st.view && st.view.tactical;
  const plan = (tac && tac.plan) || [];
  const spg = $("clsSel").value === String(SPG);
  if (!plan.length && !(tac && tac.no_enemy_arty)) { box.hidden = true; return; }
  const short = (c) => (st.meta.classes[c] ? st.meta.classes[c].short : "?");
  const rows = plan.map((p) => {
    const bits = [];
    if (p.own !== null && p.own !== undefined) bits.push(`dojazd ~${fmtS(p.own)}`);
    if (p.enemy !== undefined) bits.push(`wróg ${short(p.enemy_cls)} najwcześniej ~${fmtS(p.enemy)}`);
    let verdict = "";
    if (p.first === true) verdict = `<span class="ok">zdążysz</span>`;
    else if (p.first === false) verdict = `<span class="no">wróg może być pierwszy</span>`;
    if (spg && p.cover !== undefined) {
      const c = p.cover >= 70 ? "ok" : p.cover >= 45 ? "mid" : "no";
      bits.unshift(`<span class="${c}">trafisz ${p.cover}% celów</span>`);
    }
    if (!bits.length && !verdict) bits.push("za mało danych o czasach");
    if (p.battles !== undefined) {
      bits.unshift(`<span class="${p.battles > 1 ? "" : "mid"}" title="W tylu bitwach Twoja klasa stała tu albo stąd strzelała (w wybranej fazie)">` +
        `${p.battles} ${battlesWord(p.battles)}</span>`);
    }
    return `<div class="row" data-label="${p.label}" title="Kliknij, by liczyć z tej pozycji">
      <span class="tag">${p.label}</span><span>${bits.join(" · ")}${verdict ? " → " + verdict : ""}</span></div>`;
  });
  const notes = [];
  if (tac.no_enemy_arty) notes.push("W tej bitwie nie ma wrogiej arty – osłona przed nią niepotrzebna.");
  if (spg && plan.some((p) => p.cover !== undefined)) notes.push("% celów: typowe pozycje wroga, do których pocisk doleci (tor lotu nad terenem i budynkami).");
  box.innerHTML = `<h3>Plan na start</h3>${rows.join("")}${notes.map((n) => `<div class="note">${esc(n)}</div>`).join("")}`;
  box.hidden = false;
  box.querySelectorAll(".row[data-label]").forEach((el) => el.addEventListener("click", () => {
    const sym = (tac.symbols || []).find((s) => s.side === "friend" && s.label === el.dataset.label);
    if (sym) { st.marker = sym.xy; refreshOrigin(true); }
  }));
}

function renderRoster() {
  const box = $("roster"), R = liveRoster();
  if (!R) { box.hidden = true; return; }
  const name = (r) => (r.vehicle && st.specs[r.vehicle] ? st.specs[r.vehicle].name : (r.vehicle || "?").split(":")[1]);
  const tier = (r) => (r.vehicle && st.specs[r.vehicle] ? TIERS[st.specs[r.vehicle].level] : "");
  const group = (list) => st.meta.classes.map((c) => {
    const vs = list.filter((r) => r.class === c.id);
    if (!vs.length) return "";
    return `<div class="cls"><span class="k">${c.short} ${vs.length}</span><span>${vs.map((r) =>
      `<span class="veh ${c.id === SPG ? "spg" : ""}" title="${esc(r.name)}"><b>${esc(name(r))}</b> ${tier(r)}</span>`).join(", ")}</span></div>`;
  }).join("");
  if (!R.team) {
    box.innerHTML = `<h3>Skład bitwy</h3><div class="note">Drużyna jeszcze nieznana (czekam na spawn).</div>`;
  } else {
    const spg = R.enemies.filter((r) => r.class === SPG).length;
    box.innerHTML = `<h3>Wrogowie (${R.enemies.length}) · arta: ${spg || "brak"}</h3>${group(R.enemies)}
      <div class="side"><h3>Sojusznicy (${R.allies.length})</h3>${group(R.allies)}</div>`;
  }
  box.hidden = false;
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

init().catch((err) => { $("info").textContent = `Błąd: ${err.message}`; });
