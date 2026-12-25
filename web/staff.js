// Staff, items such as trolleys, and which role may go where.
import { S, put, h, api, reload, guard, field, pick, toast, form, confirmBox, role, mac, table, areaName, dot } from "./util.js";
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], MODES = [["allow", "Allowed"], ["limit", "Short visits"], ["deny", "Not allowed"]];
let main;
export function render(m) {
  main = m;
  const people = S.cfg.staff.filter(p => p.kind !== "item"), items = S.cfg.staff.filter(p => p.kind === "item");
  const badge = p => p.badge ? mac(p.badge) : h("span", { className: "warn" }, "No badge"), edit = (p, f) => h("button", { className: "link", ariaLabel: `Edit ${p.name}`, onclick: guard(() => f(p)) }, "Edit");
  const group = p => h("span", { className: "named" }, dot(p.role_id, p.kind), role(p.role_id).name);
  put(main, h("div", { className: "page wide" },
    h("section", {}, h("div", { className: "head" }, h("h1", {}, "Staff"), h("button", { className: "main", onclick: guard(() => person()) }, "Add staff member")),
      table(["Name", "Role", "~Shift", "Badge", "Written notice", ""], people.map(p => [p.name, group(p),
        `${p.shift_start} to ${p.shift_end}, ${p.days.length === 7 ? "every day" : [...p.days].map(d => DAYS[d - 1]).join(" ")}`,
        badge(p), p.notice_date || h("span", { className: "warn" }, "Not given, so not tracked"), edit(p, person)]), "Nobody added yet. Add the first staff member to start tracking.")),
    h("section", {}, h("div", { className: "head" }, h("h2", {}, "Items"), h("button", { onclick: guard(() => item()) }, "Add item")),
      table(["Name", "Group", "Badge", ""], items.map(p => [p.name, group(p), badge(p), edit(p, item)]), "Trolleys, tool boxes and other things can wear a badge too. They get rules like staff do, and are shown day and night.")),
    h("section", {}, h("div", { className: "head" }, h("h2", {}, "Who may go where"), h("button", { onclick: guard(() => editRole()) }, "Add role or group")), matrix())));
}
const done = async t => { await reload(); if (/^#staff/.test(location.hash)) render(main); toast(t); };

// ---------- rules: one row per role, one column per area, changed right there ----------
function matrix() {
  const zones = S.cfg.zones.filter(z => !z.private);
  if (!S.cfg.roles.length) return h("p", { className: "soft" }, "Add the first role.");
  if (!zones.length) return h("p", { className: "soft" }, "Draw areas on the Floor plan page first.");
  const cell = (r, z) => {
    const rule = { mode: "allow", minutes: 3, ...S.cfg.rules.find(x => x.role_id === r.id && x.zone_id === z.id) };
    const save = guard(async () => {
      if (rule.mode === "limit" && !(rule.minutes >= .25)) return;
      await api("PUT", `/api/roles/${r.id}`, { name: r.name, color: r.color, rules: { [z.id]: { mode: rule.mode, minutes: rule.minutes } } });
      await reload(); toast(`${r.name} in ${z.name}: ${rule.mode === "limit" ? `up to ${rule.minutes} min` : MODES.find(m => m[0] === rule.mode)[1].toLowerCase()}`);
    });
    const mins = h("input", { type: "number", min: .25, max: 480, step: "any", value: rule.minutes, hidden: rule.mode !== "limit", ariaLabel: `Minutes for ${r.name} in ${z.name}`, onchange: e => { rule.minutes = Number(e.target.value); save(); } });
    const unit = h("span", { hidden: rule.mode !== "limit" }, "min");
    return h("span", { className: "cell" }, pick(MODES, rule.mode, { className: rule.mode, ariaLabel: `${r.name} in ${z.name}`,
      onchange: e => { rule.mode = e.target.className = e.target.value; mins.hidden = unit.hidden = rule.mode !== "limit"; save(); } }), mins, unit);
  };
  const t = table(["Role", ...zones.map(areaName), ""], S.cfg.roles.map(r => [h("span", { className: "named" }, dot(r.id), r.name), ...zones.map(z => cell(r, z)),
    h("button", { className: "link", ariaLabel: `Edit ${r.name}`, onclick: guard(() => editRole(r)) }, "Edit")]));
  t.classList.add("matrix");
  return [t, h("p", { className: "soft" }, "Every change counts at once.")];
}
async function editRole(r) {
  const name = h("input", { value: r?.name || "", maxLength: 60, required: true }), color = h("input", { type: "color", value: r?.color || "#0b6e75" });
  const what = await form(r ? `Edit ${r.name}` : "Add role or group", [field("Name", name), field("Colour on the plan", color, "Name tags have white text, so choose a dark colour.")],
    () => api(r ? "PUT" : "POST", r ? `/api/roles/${r.id}` : "/api/roles", { name: name.value, color: color.value, rules: {} }), "Save", r && ["Delete", "delete"]);
  if (what === "delete") { if (await confirmBox(`Delete ${r.name}?`, "Its rules are deleted too.", "Delete")) { await api("DELETE", `/api/roles/${r.id}`); await done(`${r.name} deleted`); } }
  else if (what) await done(r ? "Saved" : `${name.value} added. It may go everywhere until you change its row.`);
}

// ---------- people and items ----------
function badgeField(value) {           // the address, or the loudest badge held next to a gateway. In the lab: a badge that reported lately
  const { anchors } = S.me, wait = anchors ? "Switch the badge on. It is listed as soon as its first report comes in…" : "Hold the badge right next to a gateway…";
  const input = h("input", { value: mac(value) || "", placeholder: anchors ? "70B3D57ED0001234" : "C4:9A:01:22:3B:4F" }), near = h("div");
  let timer;
  const stop = () => { clearInterval(timer); put(near); };
  const find = guard(async () => {
    await api("POST", "/api/pair", {}); clearInterval(timer);
    put(near, h("p", { className: "hint" }, wait));
    timer = setInterval(guard(async () => {
      if (!near.isConnected) return clearInterval(timer);
      const x = await api("GET", "/api/pair");
      put(near, h("p", { className: "hint" }, x.found.length ? anchors ? "Badges that reported lately, those without an owner first." : "Loudest first. The badge you are holding should be at the top." : `${wait} ${x.left} s`),
        h("ul", { className: "plain" }, x.found.map(y => h("li", {}, h("button", { type: "button", className: "link", onclick: () => { input.value = mac(y.badge); stop(); } }, mac(y.badge)), anchors ? ` ${y.ago} s ago${y.rssi == null ? ", heard no anchor" : ""}` : ` ${Math.round(y.rssi)} dBm`, `${y.owner ? `, ${y.owner}` : ""}`))));
      if (!x.left) clearInterval(timer);
    }), 1000);
  });
  return { input, el: [anchors ? field("Badge number (DevEUI)", input, "16 letters and digits, on the badge or its box. It has to be a badge that listens and sends by LoRaWAN.") : field("Badge address", input),
    h("button", { type: "button", onclick: find }, anchors ? "Find a new badge" : "Find badge nearby"), near] };
}
async function saved(p, what, kind) {
  if (what === "delete") {
    if (!await confirmBox(`Remove ${p.name}?`, "The location history is deleted and cannot be brought back. Recorded violations stay until their own time limit.", "Remove")) return;
    await api("DELETE", `/api/staff/${p.id}`); return done(`${p.name} removed`);
  }
  if (what) await done(`${kind} saved`);
}
const send = (p, body) => api(p ? "PUT" : "POST", p ? `/api/staff/${p.id}` : "/api/staff", body);

export async function person(p, badgeFound = "") {
  const f = p || { name: "", role_id: S.cfg.roles[0]?.id, badge: badgeFound, shift_start: "09:00", shift_end: "18:00", days: "123456", notice_date: "" };
  if (!f.role_id) throw new Error("Add a role first.");
  const name = h("input", { value: f.name, maxLength: 60 }), r = pick(S.cfg.roles.map(x => [x.id, x.name]), f.role_id), badge = badgeField(f.badge);
  const a = h("input", { type: "time", value: f.shift_start }), b = h("input", { type: "time", value: f.shift_end }), notice = h("input", { type: "date", value: f.notice_date || "" });
  const days = DAYS.map((d, i) => h("input", { type: "checkbox", checked: f.days.includes(i + 1), value: i + 1 }));
  await saved(p, await form(p ? `Edit ${p.name}` : "Add staff member", [field("Name", name), field("Role", r), badge.el,
    h("div", { className: "two" }, field("Shift starts", a), field("Shift ends", b)),
    h("fieldset", {}, h("legend", {}, "Working days"), h("div", { className: "days" }, days.map((d, i) => h("label", { className: "tick" }, d, DAYS[i])))),
    field("Written notice given on", notice, "Tracking starts only after this date is filled in, and only runs during the shift.")],
    () => send(p, { name: name.value, role_id: Number(r.value), badge: badge.input.value, shift_start: a.value, shift_end: b.value, days: days.filter(d => d.checked).map(d => d.value).join(""), notice_date: notice.value }),
    "Save", p && ["Remove", "delete"]), "Staff member");
}
async function item(p) {
  if (!S.cfg.roles.length) throw new Error("Add a group first, for example Equipment.");
  const name = h("input", { value: p?.name || "", maxLength: 60, placeholder: "Service trolley" }), r = pick(S.cfg.roles.map(x => [x.id, x.name]), p?.role_id ?? S.cfg.staff.find(x => x.kind === "item")?.role_id), badge = badgeField(p?.badge);
  await saved(p, await form(p ? `Edit ${p.name}` : "Add item", [field("Name", name), field("Group", r, "Its rules are used. Make a group such as Equipment, so that items have rules of their own."), badge.el],
    () => send(p, { kind: "item", name: name.value, role_id: Number(r.value), badge: badge.input.value }), "Save", p && ["Remove", "delete"]), "Item");
}
