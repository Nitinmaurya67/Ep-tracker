// The Devices page of the lab: the one gateway, anchors that only call, badges that listen, and what the network server sends.
import { S, h, api, guard, mac, table, stamp, clock, span, battery, toast, reload } from "./util.js";
import { state } from "./plan-gateways.js";

export function sections(L, live, metres, redraw) {
  const hub = S.cfg.equipment.find(e => e.kind === "gateway"), waiting = S.cfg.gateways.filter(g => !g.mac || !live(g).online), { every, still } = L;
  const link = (g, m) => guard(async () => { await api("PUT", `/api/gateways/${g.id}`, { ...g, mac: m }); await reload(); redraw(); toast(`${g.name} linked`); });
  const usual = still > every ? `${span(every)} moving, ${span(still)} lying still` : span(every), odd = x => x.gap > 1.5 * still || x.gap < every / 2;
  const gap = x => !x.gap ? h("span", { className: "soft" }, "Not known yet") : [h("span", { className: odd(x) ? "warn" : "" }, span(x.gap)), odd(x) && h("small", { className: "note" }, `Expected: ${usual}. Change it in the badge or in Settings.`)].filter(Boolean);
  const status = p => ({ "off duty": "Off duty", "no notice": "Not tracked, no written notice", "no badge": "No badge", "not seen": h("span", { className: "warn" }, "Not heard") })[p.status] || "Working";
  return [
    L.new_gateways.length > 0 && h("section", {}, h("h2", {}, "New anchors heard"), h("p", {}, "Badges hear these, but they are not on the plan yet. The loudest is first."), L.new_gateways.map(m => h("div", { className: "row" }, h("b", {}, mac(m)),
      waiting.slice(0, 12).map(g => h("button", { onclick: link(g, m) }, g.mac ? `It replaces ${g.name}` : `It is ${g.name}`))))),
    h("section", {}, h("h2", {}, "The gateway"), h("p", {}, `${hub?.name || "LoRaWAN gateway"}: `, !L.hub.last ? h("span", { className: "soft" }, "nothing has come through it yet.") : L.hub.online ? h("span", { className: "good" }, "working.") : h("span", { className: "bad" }, "silent."),
      L.hub.last && ` Last report at ${clock(L.hub.last, true)}.`), h("p", { className: "soft" }, "It passes on what the badges send. One is enough for the whole lab, because it takes no part in finding the place.")),
    h("section", {}, h("div", { className: "head" }, h("h2", {}, "Anchors"), h("a", { className: "button", href: "#plan?mode=gateways" }, "Open the floor plan")),
      table(["Name", "~Address or number", "Status", "#Heard when near", "Last heard", "~From left, top (m)", "~Height", ""], S.cfg.gateways.map(g => { const x = live(g), t = state(g); return [h("a", { href: `#plan?mode=gateways&gateway=${g.id}` }, g.name), mac(g.mac) || h("span", { className: "soft" }, "Not entered"),
        t === "Not heard" ? h("span", { className: "bad" }, t) : t, x.share == null ? "" : [`${Math.round(100 * x.share)}%`, h("span", { className: "gauge" }, h("i", { style: { width: `${100 * x.share}%` } }))], stamp(x.last) || "Never", metres(g), `${g.height} m`, h("a", { href: `#distance?gateway=${g.id}` }, "Signal test")]; }), "No anchors yet. The Guide shows where they go."),
      h("p", { className: "soft gap" }, "Heard when near: in how many of the latest reports of badges close by the anchor was named. If it drops, look at its battery and at what stands in front of it.")),
    h("section", {}, h("h2", {}, "Badges"), table(["Name", "~DevEUI", "Status", "Last report", "Reports every", "~Battery"], S.cfg.staff.filter(p => p.badge).map(p => { const x = L.people.find(y => y.id === p.id) || {}; return [p.name, mac(p.badge), status(x), stamp(x.last_heard) || "Never", gap(x),
      battery(x.battery)]; }), "No badges assigned yet."))];
}

export const howto = () => h("section", {}, h("h2", {}, "Connecting the gateway"),
  h("ol", { className: "steps" }, h("li", {}, "Register the gateway and every badge in a LoRaWAN network server, for example ChirpStack on this PC."),
    h("li", {}, "MOKO's LW004-PB, LW006 and LW008-MT need no decoder: this program reads their messages itself. For any other badge, enter the decoder of its maker there."),
    h("li", {}, "Add an HTTP integration (also called a webhook), format JSON, with this address:")),
  h("pre", {}, `${location.origin.replace("localhost", S.cfg.address || "SERVER-ADDRESS")}${S.cfg.intake_path}`),
  h("p", {}, "ChirpStack on this PC, in Docker: write host.docker.internal as the address of this PC. Its own page also wants port 8080, so give it another one first: in its docker-compose.yml, \"8081:8080\" instead of \"8080:8080\". For India change eu868 to in865 in the same file."),
  h("p", {}, "By MQTT instead: turn it on in ", h("a", { href: "#settings" }, "Settings"), "."),
  h("p", { className: "soft" }, "Treat this address like a password. Anyone who has it can send false locations. It belongs to the lab only: the resort has its own."));

export function arrived({ gateways, unread }, text) {
  const name = m => S.cfg.staff.find(p => p.badge === m)?.name || (m === "unknown" ? "Unknown sender" : mac(m));
  return [h("p", { className: "soft" }, "Addresses that are not your badges or anchors are hidden: they may be guests' phones."),
    table(["Badge", "#Messages", "#Anchors named", "#Without anchors", "Last", "Latest message"], gateways.map(g => [name(g.mac), g.messages, g.signals, g.odd ? h("span", { className: g.signals ? "" : "bad" }, g.odd) : 0, clock(g.last, true), text(g.text, `Latest message from ${name(g.mac)}`) || h("span", { className: "soft" }, "Waiting…")]),
      "Nothing has arrived yet. Check in the network server that the gateway is online, that the badge has joined, and that the address above is entered."),
    unread.length > 0 && [h("h3", {}, "Messages without an anchor"), h("p", {}, "Now and then this is normal: badges also send a sign of life. If a badge sends nothing else, it hears no anchor, or it is of a kind that needs a decoder in the network server."), unread.map(u => [h("span", { className: "soft" }, `${name(u.gateway)}, ${stamp(u.at)}`), h("pre", {}, u.text)])]];
}
