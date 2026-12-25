"use strict";
// Znakowanie taktyczne: kontury z kreskowaniem zamiast plam, linie fazowe (czasy dotarcia),
// symbole jednostek w stylu APP-6 (prostokąt = swoi, romb = wróg) i pole widzenia z punktu.
// Korzysta z globalnych: ctx, canvas (app.js).

const FRIEND = "#4da3ff";
const HOSTILE = "#ff3b30";
const MONO = 'ui-monospace, "DejaVu Sans Mono", Menlo, monospace';
const PHASE_LEVELS = [30, 60, 90, 120, 180, 240];

// ---------- izolinie (marching squares) ----------
// Wartości w środkach komórek (c+0.5, r+0.5). NaN = brak danych, kwadrat pomijany.
// Krawędzie: 0 = góra, 1 = prawo, 2 = dół, 3 = lewo.
const MS_CASES = {
  1: [[3, 2]], 2: [[2, 1]], 3: [[3, 1]], 4: [[0, 1]], 5: [[3, 0], [2, 1]], 6: [[0, 2]], 7: [[3, 0]],
  8: [[3, 0]], 9: [[0, 2]], 10: [[3, 2], [0, 1]], 11: [[0, 1]], 12: [[3, 1]], 13: [[2, 1]], 14: [[3, 2]],
};

function contourSegments(g, level) {
  const n = g.length, segs = [];
  const lerp = (v1, v2) => (v2 === v1 ? 0.5 : (level - v1) / (v2 - v1));
  for (let r = 0; r < n - 1; r++) {
    for (let c = 0; c < n - 1; c++) {
      const a = g[r][c], b = g[r][c + 1], cc = g[r + 1][c + 1], d = g[r + 1][c];
      if (Number.isNaN(a) || Number.isNaN(b) || Number.isNaN(cc) || Number.isNaN(d)) continue;
      const idx = (a >= level) << 3 | (b >= level) << 2 | (cc >= level) << 1 | (d >= level);
      const pairs = MS_CASES[idx];
      if (!pairs) continue;
      const x0 = c + 0.5, y0 = r + 0.5;
      const edge = (e) => {
        if (e === 0) return [x0 + lerp(a, b), y0];
        if (e === 1) return [x0 + 1, y0 + lerp(b, cc)];
        if (e === 2) return [x0 + lerp(d, cc), y0 + 1];
        return [x0, y0 + lerp(a, d)];
      };
      for (const [e1, e2] of pairs) segs.push([edge(e1), edge(e2)]);
    }
  }
  return segs;
}

// Łączy odcinki w łamane (żeby kreskowana linia nie zaczynała wzoru od nowa co komórkę).
function chain(segs) {
  const key = (p) => `${p[0].toFixed(4)},${p[1].toFixed(4)}`;
  const ends = new Map();
  segs.forEach((s, i) => {
    for (const p of s) {
      const k = key(p);
      if (!ends.has(k)) ends.set(k, []);
      ends.get(k).push(i);
    }
  });
  const used = new Uint8Array(segs.length), lines = [];
  for (let i = 0; i < segs.length; i++) {
    if (used[i]) continue;
    used[i] = 1;
    const line = [segs[i][0], segs[i][1]];
    for (const dir of [1, 0]) {          // dociągamy w obie strony
      for (;;) {
        const tip = dir ? line[line.length - 1] : line[0];
        const next = (ends.get(key(tip)) || []).find((j) => !used[j]);
        if (next === undefined) break;
        used[next] = 1;
        const s = segs[next];
        const other = key(s[0]) === key(tip) ? s[1] : s[0];
        if (dir) line.push(other); else line.unshift(other);
      }
    }
    lines.push(line);
  }
  return lines;
}

function strokeLines(lines, n, color, width, dash = [], halo = true) {
  const S = canvas.width, k = S / n;
  const path = new Path2D();
  for (const line of lines) {
    path.moveTo(line[0][0] * k, line[0][1] * k);
    for (let i = 1; i < line.length; i++) path.lineTo(line[i][0] * k, line[i][1] * k);
  }
  ctx.save();
  ctx.lineJoin = "round"; ctx.lineCap = "round";
  if (halo) {
    ctx.strokeStyle = "rgba(0,0,0,.7)"; ctx.lineWidth = width + 2.5; ctx.setLineDash(dash);
    ctx.stroke(path);
  }
  ctx.strokeStyle = color; ctx.lineWidth = width; ctx.setLineDash(dash);
  ctx.stroke(path);
  ctx.restore();
}

