// Gateways and badges that are there but not connected yet, and how gateways get here at all. Part of the Devices page.
import { S, h, put, api, guard, pick, mac, fresh, toast, reload, by, span, word } from "./util.js";
import { state } from "./plan-gateways.js";
import { person } from "./staff.js";
let box, seen, timer, badges, looking = 0;

export function render() {
  clearInterval(timer); seen = null; badges = null;
  box = h("div", { id: "available" });
  const admin = S.me.user.level === "admin", again = guard(async () => {
    if (!box.isConnected) return clearInterval(timer);
    if (admin) seen = await api("GET", "/api/available");
    if (S.me.anchors || Date.now() < looking) badges = await api("GET", "/api/pair");
    show();
  });
  setTimeout(again); timer = setInterval(again, 2000);
  return box;
}
export function leave() { clearInterval(timer); timer = null; }

const wave = on => h("i", { className: on ? "wave on" : "wave", ariaHidden: "true" }, h("b"), h("b"), h("b"));
const line = (on, name, about, ...acts) => h("li", {}, wave(on), h("div", {}, h("b", {}, name), h("p", {}, about)), h("div", { className: "row" }, acts));

function show() {
  if (!S.live || !box.isConnected || box.contains(document.activeElement) && document.activeElement.tagName === "SELECT") return;     // somebody is choosing
  const L = S.live, waiting = seen?.waiting || [], lab = S.me.anchors, hub = S.cfg.equipment.find(e => e.kind === "gateway");
  const strange = lab ? L.hubs.filter(g => g.id !== hub?.address) : L.new_gateways.filter(m => !waiting.some(w => w.gateway === m));
  const loose = (badges?.found || []).filter(b => !b.owner), left = Math.max(0, Math.round((looking - Date.now()) / 1000));
  if (!box.firstChild) box.append(h("section"), h("section"));
  const [one, two] = box.children, soon = n => Math.round(n / 5);
  fresh(one, [seen?.state, waiting.map(w => [w.who, w.online, w.messages, soon(w.ago)]), strange, S.cfg.gateways, hub, seen?.mqtt.mode], () => [
    h("div", { className: "head" }, h("h2", {}, "Available gateways"), seen && h("a", { className: `link-state ${seen.state ? seen.state.ok ? "good" : "bad" : "soft"}`, href: "#settings" }, seen.state ? `MQTT: ${seen.state.text}` : "MQTT is off. Settings")),
    waiting.length + strange.length ? h("ul", { className: "plain found" },
      waiting.map(w => line(w.online, w.gateway ? mac(w.gateway) : w.name, [`By MQTT from ${w.ip}${w.name !== w.gateway ? `, named ${w.name}` : ""}. `, w.messages ? `${w.messages} messages${lab ? "" : `, ${w.signals} signals in the latest`}. ` : "Nothing sent yet. ", w.online ? "" : `Gone for ${span(w.ago)}. `, !w.safe && h("span", { className: "warn" }, "It signs in without a password, so another device could pretend to be it.")], ...choose(w.gateway, w))),
      strange.map(g => lab ? line(true, mac(g.id), `LoRaWAN gateway${g.rssi == null ? "" : `, hears the latest badge with ${Math.round(g.rssi)} dBm`}. Its reports arrive here already.`,
        h("button", { className: "main", onclick: guard(() => mine(hub, g.id)) }, hub?.address ? "It replaces the one on the plan" : "Connect"))
        : line(true, mac(g), "It sends to this program already, but is not on the plan.", ...choose(g))))
      : h("p", { className: "soft" }, lab ? hub?.address ? "The one gateway of the lab is connected. Another one would show up here." : "None yet. The gateway shows up here with the first report of a badge."
        : "None right now. A gateway shows up here by itself as soon as it sends to this program."),
  ]);
  fresh(two, [loose.map(b => [b.badge, soon(b.ago), b.rssi && Math.round(b.rssi / 5)]), left > 0 && left, S.cfg.staff.length], () => [
    h("div", { className: "head" }, h("h2", {}, "Available badges"), !lab && h("button", { onclick: guard(async () => { await api("POST", "/api/pair", {}); looking = Date.now() + 30000; show(); }), disabled: left > 0 }, left > 0 ? `Listening, ${left} s` : "Look for badges")),
    loose.length ? h("ul", { className: "plain found" }, loose.map(b => line(true, mac(b.badge), `${lab ? `Reported ${b.ago} s ago` : "Heard now"}${b.rssi == null ? ", heard no anchor" : `, ${lab ? "loudest anchor" : "signal"} ${Math.round(b.rssi)} dBm`}.`, ...give(b.badge)))) :
      h("p", { className: "soft" }, lab ? "None. A badge that nobody has yet shows up here with its first report." : left > 0 ? "Hold the badge right next to a gateway…" : "Press the button and hold the new badge right next to a gateway. Other Bluetooth devices are in range too, so they are looked at only for half a minute, when you ask."),
  ]);
}

