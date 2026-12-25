// The live page: the plan with everybody on it, what needs a look, and who is on duty.
import { S, phone, put, fresh, h, api, guard, role, zone, dot, clock, when, span, far, by, dialog, planPicker, toast, store, table } from "./util.js";
import { PlanMap } from "./map.js";
import { Layers } from "./layers.js";
import { Ruler } from "./ruler.js";
import { Radio, hearing } from "./radio.js";
import { flow, gearState } from "./cables.js";
import { ANSWERS, answer } from "./answer.js";
const hint = () => S.cfg.gateways.length < 2 ? "" : S.me.anchors ? "Drag from one anchor to another to see the distance. Click a person to follow only their badge."
  : "Drag from one gateway to another to see the distance. Click a person to see what the gateways hear.";
let map, layers, ruler, radio, heard, told, off, card, side, passes, rest, look, all, chosen = null, signals = [], asking, search = "";

export function render(main) {
  leave();
  map = new PlanMap({ crop: true, onresize: () => { look = null; update(); ruler.draw(); } });
  layers = new Layers("live", ["people", "items", "names", "areas", "gateways", "signals", "poe", "power"], () => { look = null; ruler.clear(); update(); }, phone.matches ? ["names"] : []);
  told = h("p", { className: "told soft", role: "status" }, hint());
  ruler = new Ruler(map, { told: text => { told.textContent = text || hint(); told.classList.toggle("soft", !text); } });
  radio = S.me.anchors && new Radio(map); heard = S.me.anchors && h("section", { className: "heard" });
  map.svg.addEventListener("pointerdown", e => {
    if (!e.target.closest("[data-gw],[data-gear]") || !ruler.start(e)) return e.target.closest(".who") || ruler.clear();
    map.svg.setPointerCapture(e.pointerId); e.preventDefault();
  });
  map.svg.addEventListener("pointermove", e => ruler.move(e));
  map.svg.addEventListener("pointerup", () => { if (ruler.from) ruler.end(); });
  look = null; all = false;
  [off, card, side, passes, rest] = Array.from({ length: 5 }, () => h("section"));
  const canAsk = "Notification" in window && isSecureContext && Notification.permission === "default";
  main.append(h("div", { className: "board" }, h("div", { className: "panel" }, off, card, side, passes),
    h("div", { className: "sheet" }, h("div", { className: "bar" }, planPicker(() => { put(main); render(main); update(); }), layers.el,
      canAsk && h("button", { className: "last", onclick: async e => { await Notification.requestPermission(); e.target.remove(); } }, "Show alerts on this computer")), map.el, told, heard),
    h("div", { className: "panel" }, rest)));
}
export function leave() { map?.watch.disconnect(); map = null; }

export function update() {
  if (!map?.el.isConnected || !S.live) return;
  const L = S.live, alarm = new Set(L.people.filter(p => p.violation).map(p => p.zone_id));
  const now = JSON.stringify([[...alarm], L.gateways.map(g => [g.online, !!g.last]), S.cfg.cables.map(c => flow(c).state), S.cfg.equipment.map(gearState), map.px, layers.off]);
  if (now !== look) {
    look = now;
    map.drawAreas(z => alarm.has(z.id) ? "alarm" : layers.on("areas") ? "" : "quiet");
    map.names.style.display = layers.on("areas") ? "" : "none";
    map.drawCables(layers.cables());
    layers.on("gateways") ? map.drawGateways(() => ({ class: "rule" })) : map.gateways.replaceChildren();
    layers.cables().length || layers.on("gateways") ? map.drawGear(() => ({ class: "rule" })) : map.gear.replaceChildren();
  }
  map.drawDots(L.people.filter(p => layers.on(p.kind === "item" ? "items" : "people")), { onpick: choose, names: layers.on("names"), chosen });
  if (radio) radio.update(layers.on("signals") ? L.people.filter(p => layers.on(p.kind === "item" ? "items" : "people")) : [], chosen);
  if (heard) hearing(heard, L, id => { if (id !== chosen) select(id); });
  wasOff(L); person(); alerts(L); allowed(L); roll(L);
}

// ---------- what needs a look ----------
function wasOff(L) {
  const o = L.was_off, show = o && Number(o.people) && L.now - o.ended < 86400 && store.get("offSeen") !== o.ended;
  const quiet = L.quiet_switches.map(id => by(S.cfg.equipment, id)).filter(Boolean);
  fresh(off, [show && o.id, L.quiet_switches], () => [quiet.map(e => h("article", { className: "alert" }, h("strong", {}, `${e.name}: every gateway on it is silent`),
      h("p", {}, "Most likely the switch has no power or its network cable is out. Nobody near these gateways is tracked until it is back."))),
    show && h("article", { className: "alert over" }, h("strong", {}, `Tracking was off for ${span(o.ended - o.started)}`),
      h("p", {}, `From ${when(o.started)} to ${when(o.ended)}. Nothing was recorded in that time. Staff on duty then: ${o.people}.`),
      h("button", { onclick: () => { store.set("offSeen", o.ended); wasOff(S.live); } }, "OK"))]);
}

