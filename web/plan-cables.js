// PoE and power cables: drawing them, changing their way, and adding up what has to be bought.
import { S, h, api, guard, field, pick, far, by, phone } from "./util.js";
import { P, changed, idNow, cameBack } from "./bench.js";
import { KINDS, GEAR, device, deviceAt as anyAt, route, long, flow, cableName } from "./cables.js";
import { Layers } from "./layers.js";
import { Pen, Shape } from "./shape.js";
const MOST_POE = 100, PORT_W = 15.4;      // metres and watts: what the PoE standard 802.3af allows. Sources in README.md
const deviceAt = (map, p) => { const o = anyAt(map, p); return o && !(S.me.anchors && o.ref.startsWith("gateway:")) ? o : undefined; };      // anchors run on a battery
const plugged = plan => S.me.anchors ? [] : S.cfg.gateways.filter(g => g.plan_id === plan);
let pen, kind, sel, shape, layers, fresh;

export function open() { close(); layers = new Layers("cables", ["poe", "power", "areas"], () => { stop(); }); }
export function close() { pen = sel = shape = fresh = null; }
const stop = () => { close(); P.show(); };
const refs = c => ({ from_ref: c.from_ref, to_ref: c.to_ref });
const body = c => ({ plan_id: c.plan_id, kind: c.kind, name: c.name, points: c.points, ...refs(c) });
const path = id => `/api/cables/${idNow(`cables:${id}`)}`;
const now = r => r && `${r.split(":")[0]}:${idNow(r)}`;       // a switch that was removed and brought back has a new number
const put = (id, c) => api("PUT", path(id), { ...body(c), from_ref: now(c.from_ref), to_ref: now(c.to_ref) });

export function bar() {
  if (pen) return [h("span", {}, pen.points.length ? "Click every bend. Click the device at the other end to finish." : `Click where the ${KINDS[kind]} starts, or drag from one device to the other.`),
    h("button", { onclick: () => pen.finish(), disabled: !pen.ready }, "End here"), h("button", { onclick: stop }, "Cancel")];
  const start = k => () => { close(); kind = k; pen = new Pen({ cls: k, plug: p => deviceAt(P.map, p), done: add }); P.show(); };
  layers.build();
  return [h("button", { className: "main", onclick: start("poe") }, "Draw PoE cable"), h("button", { onclick: start("power") }, "Draw power cable"), layers.el];
}
export function draw() {
  const { map } = P;
  map.el.classList.toggle("draw", !!pen);
  map.drawAreas(() => layers.on("areas") ? "" : "quiet"); map.names.style.display = layers.on("areas") ? "" : "none";
  map.drawCables(layers.cables(), { onpick: pen ? null : c => choose(c.id), on: sel, fresh });
  fresh = null;
  map.drawGear(() => ({}), !phone.matches); map.drawGateways(() => ({}), !phone.matches);
  map.top.replaceChildren(...(pen || shape)?.art(map) || []);
}
function choose(id) { const c = by(S.cfg.cables, id); if (!c) return; sel = id; layers.show(c.kind); shape = new Shape(route(c), { cls: c.kind }); P.show(); }

