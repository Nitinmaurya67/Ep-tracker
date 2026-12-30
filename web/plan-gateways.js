// Gateways, and the switch, power points and PC they are plugged into: where they hang, and what that means for accuracy.
import { S, h, s, api, guard, field, pick, form, confirmBox, dialog, mac, far, word, stamp } from "./util.js";
import { P, changed, outlook, bar as gauge, idNow, cameBack } from "./bench.js";
import { GEAR, KINDS, gearKinds, apart, device } from "./cables.js";
import { spread } from "./spread.js";
import { inside } from "./map.js";
let placing, sel, held;           // sel: "gateway:ab12" or "equipment:3"

export function open(q = {}) { close(); if (q.gateway && device(`gateway:${q.gateway}`)) { sel = `gateway:${q.gateway}`; S.plan = device(sel).plan_id; } }
export function close() { placing = sel = held = null; }
const here = list => list.filter(d => d.plan_id === S.plan);
const isGateway = ref => ref.startsWith("gateway:");
const path = ref => isGateway(ref) ? `/api/gateways/${idNow(ref)}` : `/api/equipment/${idNow(ref)}`;

export function bar() {
  if (placing) return [h("span", {}, `Click the place of the ${placing === "gateway" ? word("gateway") : GEAR[placing]} on the plan.`), h("button", { onclick: () => { placing = null; P.show(); } }, "Cancel")];
  const place = kind => { placing = kind; sel = null; P.show(); };
  const kinds = gearKinds().filter(([k]) => k !== "gateway" || !S.cfg.equipment.some(e => e.kind === k));       // one gateway is enough
  return [h("button", { className: "main", onclick: () => place("gateway") }, word("Add gateway")),
    S.me.anchors && h("button", { onclick: guard(async () => { if (await spread()) { sel = null; await changed(); } }) }, "Spread evenly"),
    ...kinds.map(([k, t]) => h("button", { onclick: () => place(k) }, `Add ${t.replace(/^(Power|Tracker)/, w => w.toLowerCase())}`))];
}
export function draw() {
  const { map } = P, on = ref => sel === ref ? "move on" : "move";
  map.el.classList.toggle("draw", !!placing);
  map.drawAreas(() => "quiet"); map.drawCables(Object.keys(KINDS));
  map.drawGear(e => ({ class: on(`equipment:${e.id}`) }), true); map.drawGateways(g => ({ class: on(`gateway:${g.id}`) }), true);
  rings();
}
// Around the chosen gateway: circles at 5 and 10 metres, and how far its nearest neighbours are.
function rings() {
  const { map } = P, d = sel && isGateway(sel) && device(sel), px = map.px;
  map.reach.replaceChildren(); map.ruler.replaceChildren();
  if (!d) return;
  const [x, y] = map.xy([d.x, d.y]);
  for (const m of [5, 10]) map.reach.append(s("circle", { cx: x, cy: y, r: m / map.plan.m_per_px, class: "reach" }), s("text", { x, y: y - m / map.plan.m_per_px - 4 * px, class: "sign", "text-anchor": "middle", "font-size": 12 * px, "stroke-width": 3 * px }, `${m} m`));
  for (const [g, m] of neighbours(d).slice(0, 2)) {
    const [u, v] = map.xy([g.x, g.y]);
    map.reach.append(s("line", { x1: x, y1: y, x2: u, y2: v, class: "reach" }), s("text", { x: (x + u) / 2, y: (y + v) / 2 + 4 * px, class: "sign", "text-anchor": "middle", "font-size": 13 * px, "stroke-width": 3 * px }, far(m)));
  }
}
const neighbours = d => here(S.cfg.gateways).filter(g => g.id !== d.id).map(g => [g, apart([g.x, g.y], [d.x, d.y], P.map.plan)]).sort((a, b) => a[1] - b[1]);