function begin() {              // a new system: what to do first
  const step = (done, href, text, why) => h("li", { className: done ? "soft" : "" }, done ? `${text}: done` : [h("a", { href }, text), h("small", { className: "note" }, why)]);
  if (S.me.anchors) return [h("p", {}, "To start tracking:"), h("ol", { className: "steps" },
    step(S.cfg.gateways.some(g => g.mac) && S.cfg.gateways.every(g => g.mac), "#guide", "Stick the anchors on the walls", "The Guide shows where, with a tape measure list."),
    step(S.live.hub.last, "#devices", "Connect the gateway", "Its network server has to send the reports here."),
    step(S.cfg.staff.length, "#staff", "Add people and their badges", "With the date of the written notice."),
    step(S.cfg.tests.length, "#plan?mode=accuracy", "Do the walk test", "It shows how good the lab is, and which areas to teach."))];
  return [h("p", {}, "To start tracking:"), h("ol", { className: "steps" },
    step(S.cfg.plans.every(p => p.scale_checked), "#plan?mode=measure", "Set the scale of the plan", "One wall, measured with a tape."),
    step(S.cfg.gateways.length, "#plan?mode=gateways", "Place the gateways", "You can plan before they arrive."),
    step(S.cfg.staff.length, "#staff", "Add staff and their badges", "With the date of the written notice."),
    step(S.cfg.spots.length, "#plan?mode=accuracy", "Teach the areas and test them", "About 10 minutes with one badge."))];
}
function story(a, now) {
  const again = a.ids.length > 1;
  return `${a.role_name}. ${a.reason}. ${a.ended ? `${again ? "Last time left" : "Left"} after ${span(a.ended - a.started)}, at ${when(a.ended)}.`
    : `Still there, ${span(now - a.started)}.`}${again ? ` First time at ${when(a.first)}.` : ""}`;
}
function alerts(L) {
  const most = all ? 500 : phone.matches ? 2 : 8, recent = a => !a.ended || L.now - a.ended < 1800;
  const say = (a, outcome, minutes) => guard(async () => {
    await answer(a, a.ids, outcome, minutes);
    S.live.alerts = S.live.alerts.filter(x => x.id !== a.id); update();
  });
  fresh(side, [L.alerts.map(a => [a.ids, !!a.ended, recent(a)]), most, S.cfg.staff.length], () => [
    h("h2", {}, L.alerts.length ? `${L.alerts.length} to check` : "Nothing to check"),
    !L.alerts.length && (S.cfg.staff.length && S.cfg.gateways.length ? h("p", { className: "soft" }, "Everyone on duty is where they are allowed to be.") : begin()),
    L.alerts.slice(0, most).map(a => h("article", { className: a.ended ? "alert over" : "alert" },
      h("strong", {}, `${a.staff_name} in ${a.zone_name}`, a.ids.length > 1 && `, ${a.ids.length} times`),
      h("p", { "data-story": a.id }),
      h("div", { className: "row" }, Object.entries(ANSWERS).map(([k, t]) => h("button", { onclick: say(a, k) }, t)),
        recent(a) && h("button", { onclick: say(a, "permitted", 30) }, "Allow for 30 minutes")))),
    L.alerts.length > most && h("button", { onclick: () => { all = true; alerts(S.live); } }, `Show ${L.alerts.length - most} more`)]);
  for (const a of L.alerts) { const p = side.querySelector(`[data-story="${a.id}"]`); if (p) p.textContent = story(a, L.now); }
}
function allowed(L) {
  fresh(passes, L.passes, () => L.passes.length > 0 && [h("h2", {}, "Allowed for now"), h("ul", { className: "plain people" }, L.passes.map(p =>
    h("li", {}, h("span", {}, `${p.name} in ${p.zone_name}`), h("span", {}, `until ${clock(p.until)} `, h("button", { className: "link", ariaLabel: `End now: ${p.name} in ${p.zone_name}`,
      onclick: guard(async () => { await api("DELETE", `/api/passes/${p.id}`); toast("Permission ended"); }) }, "End now")))))]);
}

// ---------- the person or item that was clicked ----------
function choose(ids, id) {
  if (ids.length > 1 && !ids.includes(chosen)) return dialog(close => [h("h2", {}, `${ids.length} at this spot`),
    names(ids.map(i => by(S.live.people, i)), i => { close(); select(i); }), h("div", { className: "row end" }, h("button", { onclick: () => close() }, "Close"))]);
  select(ids.length > 1 ? ids[(ids.indexOf(chosen) + 1) % ids.length] : id);
}
function select(id) { chosen = id === chosen ? null : id; signals = []; person(); update(); if (chosen && phone.matches) card.scrollIntoView({ block: "nearest" }); }

