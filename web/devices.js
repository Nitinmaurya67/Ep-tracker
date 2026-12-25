// Is everything working? Gateways, badges, this program, and what arrives from the gateways.
import { S, put, h, api, guard, stamp, clock, when, span, mac, table, by, toast, reload, dialog } from "./util.js";
import { GEAR } from "./cables.js";
import * as lab from "./devices-lab.js";
import * as available from "./available.js";
let box, look, timer;
export function render(m) { look = null; box = h("div", { className: "page" }); put(m, box); update(); }
export function leave() { clearInterval(timer); timer = null; available.leave(); }

export function update() {
  if (!S.live || !box?.isConnected) return;
  const L = S.live, live = g => L.gateways.find(x => x.id === g.id) || {};
  const now = JSON.stringify([L.health.map(x => x.id), L.gateways.map(g => [g.online, clock(g.last)]), L.people.map(p => [p.status, clock(p.last_heard), p.battery]), L.new_gateways, L.running_since, S.cfg.gateways, L.quiet_switches, L.hub && [L.hub.online, clock(L.hub.last)], L.people.map(p => p.gap && Math.round(p.gap)), L.gateways.map(g => g.share && Math.round(20 * g.share))]);
  if (now !== look && !(look && box.contains(document.activeElement))) { look = now; build(L, live); }
  for (const g of S.cfg.gateways) { const el = box.querySelector(`[data-rate="${g.id}"]`); if (el) el.textContent = live(g).online ? live(g).rate.toFixed(1) : ""; }
}
function build(L, live) {
  const status = p => ({ "off duty": "Off duty", "no notice": "Not tracked, no written notice", "no badge": "No badge", "not seen": h("span", { className: "warn" }, "Not heard") })[p.status] || "Working";
  const plan = g => by(S.cfg.plans, g.plan_id), metres = g => `${(g.x * plan(g).w * plan(g).m_per_px).toFixed(1)}, ${(g.y * plan(g).h * plan(g).m_per_px).toFixed(1)}`;
  const quiet = L.quiet_switches.map(id => by(S.cfg.equipment, id)).filter(Boolean);
  const old = box.querySelector("#connect") || connect(), found = box.querySelector("#available") || available.render();
  const device = S.me.anchors ? lab.sections(L, live, metres, () => { look = null; update(); }) : resort(L, live, metres, status);
  put(box, h("h1", {}, "Devices"),
    h("section", {}, h("h2", {}, L.health.length ? "Needs attention" : S.me.anchors && !L.hub.last ? "Nothing is connected yet" : "Everything is working"),
      quiet.map(e => h("p", { className: "bad" }, `Every gateway on ${e.name} is silent. Look at that ${GEAR[e.kind]} first: its power, and its network cable.`)),
      L.health.length > 0 && table(["Device", "Problem", "Since"], L.health.map(x => [x.label, h("span", { className: "bad" }, x.kind[0].toUpperCase() + x.kind.slice(1)), stamp(x.started)]))),
    found, device,
    h("section", {}, h("h2", {}, "This program"), h("p", {}, `Tracking since ${when(L.running_since)}. `, L.auto ? "It starts by itself with Windows, and again if it stops."
      : S.me.demo ? "The demo runs only until its window is closed." : h("span", { className: "warn" }, "It does not start by itself yet, so after a power cut nobody is tracked until someone starts it. On the server PC, run once: python run.py --autostart on")),
      L.was_off && h("p", {}, `Tracking was last off from ${stamp(L.was_off.started)} to ${stamp(L.was_off.ended)}, for ${span(L.was_off.ended - L.was_off.started)}. Reports list every time.`)), old);
}
function resort(L, live, metres, status) {
  return [
    h("section", {}, h("div", { className: "head" }, h("h2", {}, "Gateways"), h("a", { className: "button", href: "#plan?mode=gateways" }, "Open the floor plan")),
      table(["Name", "~Address", "Status", "#Signals per second", "Last heard", "~From left, top (m)", "~Height", ""], S.cfg.gateways.map(g => { const x = live(g); return [h("a", { href: `#plan?mode=gateways&gateway=${g.id}` }, g.name), mac(g.mac) || h("span", { className: "soft" }, "Not entered"),
        !g.mac ? "Planned" : x.online ? "Online" : h("span", { className: "bad" }, "Offline"), h("span", { "data-rate": g.id }), stamp(x.last) || "Never", metres(g), `${g.height} m`, h("a", { href: `#distance?gateway=${g.id}` }, "Signal test")]; }), "No gateways yet. Add them on the Floor plan page.")),
    h("section", {}, h("h2", {}, "Badges"), table(["Name", "~Address", "Status", "Last heard", "Battery"], S.cfg.staff.filter(p => p.badge).map(p => { const x = L.people.find(y => y.id === p.id) || {}; return [p.name, mac(p.badge), status(x), stamp(x.last_heard) || "Never",
      x.battery ? h("span", { className: x.battery < 2500 ? "bad" : "" }, `${(x.battery / 1000).toFixed(2)} V`) : "Not reported"]; }), "No badges assigned yet."))];
}

