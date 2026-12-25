// Anchors at equal steps on the two long walls of a room: where each one goes, and putting them on the plan.
import { S, h, api, field, pick, form, toast, reload, by } from "./util.js";

export const PATTERNS = [[0, "One wall and the other in turn"], [1, "In pairs, face to face"]];
// The same rule as on_walls() in tracker/anchors.py: [[metres from the left, metres from the top]...]
export function onWalls(n, pairs, width, depth) {
  if (depth > width) return onWalls(n, pairs, depth, width).map(([x, y]) => [y, x]);
  const steps = pairs ? Math.ceil(n / 2) : n, off = Math.min(.05, depth / 20);
  return Array.from({ length: n }, (_, i) => [((pairs ? Math.floor(i / 2) : i) + .5) * width / steps, i % 2 ? depth - off : off]);
}
export const room = (p = by(S.cfg.plans, S.plan)) => ({ width: p.w * p.m_per_px, depth: p.h * p.m_per_px });

// Asks first: whatever hangs there now is moved on the plan. Resolves to true once it is done.
export async function spread({ count = Math.max(4, S.cfg.gateways.filter(g => g.plan_id === S.plan).length), pairs = 0, height = 3 } = {}) {
  const have = S.cfg.gateways.filter(g => g.plan_id === S.plan), taught = S.cfg.spots.some(t => t.plan_id === S.plan);
  const n = h("input", { type: "number", min: 2, max: 40, value: count, required: true }), how = pick(PATTERNS, Number(pairs)), high = h("input", { type: "number", min: .5, max: 10, step: .1, value: height, required: true });
  const ok = await form("Spread the anchors evenly", [
    h("p", {}, "They are placed at equal steps on the two long walls of this plan. The Guide shows the distances for your tape measure."),
    h("div", { className: "two" }, field("How many", n), field("Height above the floor (m)", high)), field("Where", how),
    have.length > 0 && h("p", { className: taught ? "warn" : "soft" }, `The ${have.length} anchors on this plan are moved to their new places.${taught ? " Move them in the lab as well. What was taught about them is no longer used, so teach the areas again." : ""}`)],
    () => api("PUT", `/api/plans/${S.plan}/anchors`, { number_of_anchors: Number(n.value), pairs: how.value === "1", height: Number(high.value) }), "Put them on the plan");
  if (!ok) return false;
  await reload(); toast("Anchors placed");
  return true;
}
