// Settings: this device, floor plans, general, accounts, and the log of who did what.
import { S, put, h, api, reload, guard, field, pick, toast, form, confirmBox, stamp, store, table, word } from "./util.js";
import { chime } from "./sound.js";
import { mqttForm } from "./available.js";
let main;
export async function render(m) {
  main = m;
  const c = S.cfg, v = c.settings, admin = S.me.user.level === "admin", log = await api("GET", "/api/audit");
  const mqtt = admin && await mqttForm(again);
  const num = (k, min, max, step = 1) => h("input", { type: "number", min, max, step, value: v[k], onchange: e => v[k] = Number(e.target.value) });
  put(main, h("div", { className: "page" }, h("h1", {}, "Settings"),
    h("section", {}, h("h2", {}, "This device"), h("form", {},
      field("Colours", pick([["auto", "Light or dark, like this device"], ["light", "Always light"], ["dark", "Always dark"]], store.get("theme", "auto"), { onchange: e => { store.set("theme", e.target.value); window.paintTheme(); } })),
      h("label", { className: "tick" }, h("input", { type: "checkbox", checked: store.get("sound", false), onchange: e => { store.set("sound", e.target.checked); if (e.target.checked) chime(); } }),
        h("span", {}, "Play a soft sound for a new alert", h("small", {}, "Off is best where guests can hear it."))))),
    h("section", {}, h("div", { className: "head" }, h("h2", {}, "Floor plans"), h("div", { className: "row" }, h("button", { onclick: guard(() => plan()) }, "Add from a picture"), h("button", { onclick: guard(blank) }, "Add by size, without a picture"))),
      table(["Name", "Size", ""], c.plans.map(p => [p.name, h("span", { className: p.scale_checked ? "" : "warn" }, `${(p.w * p.m_per_px).toFixed(1)} × ${(p.h * p.m_per_px).toFixed(1)} m${p.scale_checked ? "" : ", not checked"}`),
        h("div", { className: "row" }, h("button", { className: "link", onclick: guard(() => plan(p)) }, p.file ? "Replace picture or rename" : "Add picture or rename"), h("a", { href: `#plan?mode=measure&plan=${p.id}` }, "Set scale"), c.plans.length > 1 && h("button", { className: "link", onclick: guard(async () => {
          if (await confirmBox(`Delete ${p.name}?`, word("Its areas, rules, gateways and cables are deleted too."), "Delete floor plan")) { await api("DELETE", `/api/plans/${p.id}`); await again("Floor plan deleted"); } }) }, "Delete"))]))),
    admin && h("section", {}, h("h2", {}, "General"), h("form", { onsubmit: guard(async e => { e.preventDefault(); await api("PUT", "/api/settings", v); await again("Settings saved"); }) },
      field("Site name", h("input", { value: v.site_name, onchange: e => v.site_name = e.target.value })),
      field("Height at which badges are worn (metres)", num("badge_height", .2, 2.5, .1), "On the chest is about 1.2 m, on the belt about 1 m."),
      field("Delete location history after (days)", num("keep_location_days", 1, 365)), field("Delete violations after (days)", num("keep_violation_days", 1, 1095), "Ask your lawyer how long you need these under the DPDP Act."),
      S.me.anchors && [field("Moving badges report every (seconds)", num("report_every_s", 1, 600), "Enter what is set in the badges. This program does not change them, it only has to know how long to wait."),
        field("Badges lying still report every (seconds)", num("report_still_s", 1, 3600), "In motion mode a badge saves its battery while it does not move."),
        field("Sending power set in the anchors (dBm)", num("anchor_power", -40, 10), "“Tx power” in SLOT1 of MOKO's app BeaconX Pro, the same in all anchors. 0 if you did not change it.")],
      field(S.me.anchors ? "Report an anchor not heard after (seconds)" : "Report a gateway offline after (seconds)", num("gateway_offline_s", 15, 3600)), field("Report a badge not heard after (seconds)", num("badge_missing_s", 60, 7200)),
      field("Phone alerts address", h("input", { value: v.phone_alert_url, placeholder: "http://192.168.1.10:8090/restaurant", onchange: e => v.phone_alert_url = e.target.value }), "An ntfy topic. Managers get alerts in the ntfy app even when this page is closed. Leave empty to turn off."),
      h("label", { className: "tick" }, h("input", { type: "checkbox", checked: v.phone_alert_names, onchange: e => v.phone_alert_names = e.target.checked }), h("span", {}, "Include staff names in phone alerts", h("small", {}, "Only turn this on if the alert server is your own."))),
      h("button", { className: "main" }, "Save settings"))),
    admin && h("section", {}, h("h2", {}, "MQTT"), mqtt),
    admin && !S.me.demo && h("section", {}, h("div", { className: "head" }, h("h2", {}, "Accounts"), h("button", { onclick: guard(account) }, "Add account")),
      table(["Username", "Can do", ""], c.users.map(u => [u.username, u.level === "admin" ? "Everything" : "Everything except settings and accounts", u.id !== S.me.user.id && h("button", { className: "link", onclick: guard(async () => {
        if (await confirmBox(`Delete ${u.username}?`, "They are signed out within half a minute.", "Delete account")) { await api("DELETE", `/api/users/${u.id}`); await again("Account deleted"); } }) }, "Delete")]))),
    h("section", {}, h("h2", {}, "Who did what"), table(["When", "Who", "What"], log.slice(0, 50).map(l => [stamp(l.ts), l.who, l.what]), "Nothing yet."))));
}
async function again(t) { await reload(); document.getElementById("site").textContent = S.cfg.settings.site_name; await render(main); toast(t); }