// ---------- placing and moving ----------
export function down(e) {
  if (placing) return true;
  const gw = e.target.closest("[data-gw]")?.dataset.gw, gear = e.target.closest("[data-gear]")?.dataset.gear;
  held = gw ? `gateway:${gw}` : gear ? `equipment:${gear}` : null;
  if (!held) { if (sel) { sel = null; P.show(); } return false; }
  const d = device(held); held = { ref: held, d, x: d.x, y: d.y };
}
export function move(e, p, drag) {
  if (!drag || !held) return;
  sel = held.ref; [held.d.x, held.d.y] = p; draw();
}
export function cancel() { if (held) Object.assign(held.d, { x: held.x, y: held.y }); held = null; }
export function up(e, p, moved) {
  if (placing) return add(placing, p);
  if (!held) return;
  const { ref, d, x, y } = held; held = null; sel = ref;
  if (moved) save(ref, { ...d }, { ...d, x, y }, `${d.name} moved`); else P.show();
}
export function key(e) {
  if (e.key !== "Escape" || !placing && !sel) return;
  placing = sel = null; P.show(); return true;
}
const add = guard(async (kind, [x, y]) => {
  const gateway = kind === "gateway", names = [...S.cfg.gateways, ...S.cfg.equipment].map(d => d.name), base = gateway ? word("Gateway") : GEAR[kind];
  let name = base, n = gateway ? S.cfg.gateways.length + 1 : 2;
  if (gateway) name = `${base} ${n}`;
  while (names.includes(name)) name = `${base} ${++n}`;
  const body = { plan_id: S.plan, name, x, y, ...gateway ? { height: S.me.anchors ? 3 : 2.8 } : { kind } }, { id } = await api("POST", gateway ? "/api/gateways" : "/api/equipment", body);
  placing = null; sel = `${gateway ? "gateway" : "equipment"}:${id}`;
  await changed(`${name} added`, () => { const ref = `${gateway ? "gateway" : "equipment"}:${id}`; if (sel === ref) sel = null; return api("DELETE", path(ref)); });
});
const taughtWith = id => S.cfg.spots.some(t => t.plan_id === S.plan && !t.missing.includes(id));
const save = guard(async (ref, now, old, text) => {
  let corrected = false;
  if (isGateway(ref) && taughtWith(now.id) && ["x", "y", "height"].some(k => now[k] !== old[k])) {
    corrected = await dialog(close => [h("h2", {}, `Does ${now.name} really hang somewhere else now?`),
      h("p", {}, "The taught spots know this gateway in its old place. If it has really moved, they have to be taught again."),
      h("div", { className: "row end" }, h("button", { onclick: () => close() }, "Cancel"), h("button", { onclick: () => close("no") }, "No, only the plan was wrong"), h("button", { className: "main", onclick: () => close("yes") }, "Yes, it was moved"))]);
    if (!corrected) return changed();
    corrected = corrected === "no";
  }
  await api("PUT", path(ref), { ...now, corrected });
  const undo = () => api("PUT", path(ref), { ...old, corrected: true });
  await changed(text, isGateway(ref) && taughtWith(now.id) && !corrected ? null : undo);
});

