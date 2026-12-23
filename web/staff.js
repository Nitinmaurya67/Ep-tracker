import { S, put, h, api, reload, guard, field, pick, toast, dialog, confirmBox, role, mac, table } from "./util.js";
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
let main;
export function render(m) {
  main = m;
  const c = S.cfg, zones = c.zones.filter(z => !z.private);
  const rule = (r, z) => { const x = c.rules.find(y => y.role_id === r.id && y.zone_id === z.id); return !x || x.mode === "allow" ? "Allowed" : x.mode === "deny" ? h("span", { className: "bad" }, "Not allowed") : h("span", { className: "warn" }, `Up to ${x.minutes} min`); };
  put(main, h("div", { className: "page" },
    h("section", {}, h("div", { className: "head" }, h("h1", {}, "Staff"), h("button", { className: "main", onclick: guard(() => person()) }, "Add staff member")),
      table(["Name", "Role", "Shift", "Badge", "Written notice", ""], c.staff.map(p => [p.name, h("span", {}, h("i", { className: "dot", style: { background: role(p.role_id).color } }), role(p.role_id).name),
        `${p.shift_start} to ${p.shift_end}, ${p.days.length === 7 ? "every day" : [...p.days].map(d => DAYS[d - 1]).join(" ")}`,
        p.badge ? mac(p.badge) : h("span", { className: "warn" }, "No badge"), p.notice_date || h("span", { className: "warn" }, "Not given, so not tracked"),
        h("button", { className: "link", ariaLabel: `Edit ${p.name}`, onclick: guard(() => person(p)) }, "Edit")]), "Nobody added yet. Add the first staff member to start tracking.")),
    h("section", {}, h("div", { className: "head" }, h("h2", {}, "Roles and where they may go"), h("button", { onclick: guard(() => editRole()) }, "Add role")),
      table(["Role", ...zones.map(z => z.name), ""], c.roles.map(r => [r.name, ...zones.map(z => rule(r, z)), h("button", { className: "link", ariaLabel: `Edit ${r.name}`, onclick: guard(() => editRole(r)) }, "Edit")]), "Add the first role."))));
}
const done = async t => { await reload(); render(main); toast(t); };

