"use strict";

// Widok dowódcy (tylko arta): gdzie warto widzieć sojuszników danego typu. Liczy serwer (command.py)
// z zakończonych bitew, terenu, składu drużyny z ekranu ładowania i miejsca Twojej arty.

const ALLY = "#5fe0c8";   // inny niż niebieskie P1–P3, bo to nie są miejsca dla Ciebie
const ROLE_NAMES = {
  sniper: ["snajperski", "snajperskie"], assault: ["szturmowy", "szturmowe"], support: ["wsparcia", "wsparcia"],
  universal: ["uniwersalny", "uniwersalne"], break: ["przełamania", "przełamania"], wheeled: ["kołowy", "kołowe"],
};
const SITE_NAMES = { open: "otwarta linia strzału", closed: "osłony po bokach", mixed: "teren mieszany" };

// Skąd arta ma wspierać: kliknięty punkt albo jej pozycja na żywo, a dopóki stoi na spawnie
// (tam budynki zwykle zasłaniają wszystko), pozycja P, do której ma pojechać.
const LEFT_SPAWN_M = 100;
function commandOrigin() {
  const o = st.origin, auto = ((st.view && st.view.tactical) || {}).auto_reach;
  if (!o || !auto || o.kind === "click" || o.kind === "auto") return o;
  const L = liveHere(), spawn = L && L.spawn;
  const left = o.kind === "live" && spawn && Math.hypot(o.xy[0] - spawn[0], o.xy[1] - spawn[1]) > LEFT_SPAWN_M;
  return left ? o : { xy: auto.xy, kind: "auto", label: `${auto.label}, dopóki stoisz na spawnie` };
}

function commandParams() {
  const v = st.view;
  if (!$("optCommand").checked || !v || !v.layers.length || $("clsSel").value !== String(SPG)) return null;
  const veh = st.vehicle && st.specs[st.vehicle];
  const p = { name: v.name, team: $("teamSel").value,
              tier: veh && veh.level ? veh.level : 0, veh: st.vehicle || "", tw: $("optTier").checked ? 1 : 0 };
  const from = commandOrigin();
  if (from) {     // co 25 m: jadąca arta nie musi pytać serwera przy każdym ruchu
    p.x = Math.round(from.xy[0] / 25) * 25;
    p.z = Math.round(from.xy[1] / 25) * 25;
  }
  const roster = liveRoster();
  if (roster && roster.team && st.live.map === v.name && String(roster.team) === p.team) {
    const tags = (list, spg) => list.filter((r) => r.vehicle && (r.class === SPG) === spg).map((r) => r.vehicle).join(",");
    p.espg = tags(roster.enemies, true);
    p.allies = tags(roster.allies, false);
  }
  return p;
}

let commandSeq = 0;
async function updateCommand() {
  const p = commandParams();
  const key = p && JSON.stringify(p);
  if (st.command && st.command.key === key) return;
  const seq = ++commandSeq;
  if (!p) { st.command = null; renderCommand(); draw(); return; }
  let rows = [], missing = [];
  try { ({ rows, missing } = await api(`/api/command?${new URLSearchParams(p)}`)); } catch { /* panel znika, reszta mapy działa */ }
  if (seq !== commandSeq) return;
  st.command = { key, rows, missing, live: !!p.allies, from: (commandOrigin() || {}).label };
  if (!rows.some((r) => r.label === st.commandPick)) st.commandPick = null;
  renderCommand();
  draw();
}

function commandTitle(r) {
  const cls = CLS_SHORT[r.cls], many = r.vehicles.length > 1 ? 1 : 0;
  if (r.cls === 0 && !r.role) return `${cls} ${many ? "gąsienicowe" : "gąsienicowy"}`;
  return ROLE_NAMES[r.role] ? `${cls} ${ROLE_NAMES[r.role][many]}` : cls;
}

