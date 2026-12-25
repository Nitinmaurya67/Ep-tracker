// Distances on the plan, and its scale: without the right scale every distance is wrong.
import { S, h, api, guard, field, pick, far, phone, word } from "./util.js";
import { P, changed } from "./bench.js";
import { apart, KINDS } from "./cables.js";
import { Ruler } from "./ruler.js";
let ruler, map, line, from;

export function open() { close(); }
export function close() { ruler = map = line = null; }
export function bar() { return [h("span", {}, word("Drag from one gateway to another, or between any two points.")), line && h("button", { onclick: () => { line = null; ruler.clear(); P.show(); } }, "Clear")]; }
export function draw() {
  if (map !== P.map) { map = P.map; ruler = new Ruler(map, { free: true, told: P.tell }); map.el.classList.add("draw"); }
  map.drawAreas(() => "quiet"); map.drawCables(Object.keys(KINDS)); map.drawGear(() => ({ class: "rule" }), !phone.matches); map.drawGateways(() => ({ class: "rule" }), !phone.matches);
  ruler.draw();
}
export function down(e) { ruler.start(e); }
export function move(e, p, held) { if (held) ruler.move(e); }
export function up() { line = ruler.end() && ruler.to ? { px: ruler.metres / map.plan.m_per_px, metres: ruler.metres } : null; P.bar(); P.side(); }
export const cancel = () => { ruler.clear(); };
export function key(e) { if (e.key === "Escape") { line = null; ruler.clear(); P.bar(); P.side(); return true; } }

export function side() {
  const { plan } = P.map, list = S.cfg.gateways.filter(g => g.plan_id === S.plan), wide = m => m.toFixed(1);
  const real = h("input", { type: "number", min: .1, max: 2000, step: "any", value: line ? line.metres.toFixed(2) : "", disabled: !line, required: true });
  const set = guard(async (scale, text, back) => { line = null; ruler.clear(); await api("PUT", `/api/plans/${plan.id}`, { m_per_px: scale }); await changed(text, back); });
  return [h("section", {}, h("h2", {}, "Scale of this plan"),
    h("p", { className: plan.scale_checked ? "" : "warn" }, plan.scale_checked ? `The whole plan is ${wide(plan.w * plan.m_per_px)} m wide and ${wide(plan.h * plan.m_per_px)} m long.`
      : `Not checked yet. We assume the whole plan is ${wide(plan.w * plan.m_per_px)} m wide. If that is wrong, every distance is wrong.`),
    h("ol", { className: "steps" }, h("li", {}, "Measure one long wall with a tape."), h("li", {}, "Drag a line along that wall on the plan."), h("li", {}, "Type its real length.")),
    h("form", { onsubmit: e => { e.preventDefault(); const old = plan.m_per_px, known = !!plan.scale_checked; set(Number(real.value) / line.px, "Scale saved", () => api("PUT", `/api/plans/${plan.id}`, { m_per_px: old, checked: known })); } },
      field("Real length of the line (m)", real), h("button", { className: "main", disabled: !line }, "Save scale"))),
    h("section", {}, h("h2", {}, word("Between gateways")), list.length < 2 ? h("p", { className: "soft" }, word("Place at least two gateways to see their distances.")) : between(list))];
}
// All distances from one gateway, nearest first. A click shows the line on the plan.
function between(list) {
  const { plan } = P.map, one = list.find(g => g.id === from) || list[0];
  const rest = list.filter(g => g !== one).map(g => [g, apart([one.x, one.y], [g.x, g.y], plan)]).sort((a, b) => a[1] - b[1]);
  return [field("From", pick(list.map(g => [g.id, g.name]), one.id, { onchange: e => { from = e.target.value; P.side(); } })),
    h("ul", { className: "plain list" }, rest.map(([g, m]) => h("li", {}, h("button", { onclick: () => { ruler.between(one, g); line = null; P.bar(); } }, h("span", {}, g.name), h("span", { className: "soft" }, far(m)))))),
    h("p", { className: "soft" }, S.me.anchors ? "Straight across the plan, not counting the height." : "Straight across the plan. For good accuracy, gateways hang 8 to 15 m apart, and every room with walls has its own.")];
}
