"use strict";
// Macierz starć: Twoje działo przeciw typowym przeciwnikom (i odwrotnie) na zadanym dystansie.
// Dane z plików gry (/api/vehicles): nominalny pancerz [przód, bok, tył] kadłuba i wieży,
// pociski z przebiciem na 100 i 500 m, HP, przeładowanie, kamuflaż. Korzysta z globalnych st, $, esc.

const MX_TOP = 12;      // ilu najczęstszych przeciwników pokazać
const MX_TIERS = 2;     // matchmaking: ±2 poziomy

function penAt(shell, d) {
  if (!shell || !shell.pen) return 0;
  const [p100, p500] = shell.pen;
  if (d <= 100) return p100;
  if (d >= 500) return p500;
  return p100 + ((p500 - p100) * (d - 100)) / 400;
}

function shellLabel(shell, d) {
  if (!shell) return "—";
  const info = [shell.caliber && `kaliber ${shell.caliber} mm`, shell.damage && `obrażenia ${shell.damage}`].filter(Boolean).join(", ");
  return `<span title="${info}"><b>${esc(shell.kind)}</b> ${Math.round(penAt(shell, d))} mm</span>`;
}

function shotsToKill(shell, hp) {
  return shell && shell.damage && hp ? Math.ceil(hp / shell.damage) : "—";
}

// DPM pocisku na tle podstawowego pocisku drugiej strony; kolor zawsze z Twojego punktu widzenia.
function dpmCell(value, other, mine) {
  if (!value) return "—";
  const [a, b] = mine ? [value, other] : [other, value];
  const cls = !other ? "" : a > b * 1.15 ? "ok" : a * 1.15 < b ? "no" : "mid";
  return `<span class="pen ${cls}">${value}</span>`;
}

// Ocena: ok = pewne, mid = zależy od kąta, no = nie przebije.
function penCell(shell, pen, armor) {
  if (!shell || armor === null || armor === undefined) return `<span class="pen">—</span>`;
  if (armor <= 0) return `<span class="pen ok">0 mm</span>`;
  const ovm = shell && shell.caliber && shell.kind !== "HE" && shell.caliber > 3 * armor;
  const ratio = pen / armor;
  const cls = ovm || ratio >= 1.8 ? "ok" : ratio >= 1.1 ? "mid" : "no";
  const txt = ovm ? `OVM ${armor}` : `${Math.round(pen)}/${armor}`;
  return `<span class="pen ${cls}" title="przebicie ${Math.round(pen)} mm, pancerz ${armor} mm${ovm ? ", przebicie kalibrem" : ""}">${txt}</span>`;
}

function dpm(v, shell) {
  if (!shell || !shell.damage || !v.reload) return null;
  return Math.round((shell.damage * 60) / v.reload);
}

// Zasięg, z którego obserwator o zasięgu widzenia `view` wykryje cel o kamuflażu `camo` (na postoju).
function detectAt(view, camo) {
  if (!view || camo === undefined || camo === null) return null;
  const v = Math.min(VIEW_CAP, view);
  return Math.round(Math.max(50, v - (v - 50) * camo));
}

function mxEnemies(me) {
  const lvl = me.level || 0;
  const extra = JSON.parse(localStorage.getItem("mxExtra") || "[]").filter((k) => st.specs[k]);
  // trwająca bitwa ze znanym składem: dokładnie ci przeciwnicy, z którymi grasz
  const roster = typeof liveRoster === "function" ? liveRoster() : null;
  if (roster && roster.team && roster.enemies.length) {
    const count = {};
    for (const r of roster.enemies) if (r.vehicle && st.specs[r.vehicle]) count[r.vehicle] = (count[r.vehicle] || 0) + 1;
    const auto = Object.keys(count).filter((k) => !extra.includes(k))
      .sort((a, b) => (st.specs[b].level || 0) - (st.specs[a].level || 0) || count[b] - count[a]);
    return { extra, auto, battle: count };
  }
  const auto = Object.entries(st.seen || {})
    .filter(([k]) => k !== st.vehicle && st.specs[k] && !extra.includes(k))
    .filter(([k]) => Math.abs((st.specs[k].level || 0) - lvl) <= MX_TIERS)
    .sort((a, b) => b[1] - a[1]).slice(0, MX_TOP).map(([k]) => k);
  return { extra, auto };
}

