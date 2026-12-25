"use strict";

// Układ na jeden ekran: mapa na środku, panele po bokach. Gdy treść panelu się nie mieści,
// zmniejszamy cały panel, zamiast go przewijać. Na wąskim ekranie strona przewija się normalnie.

const WIDE = matchMedia("(min-width: 1251px) and (min-aspect-ratio: 7/5)");   // to samo w style.css
const MIN_ZOOM = 0.7;    // mniejszy tekst jest nieczytelny; wtedy panel dostaje pasek przewijania

function fitBox(box, inner) {
  inner.style.zoom = 1;
  if (!WIDE.matches || !box.clientHeight) return;
  const css = getComputedStyle(box);
  const room = box.clientHeight - parseFloat(css.paddingTop) - parseFloat(css.paddingBottom);
  for (let z = 1; z > MIN_ZOOM && inner.getBoundingClientRect().height > room; ) {
    z = Math.max(MIN_ZOOM, z - 0.04);
    inner.style.zoom = z;
  }
}

function setView(matrix) {
  document.body.classList.toggle("show-matrix", matrix);
  $("viewMap").setAttribute("aria-pressed", String(!matrix));
  $("viewMatrix").setAttribute("aria-pressed", String(matrix));
  scheduleLayout();
}

function layout() {
  // składy stoją po lewej, a gdy arta ma tam widok dowódcy, przechodzą na prawo
  const home = document.querySelector($("command").hidden ? "#colLeft .fit" : "#colRight .fit");
  const roster = $("roster");
  if (roster.parentElement !== home) {
    if (home.closest("#colLeft")) home.append(roster); else home.prepend(roster);
  }
  $("viewMatrix").disabled = $("matrix").hidden;
  if ($("matrix").hidden && document.body.classList.contains("show-matrix")) setView(false);
  for (const col of document.querySelectorAll("aside")) fitBox(col, col.firstElementChild);
  fitBox(document.querySelector(".board"), $("matrix"));
}

let layoutQueued = 0;
function scheduleLayout() {
  cancelAnimationFrame(layoutQueued);
  layoutQueued = requestAnimationFrame(layout);
}

$("viewMap").addEventListener("click", () => setView(false));
$("viewMatrix").addEventListener("click", () => setView(true));
window.addEventListener("resize", scheduleLayout);
const layoutWatch = new MutationObserver(scheduleLayout);
for (const el of [$("colLeft"), $("colRight"), $("matrix")]) {
  layoutWatch.observe(el, { childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
}
scheduleLayout();