// ---------- drawing and dragging ----------
export function down(e, p) {
  if (pen) return pen.down(p), true;
  if (shape?.grab(e, p)) return true;
  if (sel && !e.target.closest("[data-cable]")) stop();
  return false;
}
export function move(e, p, held) {
  const { map } = P;
  if (pen) { pen.move(map, p, held); P.tell(pen.points.length ? `${far(long(pen.hover ? [...pen.points, pen.hover] : pen.points, map.plan))} so far` : ""); }
  else if (held && shape) { shape.drag(map, p, (i, q) => i && i < shape.points.length - 1 ? null : deviceAt(map, q)?.at); P.tell(far(long(shape.points, map.plan))); }
  else return;
  map.top.replaceChildren(...(pen || shape).art(map));
}
export function up(e, p) {
  if (pen) { pen.up(P.map, p); if (pen) { draw(); P.bar(); } return; }
  P.tell("");
  const c = by(S.cfg.cables, sel), n = shape.points.length, ref = i => shape.held === i ? deviceAt(P.map, p)?.ref || null : i ? c.to_ref : c.from_ref;
  if (JSON.stringify(shape.points) === JSON.stringify(route(c))) return;
  const next = { ...c, points: shape.points, from_ref: ref(0), to_ref: ref(n - 1) };
  if (next.from_ref && next.from_ref === next.to_ref) return choose(sel);
  save(c, next, "Cable changed");
}
export function key(e) {
  if (e.key === "Escape" && (pen || sel)) return stop(), true;
  if (pen && e.key === "Enter") return pen.finish(), true;
  if (pen && e.key === "Backspace") return pen.back(), draw(), P.bar(), true;
  if (sel && e.key === "Delete") return remove(by(S.cfg.cables, sel)), true;
}
export function update() {
  const look = JSON.stringify([S.live.gateways.map(g => g.online)]);
  if (look !== update.look && !pen && !shape) { update.look = look; draw(); P.side(); }
}

// ---------- saving ----------
const add = guard(async (points, [a, b]) => {
  const made = { plan_id: S.plan, kind, name: "", points, from_ref: a, to_ref: b };
  pen = null; P.tell("");
  await send([made], `${KINDS[kind]} drawn`);
});
async function send(list, text) {
  const ids = [];
  for (const c of list) ids.push((await api("POST", "/api/cables", c)).id);
  fresh = ids[0];
  await changed(text, async () => { close(); for (const id of ids) await api("DELETE", path(id)); });
}
const save = guard(async (old, next, text) => {
  await put(old.id, next);
  await changed(text, () => { close(); return put(old.id, old); }); choose(old.id);
});
const remove = guard(async c => {
  await api("DELETE", path(c.id)); close();
  await changed("Cable deleted", async () => {
    const { id } = await api("POST", "/api/cables", { ...body(c), from_ref: now(c.from_ref), to_ref: now(c.to_ref) }); cameBack(`cables:${c.id}`, `cables:${id}`);
  });
});

// ---------- side panel ----------
export function side() {
  const c = sel && by(S.cfg.cables, sel);
  return c ? editor(c) : list();
}
function list() {
  const mine = S.cfg.cables.filter(c => c.plan_id === S.plan), { plan } = P.map;
  const group = k => {
    const cables = mine.filter(c => c.kind === k), all = cables.reduce((sum, c) => sum + long(route(c), plan), 0);
    return cables.length > 0 && h("section", {}, h("div", { className: "head" }, h("h2", {}, `${KINDS[k]}s`), h("span", {}, `${cables.length}, ${far(all)} in all`)),
      h("ul", { className: "plain list" }, cables.map(c => { const m = long(route(c), plan), silent = flow(c).state === "off"; return h("li", {}, h("button", { onclick: () => choose(c.id) }, h("span", {}, cableName(c)),
        h("span", { className: silent || k === "poe" && m > MOST_POE ? "bad" : "soft" }, silent ? "Silent, " : "", far(m)))); })));
  };
  const loose = plugged(S.plan).filter(g => !mine.some(c => c.kind === "poe" && [c.from_ref, c.to_ref].includes(`gateway:${g.id}`)));
  const switches = S.cfg.equipment.filter(e => e.plan_id === S.plan && e.kind === "switch");
  const tooLong = mine.filter(c => c.kind === "poe" && long(route(c), plan) > MOST_POE);
  return [!mine.length && h("section", {}, h("h2", {}, "Cables"), h("p", {}, "Draw where the network and power cables run. A PoE cable brings a gateway its data and its power, from a PoE switch."), S.me.anchors && h("p", {}, "Anchors need none: each has its own battery.")),
    group("poe"), group("power"),
    tooLong.length > 0 && h("section", {}, h("p", { className: "bad" }, `Longer than ${MOST_POE} m: ${tooLong.map(cableName).join(", ")}. PoE does not work over that distance. Put a switch in between.`)),
    mine.length > 0 && h("section", {}, h("p", { className: "soft" }, "Lengths are along the plan. When you buy cable, add about 3 m for every end that goes up to a ceiling or down to a socket.",
      !plan.scale_checked && [" The scale of this plan has not been checked yet: ", h("a", { href: "#plan?mode=measure" }, "check it first"), "."])),
    ...switches.map(e => {
      const ports = mine.filter(c => c.kind === "poe" && [c.from_ref, c.to_ref].includes(`equipment:${e.id}`)).length;
      return h("section", {}, h("h2", {}, e.name), h("p", {}, ports ? `Needs ${ports} PoE ${ports === 1 ? "port" : "ports"} and at most ${Math.ceil(ports * PORT_W)} W for all of them (${PORT_W} W is the most the PoE standard 802.3af gives a port).` : "Nothing is plugged in yet."),
        loose.length > 0 && h("button", { onclick: guard(() => connect(e, loose)) }, `Connect ${loose.length === 1 ? loose[0].name : `the other ${loose.length} gateways`}`));
    }),
    loose.length > 0 && !switches.length && h("section", {}, h("p", { className: "soft" }, `No PoE cable drawn to: ${loose.map(g => g.name).join(", ")}. Add a PoE switch under `, h("a", { href: "#plan?mode=gateways" }, "Gateways"), " to connect them all at once."))];
}
// One cable with one bend from the switch to each of these gateways: something to drag into place.
const connect = (e, gateways) => send(gateways.map(g => ({ plan_id: S.plan, kind: "poe", name: "", from_ref: `equipment:${e.id}`, to_ref: `gateway:${g.id}`,
  points: Math.abs(g.x - e.x) < .01 || Math.abs(g.y - e.y) < .01 ? [[e.x, e.y], [g.x, g.y]] : [[e.x, e.y], [e.x, g.y], [g.x, g.y]] })), "Connected. Drag the grey dots to follow the walls.");

