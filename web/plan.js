// The floor plan page. Every way of working on the plan is a module of its own; this one gives them the map, the pointer and the keys.
// A module may have: open(query), bar(), draw(), side(), down(e, p), move(e, p, held), up(e, p, moved), key(e), update(), close().
import { S, h, put, phone, planPicker, word } from "./util.js";
import { PlanMap } from "./map.js";
import { P, canUndo, takeBack, forgetSteps } from "./bench.js";
import * as areas from "./plan-areas.js";
import * as gateways from "./plan-gateways.js";
import * as cables from "./plan-cables.js";
import * as measure from "./plan-measure.js";
import * as accuracy from "./plan-accuracy.js";
const MODES = { areas: ["Areas", areas], gateways: ["Gateways", gateways], cables: ["Cables", cables], measure: ["Measure", measure], accuracy: ["Accuracy", accuracy] };
let main, name, mode, bar, panel, told, drawnFor;

export function render(m, query) {
  const q = Object.fromEntries(new URLSearchParams(query));
  main = m; name = MODES[q.mode] ? q.mode : "areas"; mode = MODES[name][1];
  if (Number(q.plan) && S.cfg.plans.some(p => p.id === Number(q.plan))) S.plan = Number(q.plan);
  drawnFor = null; forgetSteps();
  Object.assign(P, { show, draw, side, bar: tools, tell: text => { told.textContent = text || ""; told.hidden = !text; } });
  build(); mode.open?.(q); show();
  addEventListener("keydown", keys);
}
export function leave() { P.map?.watch.disconnect(); P.map = null; removeEventListener("keydown", keys); mode?.close?.(); mode = null; }
export function update() { mode?.update?.(); }

function build() {
  bar = h("div", { className: "bar" }); panel = h("div", { className: "panel" }); told = h("p", { className: "told", role: "status", hidden: true });
  put(main, h("nav", { className: "tabs", ariaLabel: "What to work on" }, Object.entries(MODES).map(([k, [t]]) =>
    h("a", { href: `#plan?mode=${k}`, "aria-current": k === name ? "page" : null }, word(t)))),
    h("div", { className: "split" }, h("div", { className: "sheet" }, bar, h("div", { className: "place" }), told), panel));
}
function show() {
  const plan = S.cfg.plans.find(p => p.id === S.plan), look = JSON.stringify(plan);
  if (look !== drawnFor) {            // another plan, or another picture or scale
    drawnFor = look; P.map?.watch.disconnect();
    const map = P.map = new PlanMap({ crop: name === "accuracy" || phone.matches && name === "cables", onresize: draw });
    map.el.classList.add(name === "accuracy" ? "tap" : "edit");
    let held = false, moved = false, x, y;
    const on = (type, f) => map.svg.addEventListener(type, f);
    on("pointerdown", e => {
      if (e.button) return;
      moved = false; x = e.clientX; y = e.clientY;
      held = mode.down?.(e, map.at(e)) !== false;
      if (held) { map.svg.setPointerCapture(e.pointerId); e.preventDefault(); document.activeElement?.blur(); }
    });
    on("pointermove", e => {
      if (held && !moved && Math.hypot(e.clientX - x, e.clientY - y) < 6) return;
      if (held) moved = true;
      mode.move?.(e, map.at(e), held);
    });
    on("pointerup", e => { if (held) { held = false; mode.up?.(e, map.at(e), moved); } });
    on("pointercancel", () => { held = false; mode.cancel?.(); show(); });
    put(main.querySelector(".place"), map.el);
  }
  draw(); tools(); side();
}
function draw() { if (P.map?.el.isConnected) mode?.draw(); }
function side() { if (mode) put(panel, mode.side()); }
function tools() {
  put(bar, planPicker(() => { mode.close?.(); mode.open?.({}); forgetSteps(); show(); }), mode.bar(),
    h("button", { className: "last", disabled: !canUndo(), onclick: takeBack }, "Undo"));
}
function keys(e) {
  if (document.querySelector("dialog[open]") || /INPUT|SELECT|TEXTAREA/.test(e.target.tagName)) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); return mode.key?.({ key: "Backspace", preventDefault() {} }) || takeBack(); }
  if (mode.key?.(e)) e.preventDefault();
}