// ---------- kreskowanie ----------
const patterns = new Map();
function hatchPattern(color, cross) {
  const id = color + cross;
  if (patterns.has(id)) return patterns.get(id);
  const p = document.createElement("canvas");
  p.width = p.height = 10;
  const c = p.getContext("2d");
  c.fillStyle = color; c.globalAlpha = 0.1; c.fillRect(0, 0, 10, 10);
  c.globalAlpha = 0.6; c.strokeStyle = color; c.lineWidth = 1.4;
  c.beginPath(); c.moveTo(-1, 11); c.lineTo(11, -1); c.moveTo(-1, 1); c.lineTo(1, -1); c.moveTo(9, 11); c.lineTo(11, 9);
  if (cross) { c.moveTo(-1, -1); c.lineTo(11, 11); }
  c.stroke();
  const pat = ctx.createPattern(p, "repeat");
  patterns.set(id, pat);
  return pat;
}

function hatchFill(g, level, color, cross) {
  const n = g.length, S = canvas.width;
  const mask = document.createElement("canvas");
  mask.width = mask.height = n;
  const m = mask.getContext("2d"), im = m.createImageData(n, n);
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    const v = g[y][x];
    im.data[(y * n + x) * 4 + 3] = Number.isNaN(v) ? 0 : Math.max(0, Math.min(255, ((v - level) / 0.08 + 0.5) * 255));
  }
  m.putImageData(im, 0, 0);
  const off = document.createElement("canvas");
  off.width = off.height = S;
  const o = off.getContext("2d");
  o.imageSmoothingEnabled = true; o.imageSmoothingQuality = "high";
  o.drawImage(mask, 0, 0, S, S);
  o.globalCompositeOperation = "source-in";
  o.fillStyle = hatchPattern(color, cross);
  o.fillRect(0, 0, S, S);
  ctx.drawImage(off, 0, 0);
}

// Warstwa jako obszary: kreskowanie od 30% natężenia, kontur 30% cienki i 65% gruby.
function drawTacticalLayer(layer) {
  const g = layer.grid, n = g.length;
  const cross = layer.style === "hatch";
  const lo = cross ? 0.5 : 0.3;
  hatchFill(g, lo, layer.color, cross);
  // pomijamy "wysepki" z 1–2 komórek: same kontury bez znaczenia taktycznego
  const big = (lines) => lines.filter((l) => l.length >= 10);
  strokeLines(big(chain(contourSegments(g, lo))), n, layer.color, 1.4, cross ? [5, 4] : []);
  if (!cross) strokeLines(big(chain(contourSegments(g, 0.65))), n, layer.color, 2.6);
}