function editor(c) {
  const { state } = flow(c), points = route(c), plugs = [["", "Loose end"], ...plugged(c.plan_id).map(g => [`gateway:${g.id}`, g.name]),
    ...S.cfg.equipment.filter(e => e.plan_id === c.plan_id).map(e => [`equipment:${e.id}`, `${e.name}${e.name === GEAR[e.kind] ? "" : ` (${GEAR[e.kind]})`}`])];
  const change = (what, text) => save(c, { ...c, ...what }, text), end = key => pick(plugs, c[key] || "", { onchange: e => change({ [key]: e.target.value || null }, "Cable changed") });
  return h("section", {}, h("h2", {}, cableName(c)),
    h("p", {}, `${KINDS[c.kind]}, ${far(long(points, P.map.plan))}. `, h("span", { className: state === "off" ? "bad" : "soft" }, { on: "Working: the device at its end answers.", off: "Nothing at its end answers. Check the plug, the cable and the switch.", idle: "" }[state])),
    h("p", { className: "soft" }, "Drag a grey dot to add a bend, double-click a bend to remove it. Drag an end onto another device to plug it in there."),
    field("Kind", pick(Object.entries(KINDS), c.kind, { onchange: e => change({ kind: e.target.value }, "Cable changed") })),
    field("From", end("from_ref")), field("To", end("to_ref")),
    field("Name (optional)", h("input", { value: c.name, maxLength: 60, placeholder: cableName({ ...c, name: "" }), onchange: e => change({ name: e.target.value }, "Name saved") })),
    h("div", { className: "row" }, h("button", { onclick: stop }, "Done"),
      points.length > 2 && h("button", { onclick: () => change({ points: square(points) }, "Straightened") }, "Straighten"),
      h("button", { className: "danger", onclick: () => remove(c) }, "Delete cable")));
}
// Pull every bend level with the one before it if it is nearly so (within about 60 cm).
function square(points) {
  const { plan } = P.map, out = points.map(p => [...p]), gap = .6 / plan.m_per_px;
  for (let i = 1; i < out.length - 1; i++) for (const j of [i - 1, i + 1]) [plan.w, plan.h].forEach((size, k) => { if (Math.abs(out[i][k] - out[j][k]) * size < gap) out[i][k] = out[j][k]; });
  return out;
}