function renderMatrix() {
  const box = $("matrix");
  const me = st.vehicle && st.specs[st.vehicle];
  if (!me || !me.shells) { box.hidden = true; return; }
  box.hidden = false;
  const tac = st.view && st.view.tactical;
  const eng = tac && tac.engage;
  if (!st.mxDistUser && eng) $("mxDist").value = Math.max(25, Math.min(700, Math.round(eng.median / 25) * 25));
  const d = +$("mxDist").value;
  $("mxDistVal").textContent = `${d} m`;
  $("mxWho").textContent = `${me.name} · ${me.gun || ""}` +
    (typeof liveRoster === "function" && liveRoster() && liveRoster().team ? " · przeciwnicy z bieżącej bitwy" : "") +
    (eng ? ` · typowy dystans trafień Twojej klasy na tej mapie: ${eng.median} m (${eng.p25}–${eng.p75}, n=${eng.n})` : "");

  const myShells = me.shells;
  const bonus = +$("viewBonus").value;
  const myView = me.view ? me.view * (1 + bonus) : null;
  const { extra, auto, battle } = mxEnemies(me);

  const enemies = [...extra, ...auto];
  // jedna tabela na pocisk: Twój n-ty pocisk przeciw nim i ich n-ty pocisk przeciw Tobie
  const slots = Math.max(1, myShells.length, ...enemies.map((k) => (st.specs[k].shells || []).length));
  const row = (key, n) => {
    const e = st.specs[key];
    const ea = e.armor || {}, ma = me.armor || {};
    const hull = ea.hull || [], tur = ea.turret;
    const eShells = e.shells || [];
    const mine = myShells[n], theirs = eShells[n];
    const mh = ma.hull || [], mt = ma.turret;
    const my = (armor) => penCell(mine, penAt(mine, d), armor);
    const his = (armor) => penCell(theirs, penAt(theirs, d), armor);
    const myDpm = dpm(me, myShells[0]), eDpm = dpm(e, eShells[0]);
    const iSee = detectAt(myView, e.camo && e.camo[0]);
    const heSees = detectAt(e.view ? e.view * (1 + bonus) : null, me.camo && me.camo[0]);
    const seeCls = iSee && heSees ? (iSee > heSees + 15 ? "ok" : iSee + 15 < heSees ? "no" : "mid") : "";
    const cls = st.meta.classes[e.class];
    return `<tr>
      <td class="name">${extra.includes(key) ? `<button class="x" data-del="${key}" title="usuń">×</button>` : ""}
        ${esc(e.name)} <small>${TIERS[e.level] || ""} ${cls ? cls.short : ""} · ${battle ? `w bitwie ${battle[key] || 0}×` : `${st.seen[key] || 0}×`}</small></td>
      <td>${e.hp || "—"}</td>
      <td class="grp">${my(hull[0])}</td>
      <td>${my(tur ? tur[0] : null)}</td>
      <td>${my(hull[1])}</td>
      <td>${my(hull[2])}</td>
      <td>${shotsToKill(mine, e.hp)}</td>
      <td>${dpmCell(dpm(me, mine), eDpm, true)}</td>
      <td class="shell grp">${shellLabel(theirs, d)}</td>
      <td>${his(mh[0])}</td>
      <td>${his(mt ? mt[0] : null)}</td>
      <td>${his(mh[1])}</td>
      <td>${shotsToKill(theirs, me.hp)}</td>
      <td>${dpmCell(dpm(e, theirs), myDpm, false)}</td>
      <td class="grp"><span class="pen ${seeCls}" title="Ty wykrywasz jego / on wykrywa Ciebie (na postoju, bez krzaków)">${iSee || "—"} / ${heSees || "—"} m</span></td>
    </tr>`;
  };

  $("mxTables").innerHTML = Array.from({ length: slots }, (_, n) => `<table>
    <thead>
      <tr><th class="mshell" colspan="2">Pocisk ${n + 1}: ${shellLabel(myShells[n], d)}</th>
        <th class="grp" colspan="6">Ty → on</th><th class="grp" colspan="6">On → Ty</th><th class="grp"></th></tr>
      <tr><th style="text-align:left">Przeciwnik</th><th>HP</th>
        <th class="grp">kadłub P</th><th>wieża P</th><th>bok</th><th>tył</th>
        <th title="trafień, by zniszczyć">strzały</th><th title="obrażenia na minutę">DPM</th>
        <th class="grp">pocisk</th><th>Twój kadłub</th><th>Twoja wieża</th><th>Twój bok</th>
        <th title="trafień, by zniszczyć">strzały</th><th title="obrażenia na minutę">DPM</th>
        <th class="grp" title="Ty wykrywasz jego / on wykrywa Ciebie">wykrycie</th></tr>
    </thead>
    <tbody>${enemies.map((key) => row(key, n)).join("") || `<tr><td colspan="15">Brak danych o przeciwnikach – dodaj ich polem „Dodaj”.</td></tr>`}</tbody></table>`).join("");
  $("mxTables").querySelectorAll("button[data-del]").forEach((b) => b.addEventListener("click", () => {
    const list = JSON.parse(localStorage.getItem("mxExtra") || "[]").filter((k) => k !== b.dataset.del);
    localStorage.setItem("mxExtra", JSON.stringify(list));
    renderMatrix();
  }));
}

function initMatrix() {
  $("mxDist").addEventListener("input", () => { st.mxDistUser = true; renderMatrix(); });
  $("mxAdd").addEventListener("change", () => {
    const key = findVehicle($("mxAdd").value);
    if (!key) return;
    const list = JSON.parse(localStorage.getItem("mxExtra") || "[]");
    if (!list.includes(key)) list.unshift(key);
    localStorage.setItem("mxExtra", JSON.stringify(list.slice(0, 10)));
    $("mxAdd").value = "";
    renderMatrix();
  });
}