async function person(p) {
  const f = p || { name: "", role_id: S.cfg.roles[0]?.id, badge: "", shift_start: "09:00", shift_end: "18:00", days: "123456", notice_date: "" };
  if (!f.role_id) throw new Error("Add a role first.");
  const name = h("input", { value: f.name, maxLength: 60 }), r = pick(S.cfg.roles.map(x => [x.id, x.name]), f.role_id), badge = h("input", { value: mac(f.badge) || "", placeholder: "C4:9A:01:22:3B:4F" });
  const a = h("input", { type: "time", value: f.shift_start }), b = h("input", { type: "time", value: f.shift_end }), notice = h("input", { type: "date", value: f.notice_date || "" });
  const days = DAYS.map((d, i) => h("input", { type: "checkbox", checked: f.days.includes(i + 1), value: i + 1 })), near = h("div"), err = h("p", { className: "bad", role: "alert" });
  let timer;
  const find = guard(async () => {
    await api("POST", "/api/pair", {}); clearInterval(timer);
    put(near, h("p", { className: "hint" }, "Hold the badge right next to a gateway…"));
    timer = setInterval(guard(async () => {
      const x = await api("GET", "/api/pair");
      put(near, h("p", { className: "hint" }, x.found.length ? "Loudest first. The badge you are holding should be at the top." : `Hold the badge right next to a gateway… ${x.left} s`),
        h("ul", { className: "plain" }, x.found.map(y => h("li", {}, h("button", { type: "button", className: "link", onclick: () => { badge.value = mac(y.badge); clearInterval(timer); put(near); } }, mac(y.badge)), ` ${Math.round(y.rssi)} dBm${y.owner ? `, ${y.owner}` : ""}`))));
      if (!x.left) clearInterval(timer);
    }), 1000);
  });
  const what = await dialog(close => h("form", { onsubmit: async e => {
    e.preventDefault(); err.textContent = "";
    try {
      await api(p ? "PUT" : "POST", p ? `/api/staff/${p.id}` : "/api/staff", { name: name.value, role_id: Number(r.value), badge: badge.value, shift_start: a.value, shift_end: b.value, days: days.filter(d => d.checked).map(d => d.value).join(""), notice_date: notice.value });
      close("Saved");
    } catch (x) { err.textContent = x.message; }
  } }, h("h2", {}, p ? `Edit ${p.name}` : "Add staff member"), field("Name", name), field("Role", r), field("Badge address", badge),
    h("button", { type: "button", onclick: find }, "Find badge nearby"), near,
    h("div", { className: "two" }, field("Shift starts", a), field("Shift ends", b)),
    h("fieldset", {}, h("legend", {}, "Working days"), h("div", { className: "days" }, days.map((d, i) => h("label", { className: "tick" }, d, DAYS[i])))),
    field("Written notice given on", notice, "Tracking starts only after this date is filled in, and only runs during the shift."), err,
    h("div", { className: "row end" }, p && h("button", { type: "button", className: "danger", onclick: () => close("delete") }, "Remove"), h("button", { type: "button", onclick: () => close() }, "Cancel"), h("button", { className: "main" }, "Save"))));
  clearInterval(timer);
  if (what === "delete") {
    if (!await confirmBox(`Remove ${p.name}?`, "Their location history is deleted and cannot be brought back. Recorded violations stay until their own time limit.", "Remove")) return;
    await api("DELETE", `/api/staff/${p.id}`); return done(`${p.name} removed`);
  }
  if (what) await done(what);
}

async function editRole(r) {
  const name = h("input", { value: r?.name || "", maxLength: 60 }), color = h("input", { type: "color", value: r?.color || "#0b6e75" }), rules = {}, err = h("p", { className: "bad", role: "alert" });
  const rows = S.cfg.zones.filter(z => !z.private).map(z => {
    const u = rules[z.id] = { ...(S.cfg.rules.find(x => r && x.role_id === r.id && x.zone_id === z.id) || { mode: "allow", minutes: 3 }) };
    const mins = h("span", { className: "mins", hidden: u.mode !== "limit" }, h("input", { type: "number", min: .25, max: 480, step: "any", value: u.minutes, ariaLabel: `Minutes in ${z.name}`, onchange: e => u.minutes = Number(e.target.value) }), " min");
    return h("div", { className: "rule" }, h("span", {}, z.name), pick([["allow", "Allowed"], ["limit", "Short visits"], ["deny", "Not allowed"]], u.mode, { ariaLabel: `Rule for ${z.name}`, onchange: e => { u.mode = e.target.value; mins.hidden = u.mode !== "limit"; } }), mins);
  });
  const what = await dialog(close => h("form", { onsubmit: async e => {
    e.preventDefault(); err.textContent = "";
    try { await api(r ? "PUT" : "POST", r ? `/api/roles/${r.id}` : "/api/roles", { name: name.value, color: color.value, rules }); close("Role saved"); } catch (x) { err.textContent = x.message; }
  } }, h("h2", {}, r ? `Edit ${r.name}` : "Add role"), field("Name", name), field("Colour of name tags", color), h("fieldset", {}, h("legend", {}, "Where they may go"), rows), err,
    h("div", { className: "row end" }, r && h("button", { type: "button", className: "danger", onclick: () => close("delete") }, "Delete"), h("button", { type: "button", onclick: () => close() }, "Cancel"), h("button", { className: "main" }, "Save role"))));
  if (what === "delete") { if (await confirmBox(`Delete ${r.name}?`, "Its rules are deleted too.", "Delete role")) { await api("DELETE", `/api/roles/${r.id}`); await done("Role deleted"); } }
  else if (what) await done(what);
}