// ---------- side panel ----------
export const state = g => {
  const x = S.live?.gateways.find(y => y.id === g.id);
  return !g.mac ? "Planned, no address yet" : x?.online ? S.me.anchors ? "Working" : "Online" : !S.me.anchors ? "Offline" : x?.last ? "Not heard" : "Not heard yet";
};
const wrong = t => ["Offline", "Not heard"].includes(t);
export function side() {
  const d = sel && device(sel);
  if (d) return isGateway(sel) ? gateway(d) : other(d);
  const list = here(S.cfg.gateways), gear = here(S.cfg.equipment), advice = checks(), fresh = S.live?.new_gateways || [];
  const row = (ref, x, text) => h("li", {}, h("button", { onclick: () => { sel = ref; P.show(); } }, h("span", {}, x.name), h("span", { className: wrong(text) ? "bad" : "soft" }, text)));
  return [fresh.length > 0 && h("section", {}, h("h2", {}, word("New gateway heard")), h("p", {}, S.me.anchors ? `Badges hear ${fresh.map(mac).join(", ")}, not on a plan yet. Choose the planned anchor that hangs there and pick its address.`
      : `${fresh.map(mac).join(", ")} ${fresh.length > 1 ? "send" : "sends"} data but ${fresh.length > 1 ? "are" : "is"} not on a plan. Add a gateway, or choose a planned one, and pick this address.`)),
    h("section", {}, h("h2", {}, word("Gateways")), list.length ? h("ul", { className: "plain list" }, list.map(g => row(`gateway:${g.id}`, g, state(g)))) : h("p", {}, word("Add the first gateway. You can plan places now and enter the addresses when the gateways arrive."))),
    gear.length > 0 && h("section", {}, h("h2", {}, "Network and power"), h("ul", { className: "plain list" }, gear.map(e => row(`equipment:${e.id}`, e, e.kind === "gateway" ? hubText() : e.name === GEAR[e.kind] ? "" : GEAR[e.kind])))),
    h("section", {}, h("h2", {}, "What this layout can do"), outlook(), h("p", { className: "soft" }, "A forecast from the plan and the taught spots, not a measurement. " + word("Move or add a gateway to see what changes."))),
    advice.length > 0 && h("section", {}, h("h2", {}, "Worth checking"), h("ul", { className: "steps" }, advice.map(t => h("li", {}, t))))];
}
const hubText = () => { const { hub } = S.live || {}; return !hub?.last ? "Nothing received yet" : hub.online ? "Working" : "Not heard"; };
// Rules of thumb from the makers of such systems; the sources are in README.md.
function checks() {
  const list = here(S.cfg.gateways), out = [], { w, h: high } = P.map.plan, { anchors } = S.me;
  if (list.length < (anchors ? 4 : 3)) out.push(anchors ? `Place at least 4 anchors, so that a badge always hears several. This plan has ${list.length}.` : `Place at least 3 gateways, better 4 or more. This plan has ${list.length}.`);
  if (anchors && !S.cfg.equipment.some(e => e.kind === "gateway")) out.push("The LoRaWAN gateway is not on a plan yet. Add it to see on the Live page whether it works.");
  const empty = P.map.zones().filter(z => !z.open && !z.private && !list.some(g => inside(g.x * w, g.y * high, z.points.map(([a, b]) => [a * w, b * high]))));
  if (empty.length) out.push(word(`No gateway inside: ${empty.map(z => z.name).join(", ")}. An area with walls is recognised best by a gateway of its own.`));
  for (const g of list) {
    const [near] = neighbours(g);
    if (near && near[1] < 1 && near[0].id > g.id) out.push(`${g.name} and ${near[0].name} are less than 1 m apart. ${anchors ? "A badge hears both alike" : "They hear the same"}, so one of them helps little.`);
    if (near && !anchors && near[1] > 15) out.push(`${g.name} is ${far(near[1])} from its nearest neighbour. 8 to 15 m apart is usual, less in small rooms.`);
    if (g.height < 2.3 || g.height > 4.5) out.push(`${g.name} hangs at ${far(g.height)}. ${anchors ? "About 3 m works best: above people's heads, and still close." : "Between 2.5 and 3.5 m works best."}`);
  }
  return out;
}
const place = d => {              // two fields for the position in metres
  const { w, h: high, m_per_px } = P.map.plan, input = (v, size) => h("input", { type: "number", min: 0, max: (size * m_per_px).toFixed(2), step: .01, value: (v * size * m_per_px).toFixed(2), required: true });
  const x = input(d.x, w), y = input(d.y, high), read = (el, v, size) => Math.abs(Number(el.value) - v * size * m_per_px) < .006 ? v : Number(el.value) / size / m_per_px;
  return { fields: h("div", { className: "two" }, field("From the left (m)", x), field("From the top (m)", y)), get at() { return { x: read(x, d.x, w), y: read(y, d.y, high) }; } };
};
const shut = () => { sel = null; P.show(); };
const ends = remove => h("div", { className: "row" }, h("button", { className: "main" }, "Save"), h("button", { type: "button", onclick: shut }, "Close"), h("button", { type: "button", className: "danger", onclick: guard(remove) }, "Remove"));

