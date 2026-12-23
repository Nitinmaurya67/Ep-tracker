import { S, put, h, api, reload, guard, field, pick, toast, dialog, confirmBox, stamp, table } from "./util.js";
let main;
export async function render(m) {
  main = m;
  const c = S.cfg, v = c.settings, admin = S.me.user.level === "admin", log = await api("GET", "/api/audit");
  const num = (k, min, max) => h("input", { type: "number", min, max, value: v[k], onchange: e => v[k] = Number(e.target.value) });
  put(main, h("div", { className: "page" }, h("h1", {}, "Settings"),
    h("section", {}, h("div", { className: "head" }, h("h2", {}, "Floor plans"), h("button", { onclick: guard(() => plan()) }, "Add floor plan")),
      table(["Name", ""], c.plans.map(p => [p.name, h("div", { className: "row" }, h("button", { className: "link", onclick: guard(() => plan(p)) }, "Replace image or rename"), c.plans.length > 1 && h("button", { className: "link", onclick: guard(async () => {
        if (await confirmBox(`Delete ${p.name}?`, "Its areas, rules and gateways are deleted too.", "Delete floor plan")) { await api("DELETE", `/api/plans/${p.id}`); again("Floor plan deleted"); } }) }, "Delete"))]))),
    admin && h("section", {}, h("h2", {}, "General"), h("form", { onsubmit: guard(async e => { e.preventDefault(); await api("PUT", "/api/settings", v); again("Settings saved"); }) },
      field("Site name", h("input", { value: v.site_name, onchange: e => v.site_name = e.target.value })),
      field("Delete location history after (days)", num("keep_location_days", 1, 365)), field("Delete violations after (days)", num("keep_violation_days", 1, 1095), "Ask your lawyer how long you need these under the DPDP Act."),
      field("Report a gateway offline after (seconds)", num("gateway_offline_s", 15, 3600)), field("Report a badge not seen after (seconds)", num("badge_missing_s", 60, 7200)),
      field("Phone alerts address", h("input", { value: v.phone_alert_url, placeholder: "http://192.168.1.10:8090/restaurant", onchange: e => v.phone_alert_url = e.target.value }), "An ntfy topic. Managers get alerts in the ntfy app even when this page is closed. Leave empty to turn off."),
      h("label", { className: "tick" }, h("input", { type: "checkbox", checked: v.phone_alert_names, onchange: e => v.phone_alert_names = e.target.checked }), h("span", {}, "Include staff names in phone alerts", h("small", {}, "Only turn this on if the alert server is your own."))),
      h("button", { className: "main" }, "Save settings"))),
    admin && !S.me.demo && h("section", {}, h("div", { className: "head" }, h("h2", {}, "Accounts"), h("button", { onclick: guard(account) }, "Add account")),
      table(["Username", "Can do", ""], c.users.map(u => [u.username, u.level === "admin" ? "Everything" : "Everything except settings and accounts", u.id !== S.me.user.id && h("button", { className: "link", onclick: guard(async () => {
        if (await confirmBox(`Delete ${u.username}?`, "They are signed out within half a minute.", "Delete account")) { await api("DELETE", `/api/users/${u.id}`); again("Account deleted"); } }) }, "Delete")]))),
    h("section", {}, h("h2", {}, "Who did what"), table(["When", "Who", "What"], log.slice(0, 50).map(l => [stamp(l.ts), l.who, l.what]), "Nothing yet."))));
}
async function again(t) { await reload(); document.getElementById("site").textContent = S.cfg.settings.site_name; await render(main); toast(t); }

async function plan(p) {
  const name = h("input", { value: p?.name || "", maxLength: 60 }), file = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp" });
  const ok = await dialog(close => [h("h2", {}, p ? `Replace ${p.name}` : "Add floor plan"), field("Name", name), field("Picture (PNG, JPG or WebP)", file, p && "Areas and gateways keep their position relative to the picture. Check them on the Areas page afterwards."),
    h("div", { className: "row end" }, h("button", { onclick: () => close() }, "Cancel"), h("button", { className: "main", onclick: () => close(true) }, "Save floor plan"))]);
  if (!ok) return;
  let blob = file.files[0];
  if (!blob && !p) throw new Error("Choose a picture of the floor plan.");
  blob ??= await (await fetch(`/plans/${p.file}`)).blob();
  let size;
  try { const b = await createImageBitmap(blob); size = [b.width, b.height]; } catch { throw new Error("That file is not a picture this browser can open."); }
  await api("POST", `/api/plans?${new URLSearchParams({ name: name.value, w: size[0], h: size[1], ...(p && { id: p.id }) })}`, undefined, blob);
  await again("Floor plan saved");
}
async function account() {
  const u = h("input", { autocomplete: "off" }), pw = h("input", { type: "password", autocomplete: "new-password" }), l = pick([["manager", "Manager: everything except settings and accounts"], ["admin", "Administrator: everything"]]);
  if (!await dialog(close => [h("h2", {}, "Add account"), field("Username", u), field("Password", pw, "At least 10 characters."), field("Can do", l), h("div", { className: "row end" }, h("button", { onclick: () => close() }, "Cancel"), h("button", { className: "main", onclick: () => close(true) }, "Add account"))])) return;
  await api("POST", "/api/users", { username: u.value, password: pw.value, level: l.value }); await again("Account added");
}
