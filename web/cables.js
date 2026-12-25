// Cables: where they run, how long they are, and whether something is flowing through them.
import { S } from "./util.js";
export const KINDS = { poe: "PoE cable", power: "Power cable" };
export const GEAR = { gateway: "LoRaWAN gateway", switch: "PoE switch", power: "Power point", pc: "Tracker PC" };
// What can be put on a plan: the lab has its one gateway among these, the resort has gateways of its own kind on the walls.
export const gearKinds = () => Object.entries(GEAR).filter(([k]) => k !== "gateway" || S.me.anchors);

// "gateway:ab12" or "equipment:3" -> what it stands for
export function device(ref) {
  const [kind, id] = (ref || ":").split(":");
  return (kind === "gateway" ? S.cfg.gateways : kind === "equipment" ? S.cfg.equipment : []).find(x => String(x.id) === id);
}
// The gateway or other device under a point of the plan, within `reach` screen pixels.
export function deviceAt(map, p, reach = 20) {
  const [x, y] = map.xy(p), named = (kind, list) => list.map(d => ({ ref: `${kind}:${d.id}`, d, at: [d.x, d.y] }));
  return [...named("gateway", S.cfg.gateways), ...named("equipment", S.cfg.equipment)].filter(o => o.d.plan_id === map.plan.id)
    .map(o => { const [a, b] = map.xy(o.at); return { ...o, off: Math.hypot(a - x, b - y) }; })
    .filter(o => o.off < reach * map.px).sort((a, b) => a.off - b.off)[0];
}
// The corners of a cable. An end that is plugged in follows its device.
export function route(c) {
  const p = c.points.map(q => [...q]), a = device(c.from_ref), b = device(c.to_ref);
  if (a) p[0] = [a.x, a.y];
  if (b) p[p.length - 1] = [b.x, b.y];
  return p;
}
export const apart = ([a, b], [x, y], plan) => Math.hypot((a - x) * plan.w, (b - y) * plan.h) * plan.m_per_px;
export const long = (points, plan) => points.slice(1).reduce((sum, p, i) => sum + apart(points[i], p, plan), 0);

const isOn = g => S.live?.gateways.find(x => x.id === g.id)?.online;
const gatewayState = g => !S.live || !g.mac ? "idle" : isOn(g) ? "on" : "off";
const hubState = () => !S.live?.hub?.last ? "idle" : S.live.hub.online ? "on" : "off";
export function gearState(e) {          // told by the gateways behind it: nothing else reports to us
  if (e.kind === "gateway") return hubState();
  const seen = new Set(), look = ref => {
    if (seen.has(ref)) return [];
    seen.add(ref);
    return S.cfg.cables.filter(c => c.from_ref === ref || c.to_ref === ref).flatMap(c => {
      const other = c.from_ref === ref ? c.to_ref : c.from_ref;
      return !other ? [] : other.startsWith("gateway:") ? [gatewayState(device(other))] : device(other)?.kind === "gateway" ? [hubState()] : look(other);
    });
  };
  const all = look(`equipment:${e.id}`);
  return all.includes("on") ? "on" : all.includes("off") ? "off" : "idle";
}
const rank = ref => { const d = device(ref); return !d ? 0 : ref.startsWith("gateway:") ? -1 : { power: 3, switch: 2, pc: -1, gateway: -1 }[d.kind]; };
// { state: "on" while the device at its far end works, "off" if that is silent, "idle" if we cannot know; back: drawn from the far end }
export function flow(c) {
  const back = rank(c.to_ref) > rank(c.from_ref), far = back ? c.from_ref : c.to_ref, d = device(far);
  return { state: !d || !device(back ? c.to_ref : c.from_ref) ? "idle" : far.startsWith("gateway:") ? gatewayState(d) : gearState(d), back };
}
export const cableName = c => {
  const [a, b] = flow(c).back ? [c.to_ref, c.from_ref] : [c.from_ref, c.to_ref];
  return c.name || `${device(a)?.name || "Loose end"} to ${device(b)?.name || "loose end"}`;
};