function commandBits(r) {
  const bits = [];
  if (r.kind === "fire") {
    if (r.battles) bits.push(`<span class="${r.battles > 1 ? "" : "mid"}">z ${r.battles} ${r.battles === 1 ? "bitwy" : "bitew"}</span>`);
    if (r.support !== null && r.support !== undefined) {
      const c = r.support >= 70 ? "ok" : r.support >= 45 ? "mid" : "no";
      bits.push(`<span class="${c}">wesprzesz ${r.support}% celów w pobliżu</span>`);
    }
    if (r.site) bits.push(SITE_NAMES[r.site]);
    if (r.hd) bits.push("hull-down");
  } else {
    bits.push(r.kind === "route" ? `trasa ${r.length} m, tu zawraca` : "stanowisko obserwacyjne");
    bits.push(`widzi ${r.see}% typowych celów` + (r.see ? `, z nich trafisz ${Math.round((100 * r.joint) / r.see)}%` : ""));
  }
  if (r.own !== null && r.own !== undefined) bits.push(`dojazd ~${fmtS(r.own)}`);
  if (r.cover) bits.push("osłona przed wrogą artą");
  return bits;
}

function renderCommand() {
  const box = $("command"), cmd = st.command;
  if (!cmd || !cmd.rows.length) { box.hidden = true; return; }
  const name = (t) => esc((st.specs[t] && st.specs[t].name) || t.split(":")[1]);
  const rows = cmd.rows.map((r) => `<div class="row ${r.label === st.commandPick ? "on" : ""}" data-label="${r.label}" title="Kliknij, by wyróżnić na mapie">
      <span class="tag">${r.label}</span><span><b>${commandTitle(r)}</b>${r.vehicles.length ? `: ${r.vehicles.map(name).join(", ")}` : ""}
      <small>${commandBits(r).join(" · ")}</small></span></div>`);
  const notes = [cmd.live ? "Czołgi z Twojej drużyny według listy z ekranu ładowania."
                          : "Bez trwającej bitwy: typowe rodzaje czołgów."];
  if (cmd.from) notes.push(`Twoje wsparcie liczone z: ${esc(cmd.from)}.`);
  if (cmd.missing.length) notes.push(`Bez miejsca (za mało danych albo stąd nie dosięgasz celów): ${cmd.missing.map(commandTitle).join(", ")}.`);
  notes.push("Pierwsze 2 minuty, tylko Twoja połowa mapy.");
  notes.push("To podpowiedź, nie ranking: miejsca są z zakończonych bitew i terenu, bez krzaków.");
  box.innerHTML = `<h3>Widok dowódcy · pierwsze starcie</h3>${rows.join("")}${notes.map((n) => `<div class="note">${n}</div>`).join("")}`;
  box.hidden = false;
  box.querySelectorAll(".row").forEach((el) => el.addEventListener("click", () => {
    st.commandPick = st.commandPick === el.dataset.label ? null : el.dataset.label;
    renderCommand();
    draw();
  }));
}

function drawCommand() {
  if (!st.command || !$("optCommand").checked) return;
  for (const r of st.command.rows) {
    const [px, py] = toPx(...r.xy), picked = r.label === st.commandPick;
    ctx.save();
    ctx.globalAlpha = st.commandPick && !picked ? 0.45 : 1;
    if (r.path) {
      const pts = r.path.map((p) => toPx(...p));
      ctx.lineJoin = ctx.lineCap = "round";
      for (const [w, color, dash] of [[6, "rgba(0,0,0,.75)", []], [2.6, ALLY, [10, 6]]]) {
        ctx.lineWidth = w; ctx.strokeStyle = color; ctx.setLineDash(dash);
        ctx.beginPath();
        pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        ctx.stroke();
      }
      ctx.setLineDash([]);
    }
    if (picked) {
      ctx.strokeStyle = ALLY; ctx.lineWidth = 3;
      ctx.beginPath(); ctx.arc(px, py, 30, 0, Math.PI * 2); ctx.stroke();
    }
    drawSymbol({ side: "friend", cls: r.cls, xy: r.xy, v: 0.3, label: `${r.label} ${CLS_SHORT[r.cls]}`, color: ALLY }, toPx);
    ctx.restore();
  }
}
