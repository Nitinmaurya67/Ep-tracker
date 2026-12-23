import { S, put, h, api, guard, confirmBox, reload, stamp, clock, when, span, mac, table, toast } from "./util.js";
let main, box, last;
export function render(m) { main = m; last = null; box = h("div", { className: "page" }); put(main, box); update(); extra(); }
export function update() {
  if (!S.live || !box?.isConnected) return;
  const L = S.live, look = JSON.stringify([L.health.map(x => x.id), L.gateways.map(g => [g.online, clock(g.last)]), L.people.map(p => [p.status, clock(p.last_heard), p.battery]), L.new_gateways, L.running_since]);
  if (look === last || box.contains(document.activeElement) && last) return;
  last = look;
  const old = box.querySelector("#extra") || h("div", { id: "extra" });
  const status = p => ({ "off duty": "Off duty", "no notice": "Not tracked, no written notice", "no badge": "No badge" })[p.status];
  put(box, h("h1", {}, "Devices"),
    h("section", {}, h("h2", {}, L.health.length ? "Needs attention" : "Everything is working"), L.health.length > 0 && table(["Device", "Problem", "Since"], L.health.map(x => [x.label, h("span", { className: "bad" }, x.kind[0].toUpperCase() + x.kind.slice(1)), stamp(x.started)]))),
    L.new_gateways.length > 0 && h("section", {}, h("h2", {}, "New gateways"), h("p", {}, `${L.new_gateways.map(mac).join(", ")} ${L.new_gateways.length > 1 ? "are" : "is"} sending data but not on a plan. Use Add gateway on the Areas page.`)),
    h("section", {}, h("h2", {}, "Gateways"), table(["Name", "Address", "Status", "Last heard", ""], S.cfg.gateways.map(g => { const x = L.gateways.find(y => y.id === g.id) || {}; return [g.name, mac(g.id), x.online ? "Online" : h("span", { className: "bad" }, "Offline"), stamp(x.last) || "Never",
      h("button", { className: "link", ariaLabel: `Remove ${g.name}`, onclick: guard(async () => { if (await confirmBox(`Remove ${g.name}?`, "Areas on its plan will need to be taught again.", "Remove gateway")) { await api("DELETE", `/api/gateways/${g.id}`); await reload(); last = null; update(); toast("Gateway removed"); } }) }, "Remove")]; }), "No gateways yet. Add them on the Areas page.")),
    h("section", {}, h("h2", {}, "Badges"), table(["Name", "Badge", "Status", "Last heard", "Battery"], S.cfg.staff.filter(p => p.badge).map(p => { const x = L.people.find(y => y.id === p.id) || {}; return [p.name, mac(p.badge), status(x) || (x.status === "not seen" ? h("span", { className: "warn" }, "Not seen") : "Working"), stamp(x.last_heard) || "Never",
      x.battery ? h("span", { className: x.battery < 2500 ? "bad" : "" }, `${(x.battery / 1000).toFixed(2)} V`) : "Not reported"]; }), "No badges assigned yet.")),
    h("section", {}, h("h2", {}, "This program"), h("p", {}, `Tracking since ${when(L.running_since)}. `, L.auto ? "It starts by itself with Windows, and again if it stops."
      : S.me.demo ? "The demo runs only until its window is closed." : h("span", { className: "warn" }, "It does not start by itself yet, so after a power cut nobody is tracked until someone starts it. On the server PC, run once: python run.py --autostart on")),
      L.was_off && h("p", {}, `Tracking was last off from ${stamp(L.was_off.started)} to ${stamp(L.was_off.ended)}, for ${span(L.was_off.ended - L.was_off.started)}. Reports list every time.`)), old);
}
const extra = guard(async () => {
  if (!S.cfg.intake_path) return;
  const un = await api("GET", "/api/unread"), el = box.querySelector("#extra");
  el && put(el, h("section", {}, h("h2", {}, "Connecting a gateway"),
      h("p", {}, "In the gateway's own settings page choose HTTP upload, JSON format, upload interval 1 second, and enter this address, ending with that gateway's MAC address:"),
      h("pre", {}, `${location.origin.replace("localhost", "SERVER-ADDRESS")}${S.cfg.intake_path}GATEWAY-MAC`), h("p", { className: "soft" }, "Treat this address like a password. Anyone who has it can send false locations.")),
    un.length > 0 && h("section", {}, h("h2", {}, "Messages that could not be read"), h("p", {}, "These arrived but no badge address and signal strength were found in them. Send one to whoever maintains the system."), un.map(u => [h("span", { className: "soft" }, `${mac(u.gateway)}, ${stamp(u.at)}`), h("pre", {}, u.text)])));
});