async function plan(p) {
  const name = h("input", { value: p?.name || "", maxLength: 60, required: true }), file = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp", required: !p });
  if (await form(p ? p.name : "Add floor plan", [field("Name", name), field("Picture (PNG, JPG or WebP)", file, p ? word("Areas and gateways keep their position relative to the picture. Check them on the Floor plan page afterwards.") : "")], async () => {
    const blob = file.files[0];
    if (!blob) return api("PUT", `/api/plans/${p.id}`, { name: name.value });
    let size;
    try { const b = await createImageBitmap(blob); size = [b.width, b.height]; } catch { throw new Error("That file is not a picture this browser can open."); }
    await api("POST", `/api/plans?${new URLSearchParams({ name: name.value, w: size[0], h: size[1], ...(p && { id: p.id }) })}`, undefined, blob);
  }, "Save floor plan")) await again(p ? "Floor plan saved" : "Floor plan added. Set its scale next.");
}
async function blank() {
  const name = h("input", { maxLength: 60, required: true, placeholder: "First floor" }), size = value => h("input", { type: "number", min: 1, max: 2000, step: "any", value, required: true }), w = size(20), l = size(12);
  if (await form("Add floor plan by size", [h("p", { className: "soft" }, "You get an empty plan with a grid of metres to draw areas on. A picture can be added later."), field("Name", name), h("div", { className: "two" }, field("Width (m)", w), field("Length (m)", l))], async () => {
    S.plan = (await api("POST", "/api/plans/blank", { name: name.value, width: Number(w.value), length: Number(l.value) })).id;
  }, "Add floor plan")) { await reload(); location.hash = "#plan?mode=areas"; }
}
async function account() {
  const u = h("input", { autocomplete: "off", required: true }), pw = h("input", { type: "password", autocomplete: "new-password", required: true }), l = pick([["manager", "Manager: everything except settings and accounts"], ["admin", "Administrator: everything"]]);
  if (await form("Add account", [field("Username", u), field("Password", pw, "At least 10 characters."), field("Can do", l)], () => api("POST", "/api/users", { username: u.value, password: pw.value, level: l.value }), "Add account")) await again("Account added");
}