// ---------- linie fazowe ----------
function fmtTime(s) {
  return `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
}

function haloText(text, x, y, color, size = 12, align = "center") {
  ctx.save();
  ctx.font = `700 ${size}px ${MONO}`;
  ctx.textAlign = align; ctx.textBaseline = "middle";
  ctx.lineWidth = 3.5; ctx.strokeStyle = "rgba(0,0,0,.85)"; ctx.lineJoin = "round";
  ctx.strokeText(text, x, y);
  ctx.fillStyle = color; ctx.fillText(text, x, y);
  ctx.restore();
}

function drawPhaseLines(arrival, color, prefix) {
  if (!arrival) return;
  const n = arrival.length, S = canvas.width, k = S / n;
  // izolinia czasu L = granica obszaru "dotarli do L": liczymy na -t, żeby zachować >=
  const g = arrival.map((row) => row.map((t) => (t < 0 ? NaN : -t)));
  for (const L of PHASE_LEVELS) {
    const lines = chain(contourSegments(g, -L)).filter((l) => l.length > 3);
    if (!lines.length) continue;
    strokeLines(lines, n, color, 2, [9, 6]);
    const longest = lines.reduce((a, b) => (b.length > a.length ? b : a));
    const p = longest[Math.floor(longest.length / 2)];
    haloText(`${prefix} ${fmtTime(L)}`, p[0] * k, p[1] * k, color, 11);
  }
}

// ---------- symbole (APP-6, uproszczone) ----------
const CLS_SHORT = ["LT", "MT", "HT", "TD", "SPG"];

function drawSymbol(sym, toPx) {
  const [px, py] = toPx(sym.xy[0], sym.xy[1]);
  const friend = sym.side === "friend";
  const color = sym.color || (friend ? FRIEND : HOSTILE);
  const k = 0.85 + 0.35 * Math.min(1, sym.v || 0);
  ctx.save();
  ctx.translate(px, py);
  ctx.lineJoin = "round"; ctx.lineCap = "round";
  const frame = new Path2D();
  let w, h;
  if (sym.cls === "hd") {
    // stanowisko hull-down: łuk (grzbiet) nad podstawą
    w = 22 * k; h = 12 * k;
    frame.moveTo(-w / 2, h / 2); frame.lineTo(w / 2, h / 2);
    frame.moveTo(-w / 2 + 3, h / 2); frame.quadraticCurveTo(0, -h, w / 2 - 3, h / 2);
    ctx.strokeStyle = "rgba(0,0,0,.8)"; ctx.lineWidth = 5; ctx.stroke(frame);
    ctx.strokeStyle = color; ctx.lineWidth = 2.4; ctx.stroke(frame);
    ctx.restore();
    haloText("HD", px, py + h / 2 + 9, color, 10);
    return;
  }
  if (friend) {
    w = 30 * k; h = 20 * k;
    frame.rect(-w / 2, -h / 2, w, h);
  } else {
    w = h = 30 * k;
    frame.moveTo(0, -h / 2); frame.lineTo(w / 2, 0); frame.lineTo(0, h / 2); frame.lineTo(-w / 2, 0); frame.closePath();
  }
  ctx.fillStyle = friend ? "rgba(77,163,255,.28)" : "rgba(255,59,48,.28)";
  ctx.fill(frame);
  ctx.strokeStyle = "rgba(0,0,0,.85)"; ctx.lineWidth = 5; ctx.stroke(frame);
  ctx.strokeStyle = color; ctx.lineWidth = 2.4; ctx.stroke(frame);

  // ikona rodzaju wojsk wewnątrz ramki
  const iw = friend ? w * 0.62 : w * 0.42, ih = friend ? h * 0.5 : h * 0.3;
  ctx.strokeStyle = "#fff"; ctx.fillStyle = "#fff"; ctx.lineWidth = 2;
  ctx.beginPath();
  if (sym.cls === 0) {            // rozpoznanie (LT): ukośna kreska
    ctx.moveTo(-iw / 2, ih / 2); ctx.lineTo(iw / 2, -ih / 2); ctx.stroke();
  } else if (sym.cls === 1 || sym.cls === 2) {   // pancerne: owal (gąsienica)
    ctx.ellipse(0, 0, iw / 2, ih / 2, 0, 0, Math.PI * 2); ctx.stroke();
    if (sym.cls === 2) { ctx.beginPath(); ctx.moveTo(-iw / 2 + 4, 0); ctx.lineTo(iw / 2 - 4, 0); ctx.stroke(); }
  } else if (sym.cls === 3) {     // przeciwpancerne (TD): odwrócone V
    ctx.moveTo(-iw / 2, ih / 2); ctx.lineTo(0, -ih / 2); ctx.lineTo(iw / 2, ih / 2); ctx.stroke();
  } else if (sym.cls === 4) {     // artyleria: pełne koło
    ctx.arc(0, 0, Math.min(iw, ih) * 0.42, 0, Math.PI * 2); ctx.fill();
  }
  ctx.restore();
  const tag = (sym.label || CLS_SHORT[sym.cls] || "") +
    (sym.battles === undefined ? "" : ` · ${sym.battles} ${battlesWord(sym.battles)}`);
  if (friend) {
    ctx.save(); ctx.font = `700 12px ${MONO}`;
    const fits = px + w / 2 + 8 + ctx.measureText(tag).width <= canvas.width;
    ctx.restore();
    if (fits) haloText(tag, px + w / 2 + 4, py, color, 12, "left");
    else haloText(tag, px - w / 2 - 4, py, color, 12, "right");   // przy prawym brzegu mapy
  }
  else haloText(tag, px, py + h / 2 + 9, color, 10);
}

function drawSymbols(symbols, toPx) {
  // najpierw HD (małe), potem wróg, na końcu własne pozycje (najważniejsze na wierzchu)
  const order = (s) => (s.cls === "hd" ? 0 : s.side === "hostile" ? 1 : 2);
  for (const s of [...symbols].sort((a, b) => order(a) - order(b))) drawSymbol(s, toPx);
}

// ---------- pole widzenia ----------
function drawLos(los, center, radiusPx) {
  if (!los || !los.n) return;
  const n = los.n, S = canvas.width;
  const m = document.createElement("canvas");
  m.width = m.height = n;
  const c = m.getContext("2d"), im = c.createImageData(n, n);
  for (let i = 0; i < n * n; i++) if (los.vis[i] === "0") im.data[i * 4 + 3] = 255;
  c.putImageData(im, 0, 0);
  const off = document.createElement("canvas");
  off.width = off.height = S;
  const o = off.getContext("2d");
  o.imageSmoothingEnabled = true;
  o.drawImage(m, 0, 0, S, S);
  o.globalCompositeOperation = "source-in";
  o.fillStyle = "rgba(0,0,0,.42)";   // martwe pole: przyciemnione, bez kreskowania (czytelność)
  o.fillRect(0, 0, S, S);
  ctx.save();
  ctx.beginPath(); ctx.arc(center[0], center[1], radiusPx, 0, Math.PI * 2); ctx.clip();
  ctx.drawImage(off, 0, 0);
  ctx.restore();
}

// Arta: 0 = poza zasięgiem, 2 = tor zasłania teren albo budynek. Oba obszary tracą kolor
// i ciemnieją (kolor = doleci), a "zasłonięte" ma jeszcze rzadkie ukośne pasy i jasny obrys.
// Tło jest na tyle ciemne, że pasy widać tak samo na jasnych dachach, trawie i pod innymi warstwami.
let stripePat = null;
function stripePattern() {
  if (stripePat) return stripePat;
  const p = document.createElement("canvas"), d = 14;
  p.width = p.height = d;
  const c = p.getContext("2d");
  c.strokeStyle = "rgba(255,255,255,.5)"; c.lineWidth = 1.8;
  // "\", odwrotnie niż kreskowanie warstw "/", żeby się nie zlewały
  c.beginPath();
  for (const k of [-d, 0, d]) { c.moveTo(k - 2, -2); c.lineTo(k + d + 2, d + 2); }
  c.stroke();
  return (stripePat = ctx.createPattern(p, "repeat"));
}

// Maski i obrys liczymy raz na wynik: draw() woła to przy każdym odświeżeniu.
function reachShapes(reach) {
  if (reach.shapes) return reach.shapes;
  const n = reach.n, S = canvas.width;
  const area = (test, ...fills) => {
    const m = document.createElement("canvas");
    m.width = m.height = n;
    const c = m.getContext("2d"), im = c.createImageData(n, n);
    for (let i = 0; i < n * n; i++) if (test(reach.cells[i])) im.data[i * 4 + 3] = 255;
    c.putImageData(im, 0, 0);
    const off = document.createElement("canvas");
    off.width = off.height = S;
    const o = off.getContext("2d");
    o.imageSmoothingEnabled = true;
    o.drawImage(m, 0, 0, S, S);
    o.globalCompositeOperation = "source-in";
    o.fillStyle = fills[0]; o.fillRect(0, 0, S, S);
    o.globalCompositeOperation = "source-atop";
    for (const f of fills.slice(1)) { o.fillStyle = f; o.fillRect(0, 0, S, S); }
    return off;
  };
  const g = Array.from({ length: n }, (_, r) => Array.from({ length: n }, (_, c) => (reach.cells[r * n + c] === "2" ? 1 : 0)));
  reach.shapes = {
    gray: area((v) => v !== "1", "#808080"),
    far: area((v) => v === "0", "rgba(0,0,0,.55)"),
    blocked: area((v) => v === "2", "rgba(12,14,17,.66)"),
    stripes: area((v) => v === "2", stripePattern()),
    edge: chain(contourSegments(g, 0.5)).filter((l) => l.length >= 5),
  };
  return reach.shapes;
}

function drawReach(reach) {
  if (!reach || !reach.n) return;
  const sh = reachShapes(reach);
  ctx.save();
  ctx.globalCompositeOperation = "saturation";
  ctx.drawImage(sh.gray, 0, 0);
  ctx.restore();
  ctx.drawImage(sh.far, 0, 0);
  ctx.drawImage(sh.blocked, 0, 0);
  ctx.drawImage(sh.stripes, 0, 0);
  strokeLines(sh.edge, reach.n, "#f2f2f2", 1.5);
}

// Sam kontur osłony, na wierzchu zasięgu arty: dwie kratki naraz byłyby nieczytelne.
function drawCoverOutline(layer) {
  const g = layer.grid;
  strokeLines(chain(contourSegments(g, 0.5)).filter((l) => l.length >= 10), g.length, layer.color, 2, [6, 5]);
}

function reachAt(reach, fx, fy) {
  if (!reach || !reach.n) return null;
  const n = reach.n;
  return reach.cells[Math.min(n - 1, Math.floor(fy * n)) * n + Math.min(n - 1, Math.floor(fx * n))];
}

// Podpowiedź: kiedy która klasa wroga najwcześniej dociera do komórki pod kursorem.
function arrivalHint(tac, fx, fy) {
  const a = tac && tac.arrival;
  if (!a || !a.enemy_by_class) return null;
  const parts = [];
  for (const [cls, g] of Object.entries(a.enemy_by_class)) {
    const n = g.length, t = g[Math.min(n - 1, Math.floor(fy * n))][Math.min(n - 1, Math.floor(fx * n))];
    if (t >= 0) parts.push(`${CLS_SHORT[cls]} ${fmtTime(t)}`);
  }
  return parts.length ? `wróg najwcześniej: ${parts.join(" · ")}` : null;
}