// ---------- for whoever connects the gateways ----------
function connect() {
  const el = h("div", { id: "connect" });
  if (S.cfg.intake_path) put(el, S.me.anchors ? lab.howto() : h("section", {}, h("h2", {}, "Connecting a gateway"),
      h("p", {}, "By HTTP: in the gateway's own settings page choose HTTP upload, JSON format, upload interval 1 second, and enter this address, ending with that gateway's MAC address:"),
      h("pre", {}, `${location.origin.replace("localhost", S.cfg.address || "SERVER-ADDRESS")}${S.cfg.intake_path}GATEWAY-MAC`), h("p", { className: "soft" }, "Treat this address like a password. Anyone who has it can send false locations."),
      h("p", {}, "By MQTT: turn it on in ", h("a", { href: "#settings" }, "Settings"), ". There you see what to enter in the gateway. The upload interval is 1 second there too.")),
    h("section", {}, h("details", { ontoggle: e => { clearInterval(timer); if (e.target.open) { messages(); timer = setInterval(messages, 2000); } } }, h("summary", {}, S.me.anchors ? "Watch what arrives from the badges" : "Watch what arrives from the gateways"), h("div", { id: "arrived" }))));
  return el;
}
const messages = guard(async () => {
  const el = document.getElementById("arrived");
  if (!el) return clearInterval(timer);
  const all = await api("GET", "/api/messages"), { gateways, unread } = all, name = m => S.cfg.gateways.find(g => g.mac === m)?.name || mac(m);
  const text = (t, title) => t && h("button", { className: "link", onclick: () => dialog(close => [h("h2", {}, title), h("pre", {}, t), h("div", { className: "row end" }, h("button", { onclick: () => close() }, "Close"))]) }, "Show");
  if (S.me.anchors) return put(el, lab.arrived(all, text));
  put(el, h("p", { className: "soft" }, "Addresses that are not your badges are hidden: they may be guests' phones."),
    table(["Gateway", "#Messages", "#Signals", "#Not understood", "Last", "Latest message"], gateways.map(g => [name(g.mac), g.messages, g.signals, g.odd ? h("span", { className: "bad" }, g.odd) : 0, clock(g.last, true), text(g.text, `Latest message from ${name(g.mac)}`) || h("span", { className: "soft" }, "Waiting…")]), "Nothing has arrived yet. Check the gateway's network cable and the address above."),
    unread.length > 0 && [h("h3", {}, "Messages that could not be read"), h("p", {}, "No badge address and signal strength were found in these. Send one to whoever maintains the system."), unread.map(u => [h("span", { className: "soft" }, `${mac(u.gateway)}, ${stamp(u.at)}`), h("pre", {}, u.text)])]);
});
