import { S, phone, put, fresh, h, api, guard, role, zone, areaName, dot, clock, when, span, dialog, planPicker, toast } from "./util.js";
import { PlanMap } from "./map.js";
import { ANSWERS, answer } from "./answer.js";
let map, off, side, passes, rest, drawn, all;

export function render(main) {
  map = new PlanMap({ crop: true, onresize: () => { drawn = null; update(); } });
  drawn = null; all = false;
  off = h("section"); side = h("section"); passes = h("section"); rest = h("section");
  const canAsk = "Notification" in window && isSecureContext && Notification.permission === "default";
  const picker = planPicker(() => { put(main); render(main); update(); });
  main.append(h("div", { className: "board" }, h("div", { className: "panel" }, off, side, passes),
    h("div", { className: "sheet" }, (picker || canAsk) && h("div", { className: "bar" }, picker,
      canAsk && h("button", { onclick: async e => { await Notification.requestPermission(); e.target.remove(); } }, "Show alerts on this computer")), map.svg),
    h("div", { className: "panel" }, rest)));
}
export function leave() { map?.watch.disconnect(); }

export function update() {
  if (!map?.svg.isConnected || !S.live) return;
  const L = S.live, alarm = new Set(L.people.filter(p => p.violation).map(p => p.zone_id));
  const look = JSON.stringify([[...alarm], L.gateways.map(g => g.online), map.px]);
  if (look !== drawn) {
    drawn = look;
    map.drawAreas(z => alarm.has(z.id) ? "alarm" : "");
    map.drawGateways(g => L.gateways.find(x => x.id === g.id)?.online);
  }
  map.drawPeople(L.people, person, crowd);
  wasOff(L); alerts(L); allowed(L);
  phone.matches ? byArea(L) : roll(L);
}

// ---------- what needs a look ----------
function wasOff(L) {
  const o = L.was_off, seen = v => { try { return v ? localStorage.offSeen = v : localStorage.offSeen; } catch { return null; } };
  const show = o && Number(o.people) && L.now - o.ended < 86400 && seen() !== String(o.ended);
  fresh(off, [show && o.id], () => show && h("article", { className: "alert over" }, h("strong", {}, `Tracking was off for ${span(o.ended - o.started)}`),
    h("p", {}, `From ${when(o.started)} to ${when(o.ended)}. Nothing was recorded in that time. Staff on duty then: ${o.people}.`),
    h("button", { onclick: () => { seen(String(o.ended)); wasOff(S.live); } }, "OK")));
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
    !L.alerts.length && h("p", { className: "soft" }, S.cfg.staff.length ? "Everyone on duty is where they are allowed to be."
      : "No staff added yet. Add people on the Staff page."),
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

// ---------- who is on duty ----------
const ON = ["here", "private", "not seen"];
const where = p => p.status === "here" ? zone(p.zone_id)?.name : { private: "Private area", "not seen": "Not seen" }[p.status];

function roll(L) {
  const on = L.people.filter(p => ON.includes(p.status));
  rest.key = null;
  put(rest, h("h2", {}, `${on.length} on duty`), h("ul", { className: "plain people" },
    on.map(p => h("li", {}, h("span", {}, dot(p.role_id), p.name),
      h("span", { className: p.violation ? "bad" : "soft" }, where(p), p.since ? `, ${span(L.now - p.since)}` : "")))));
}
// On a phone the map is too small for every name, so list who is in each area.
function byArea(L) {
  const on = L.people.filter(p => ON.includes(p.status)), areas = S.cfg.zones.filter(z => !z.private);
  const groups = [...areas.map(z => [z.id, areaName(z), on.filter(p => p.zone_id === z.id)]),
    ...["private", "not seen"].map(k => [k, where({ status: k }), on.filter(p => p.status === k)])];
  fresh(rest, groups.map(g => g[1]), () => [h("h2"), h("ul", { className: "plain where" }, groups.map(() => h("li"))), h("p", { className: "soft" })]);
  const [title, list, empty] = rest.children, none = groups.filter(([id, , who]) => typeof id === "number" && !who.length).map(g => g[1]);
  title.textContent = `${on.length} on duty`;
  empty.textContent = on.length && none.length ? `Nobody in: ${none.join(", ")}.` : "";
  groups.forEach(([, name, who], i) => {
    list.children[i].hidden = !who.length;
    fresh(list.children[i], who.map(p => [p.id, p.name, p.role_id, !!p.violation]), () => [h("span", {}, name, " ", h("b", {}, who.length)), names(who, person)]);
  });
}
const names = (who, pick) => h("div", { className: "names" }, who.map(p =>
  h("button", { className: p.violation ? "danger" : "", onclick: () => pick(p.id) }, dot(p.role_id), p.name)));

function crowd(z, who) {
  dialog(close => [h("h2", {}, `${who.length} people in ${areaName(z)}`),
    names([...who].sort((a, b) => !!b.violation - !!a.violation), id => { close(); person(id); }),
    h("div", { className: "row end" }, h("button", { onclick: () => close() }, "Close"))]);
}
function person(id) {
  const p = S.live.people.find(x => x.id === id);
  if (p) dialog(close => [h("h2", {}, p.name), h("p", {}, `${role(p.role_id).name}. ${where(p)}${p.since ? ` since ${clock(p.since)}` : ""}.`),
    h("p", { className: "soft" }, "The map shows which area someone is in, not their exact spot."),
    h("div", { className: "row end" }, h("a", { className: "button", href: `#history?who=${id}`, onclick: () => close() }, "Movements today"), h("button", { onclick: () => close() }, "Close"))]);
}