// Which place on the plan is this gateway? Then connect it, and put its address there.
function choose(address, w) {
  const connect = async place => {
    const got = w ? (await api("POST", "/api/available", { who: w.who })).gateway : address;
    if (S.me.anchors) { toast("Connected. Its messages count from now on."); return after(); }
    if (place && got) {
      if (place === "new") {
        const n = S.cfg.gateways.length + 1, id = (await api("POST", "/api/gateways", { name: `Gateway ${n}`, plan_id: S.plan, x: .5, y: .5, height: 2.8, mac: got })).id;
        await reload(); toast("Connected. Now drag it to its place."); return location.hash = `#plan?mode=gateways&gateway=${id}`;
      }
      await api("PUT", `/api/gateways/${place}`, { ...by(S.cfg.gateways, place), mac: got });
    }
    toast(place ? `${by(S.cfg.gateways, place).name} connected` : "Connected"); return after();
  };
  if (S.me.anchors) return [h("button", { className: "main", onclick: guard(() => connect()) }, "Connect")];
  const free = S.cfg.gateways.filter(g => !g.mac), silent = S.cfg.gateways.filter(g => g.mac && state(g) !== "Online");
  const where = pick([...free.map(g => [g.id, g.name]), ["new", "A new place on the plan"], ...silent.map(g => [g.id, `${g.name}, instead of the silent one`])], (free[0] || { id: "new" }).id, { ariaLabel: `Where ${mac(address) || "this gateway"} hangs` });
  return [where, h("button", { className: "main", onclick: guard(() => connect(where.value)) }, "Connect")];
}
const mine = async (hub, id) => {
  if (!hub) throw new Error("Put the LoRaWAN gateway on the Floor plan first.");
  await api("PUT", `/api/equipment/${hub.id}`, { ...hub, address: id }); toast("Gateway connected"); await after();
};
function give(badge) {
  const without = S.cfg.staff.filter(p => !p.badge), who = pick([["new", "Somebody new"], ...without.map(p => [p.id, p.name])], "new", { ariaLabel: `Who wears ${mac(badge)}` });
  return [who, h("button", { className: "main", onclick: guard(async () => {
    if (who.value === "new") await person(null, badge);
    else { await api("PUT", `/api/staff/${who.value}`, { ...by(S.cfg.staff, who.value), badge }); toast(`Badge given to ${by(S.cfg.staff, who.value).name}`); }
    await after();
  }) }, "Give it to them")];
}
async function after() { await reload(); for (const el of box.children) el.key = null; show(); }

// ---------- Settings: how gateways reach this program by MQTT ----------
export async function mqttForm(again) {
  const { mqtt: m, state: now, senders } = await api("GET", "/api/available"), part = h("div");
  const input = (k, props = {}) => h("input", { value: m[k], autocomplete: "off", ...props, onchange: e => { m[k] = props.type === "number" ? Number(e.target.value) : e.target.value.trim(); } });
  const mode = pick([["off", "Off"], ["receive", "Gateways connect straight to this PC"], ["read", "Read from a broker that runs already"]], m.mode, { onchange: e => { m.mode = e.target.value; show(); } });
  const show = () => put(part, m.mode !== "off" && field2("Port", input("port", { type: "number", min: 1, max: 65535, required: true })),
    m.mode === "receive" && h("div", { className: "note-box" }, h("p", {}, "Enter this in every gateway:"), h("dl", {}, [["Server", S.cfg.address || "This PC. The demo can be reached from this PC only"], ["Port", m.port], ["Topic", m.topic || "/v1/devices/me/telemetry"], ["User name and password", "your own choice"]].map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])),
      h("p", { className: "soft" }, "Any topic will do. The gateway then shows up on the Devices page under Available gateways. Nothing it sends counts before you connect it there. Allow the port in Windows Firewall for private networks.")),
    m.mode === "read" && [field2("Broker", input("host", { required: true, placeholder: "192.168.1.10" })), field2("Topic", input("topic", { required: true }), word("If all gateways use the same topic, each message has to say which gateway it is from. Otherwise use one topic for each, ending with its MAC address, like /gw/pub/+.")),
      h("div", { className: "two" }, field2("User name", input("user")), field2("Password", input("password", { type: "password", autocomplete: "new-password", placeholder: m.has_password ? "Saved" : "" }))),
      h("label", { className: "tick" }, h("input", { type: "checkbox", checked: m.tls, onchange: e => { m.tls = e.target.checked; } }), h("span", {}, "Encrypted (TLS)")),
      h("p", { className: "soft" }, "ThingsBoard is not such a broker: it keeps what arrives on this topic to itself. Then let the gateways connect straight to this PC.")]);
  show();
  return [h("p", { className: now ? now.ok ? "good" : "bad" : "soft" }, now ? now.text : "Off. Gateways can always send by HTTP too, see the Devices page."),
    h("form", { onsubmit: guard(async e => { e.preventDefault(); await api("PUT", "/api/mqtt", m); await again("MQTT settings saved"); }) }, field2("Messages by MQTT", mode), part, h("button", { className: "main" }, "Save MQTT settings")),
    senders.length > 0 && [h("h3", {}, "Connected by MQTT"), h("ul", { className: "plain" }, senders.map(x => h("li", { className: "row" }, h("span", {}, x.name), h("button", { className: "link", onclick: guard(async () => { await api("DELETE", `/api/senders/${x.who}`); await again(`${x.name} disconnected`); }) }, "Disconnect"))))]];
}
const field2 = (label, input, hint) => h("label", {}, h("span", {}, label), input, hint && h("small", {}, hint));
