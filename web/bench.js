// What the ways of working on a floor plan share: the map, the panel beside it, and taking changes back.
import { S, h, api, reload, guard, toast, table, zone, word } from "./util.js";

// map: the PlanMap; tell(text): the line under it; show(): draw everything again; side(), draw(), bar(): only that part.
export const P = { map: null };
let steps = [];
const renamed = new Map();
// Something deleted and brought back has a new number. Older steps still know it by the old one.
export const idNow = key => { while (renamed.has(key)) key = renamed.get(key); return key.split(":")[1]; };
export const cameBack = (old, now) => renamed.set(old, now);

// After a change: fetch the new state, draw it, say so, and offer to take it back.
export async function changed(text, undo) {
  if (undo) steps.push(undo);
  await reload(); P.show();
  if (text) toast(text, false, ...undo ? [["Undo", takeBack]] : []);
}
export const canUndo = () => steps.length > 0;
export const forgetSteps = () => { steps = []; };
export const takeBack = guard(async () => {
  const undo = steps.pop();
  if (!undo) return;
  await undo(); await reload(); P.show(); toast("Taken back");
});

// ---------- how well every area should be recognised ----------
let known = {}, asked;
export function forecast() {          // {area id: {right, mixed, mixed_share}} or null while it is being worked out
  const key = JSON.stringify([S.plan, S.cfg.plans, S.cfg.zones.map(z => [z.id, z.points]), S.cfg.gateways.map(g => [g.id, g.x, g.y, g.height, g.at_1m, g.loss, g.moved]), S.cfg.spots.length, S.live?.training?.[S.plan]?.rounds.filter(r => r[2]).at(-1)]);
  if (known.key === key) return known.areas;
  if (asked !== key) {
    asked = key;
    api("POST", "/api/forecast", { plan_id: S.plan }).then(areas => { if (asked === key) { known = { key, areas }; asked = null; P.side?.(); } }, () => { asked = null; });
  }
  return null;
}
export function outlook(extra) {       // the table. extra(area): one more cell, for example how much has been taught
  const areas = forecast(), zones = P.map.zones();
  if (!zones.length || !S.cfg.gateways.some(g => g.plan_id === S.plan)) return h("p", { className: "soft" }, word("Draw areas and place gateways first. Then this shows how well each area should be recognised."));
  return table(["Area", "Recognised", ...extra ? ["#Taught"] : []], zones.map(z => {
    const f = areas?.[z.id], share = f && Math.round(100 * f.right);
    return [z.name, !f ? h("span", { className: "soft" }, areas ? "Too small" : "Working it out…") : [h("span", { className: share < 80 ? "warn" : "" }, `${share}%`), bar(f.right),
      f.mixed && f.mixed_share >= .05 && h("small", { className: "note" }, `Sometimes shown as ${zone(f.mixed)?.name}`)].filter(Boolean), ...extra ? [extra(z)] : []];
  }));
}
export const bar = share => h("span", { className: "gauge" }, h("i", { style: { width: `${Math.round(100 * share)}%` } }));
export const size = z => {              // of the box around an area, in metres
  const p = S.cfg.plans.find(q => q.id === z.plan_id), side = (i, px) => (Math.max(...z.points.map(q => q[i])) - Math.min(...z.points.map(q => q[i]))) * px * p.m_per_px;
  return [side(0, p.w), side(1, p.h)];
};
export const sizeText = z => size(z).map(m => m.toFixed(1)).join(" × ") + " m";