function gateway(g) {
  const name = h("input", { value: g.name, maxLength: 60, required: true }), address = h("input", { value: mac(g.mac) || "", placeholder: "A1:B2:C3:D4:E5:F6" });
  const height = h("input", { type: "number", min: .2, max: 20, step: .1, value: g.height, required: true }), pos = place(g), fresh = S.live?.new_gateways || [];
  return [h("form", { onsubmit: e => { e.preventDefault(); save(sel, { ...g, name: name.value, mac: address.value, height: Number(height.value), ...pos.at }, g, word("Gateway saved")); } },
    h("h2", {}, g.name), h("p", { id: "gwstate" }, stateText(g)),
    field("Name", name), S.me.anchors ? field("Address (MAC), or major and minor number", address, g.mac ? "" : "MOKO's badges name an anchor by its address, like C4:9A:01:22:3B:4F. You see it in the app BeaconX Pro when you connect: the Guide shows how. Only if your badges name numbers, type 1-5 for major 1, minor 5. Leave empty while you are still planning.")
      : field("Address (MAC)", address, g.mac ? "" : "Printed on the back of the gateway. Leave empty while you are still planning."),
    fresh.length > 0 && h("div", { className: "names" }, fresh.map(m => h("button", { type: "button", onclick: () => address.value = mac(m) }, `Use ${mac(m)}`))),
    field("Height above the floor (m)", height), pos.fields,
    ends(async () => {
      if (!await confirmBox(`Remove ${g.name}?`, [!S.me.anchors && "Its cables stay on the plan with a loose end.", taughtWith(g.id) && "What the taught spots know about it is lost."].filter(Boolean).join(" ") || "It has not been taught yet, so nothing else is lost.", word("Remove gateway"))) return;
      await api("DELETE", path(sel)); sel = null; await changed(word("Gateway removed"));
    })),
    h("section", {}, h("h3", {}, "Distances"), h("ul", { className: "plain people" }, neighbours(g).map(([o, m]) => h("li", {}, h("span", {}, o.name), far(m)))),
      g.mac && h("p", { className: "gap" }, h("a", { href: `#distance?gateway=${g.id}` }, "Check its signal with a tape measure")))];
}
function stateText(g) {
  const x = S.live?.gateways.find(y => y.id === g.id), t = state(g);
  return h("span", { className: wrong(t) ? "bad" : "soft" }, t === "Online" ? `Online, ${x.rate} signals a second` : t === "Working" ? `Working, last heard ${stamp(x.last)}` : t);
}
export function update() {
  const el = document.getElementById("gwstate"), g = sel && isGateway(sel) && device(sel);
  if (el && g) el.replaceChildren(stateText(g));
  const look = JSON.stringify([S.live.gateways.map(x => x.online), S.live.new_gateways, S.live.hub?.online]);
  if (look !== update.look) { const first = !update.look; update.look = look; if (!held) { draw(); if (!sel && !first) P.side(); } }
}
function other(e) {
  const name = h("input", { value: e.name, maxLength: 60, required: true }), kind = pick(gearKinds(), e.kind), pos = place(e), ref = sel;
  const cables = S.cfg.cables.filter(c => c.from_ref === ref || c.to_ref === ref);
  return h("form", { onsubmit: ev => { ev.preventDefault(); save(ref, { ...e, name: name.value, kind: kind.value, ...pos.at }, e, "Saved"); } },
    h("h2", {}, e.name), h("p", { className: "soft" }, `${cables.length} ${cables.length === 1 ? "cable" : "cables"} plugged in.`), field("Name", name), field("What it is", kind), pos.fields,
    ends(async () => {
      await api("DELETE", path(ref)); sel = null;
      await changed(`${e.name} removed`, async () => {
        const { id } = await api("POST", "/api/equipment", e); cameBack(ref, `equipment:${id}`);
        const now = r => r && `${r.split(":")[0]}:${idNow(r)}`;
        for (const c of cables) await api("PUT", `/api/cables/${idNow(`cables:${c.id}`)}`, { ...c, from_ref: now(c.from_ref), to_ref: now(c.to_ref) });
      });
    }));
}