function person() {
  const p = chosen && by(S.live.people, chosen);
  if (!p) { chosen = null; map.drawLinks(null); return fresh(card, 0, () => null); }
  if (!asking) {
    const id = chosen; asking = true;
    api("GET", `/api/signals/${id}`).then(r => { if (id === chosen) signals = r; }, () => signals = []).finally(() => asking = false);
  }
  map.drawLinks(p, layers.on("gateways") ? signals : []);
  fresh(card, [p.id, p.status, p.zone_id, !!p.violation], () => h("div", { className: "card" },
    h("h2", {}, p.name, h("button", { className: "link", onclick: () => select(chosen) }, "Close")),
    h("p", {}, `${role(p.role_id).name}. `, h("span", { className: p.violation ? "bad" : "" }, where(p)), ".", h("span", { "data-for": "time" })),
    h("p", { "data-for": "spot", className: "soft" }), h("div", { "data-for": "report" }), h("div", { "data-for": "heard" }),
    h("a", { className: "button", href: `#history?who=${p.id}` }, "Movements today")));
  const fill = (name, ...what) => put(card.querySelector(`[data-for=${name}]`), ...what);
  fill("time", p.since ? ` There for ${span(S.live.now - p.since)}.` : p.status === "not seen" && p.last_heard ? ` Last heard at ${when(p.last_heard)}.` : "");
  fill("spot", p.radius ? `The spot on the plan is an estimate. Two times out of three it is within ${far(p.radius)}, the circle around it.`
    : p.status === "private" ? "No position is shown or recorded in a private area." : "");
  if (S.me.anchors) fill("report", p.at ? reported(p) : "");
  fill("heard", signals.length ? table([S.me.anchors ? "What the badge hears" : "What the gateways hear", "#Signal", "#About"], signals.map(r => [by(S.cfg.gateways, r.id)?.name, `${r.rssi} dBm`, far(r.metres)])) : "");
}

// In the lab a badge reports now and then: how old is what we see, and when does the next report come?
function reported(p) {
  const every = p.gap || S.live.every, age = Math.max(0, S.live.now - p.at);
  return [h("p", { className: "soft" }, `Last report ${span(age)} ago. ${p.gap ? `One comes about every ${span(p.gap)}.` : ""}`,
    h("span", { className: "gauge" }, h("i", { style: { width: `${Math.min(100, 100 * age / every)}%` } })))];
}

// ---------- who is on duty ----------
const ON = ["here", "private", "not seen"];
const where = p => p.status === "here" ? zone(p.zone_id)?.name : { private: "Private area", "not seen": "Not heard" }[p.status] || "Off duty";

function roll(L) {
  const on = L.people.filter(p => ON.includes(p.status)), people = on.filter(p => p.kind !== "item"), items = on.filter(p => p.kind === "item");
  const heard = list => list.filter(p => p.status !== "not seen").length;
  fresh(rest, [on.length > 8, items.length > 0], () => [h("h2"), on.length > 8 && h("label", {}, h("input", { type: "search", placeholder: "Find a name or an area", ariaLabel: "Find a name or an area", value: search,
    oninput: e => { search = e.target.value; roll(S.live); } })), h("ul", { className: "plain people" }), items.length > 0 && [h("h2", { className: "items" }, "Items"), h("ul", { className: "plain people" })]]);
  rest.querySelector("h2").textContent = `${people.length} on duty${heard(people) < people.length ? `, ${heard(people)} heard` : ""}`;
  const fits = p => !search || `${p.name} ${where(p)} ${role(p.role_id).name}`.toLowerCase().includes(search.toLowerCase());
  [people, items].forEach((list, i) => {
    const ul = rest.querySelectorAll("ul")[i]; if (!ul) return;
    list = list.filter(fits).sort((a, b) => !!b.violation - !!a.violation || a.name.localeCompare(b.name));
    fresh(ul, [list.map(p => [p.id, p.name, p.role_id, !!p.violation]), chosen], () => list.length ? list.map(p => h("li", { className: p.id === chosen ? "on" : "" },
      h("button", { className: "link", "aria-pressed": String(p.id === chosen), onclick: () => select(p.id) }, dot(p.role_id, p.kind), p.name), h("span", { className: p.violation ? "bad" : "soft" })))
      : h("li", { className: "soft" }, search ? "Nobody found." : "Nobody is on duty."));
    list.forEach((p, k) => ul.children[k].lastChild.textContent = where(p) + (p.since ? `, ${span(L.now - p.since)}` : p.status === "not seen" && p.last_heard ? ` since ${when(p.last_heard)}` : ""));
  });
}
const names = (who, pick) => h("div", { className: "names" }, who.map(p =>
  h("button", { className: p.violation ? "danger" : "", onclick: () => pick(p.id) }, dot(p.role_id, p.kind), p.name)));
