// Reports for a day or a range of days, and the kinds of report there are.
import { S, AT, put, h, api, guard, iso, stamp, clock, span, table, toast } from "./util.js";
import { answerBox } from "./answer.js";
const back = n => { const d = new Date(); d.setDate(d.getDate() - n); return iso(d); };
let from = back(0), to = back(0), body;
export const tabs = on => h("nav", { className: "tabs noprint", ariaLabel: "Kinds of report" }, [["#reports", "Summary"], ["#history", "Movement history"]].map(([href, t]) =>
  h("a", { href, "aria-current": href === on ? "page" : null }, t)));

export async function render(main) {
  const a = h("input", { type: "date", value: from, ariaLabel: "From" }), b = h("input", { type: "date", value: to, ariaLabel: "To" });
  const go = guard(async () => { from = a.value; to = b.value; await load(); });
  const set = (x, y) => () => { a.value = x; b.value = y; go(); };
  body = h("div");
  main.append(h("div", { className: "page" }, h("h1", {}, "Reports"), tabs("#reports"),
    h("div", { className: "row noprint" }, h("button", { onclick: set(back(0), back(0)) }, "Today"), h("button", { onclick: set(back(1), back(1)) }, "Yesterday"), h("button", { onclick: set(back(6), back(0)) }, "Last 7 days"),
      a, "to", b, h("button", { onclick: go }, "Show"), h("button", { onclick: () => print() }, "Print")), body));
  await load();
}
async function load() {
  const r = await api("GET", `/api/report?from=${from}&to=${to}`), m = r.summary;
  const csv = k => h("a", { className: "button noprint", href: `${AT}/api/report/${k}.csv?from=${from}&to=${to}` }, "Download for Excel");
  const zones = [...new Set(r.time.map(t => t.zone_name))].sort(), people = {};
  for (const t of r.time) (people[t.staff_id] ??= { name: t.name, role: t.role })[t.zone_name] = t.seconds;
  const most = Math.max(1, ...r.time.map(t => t.seconds)), spent = t => t && [span(t), h("span", { className: "gauge" }, h("i", { style: { width: `${100 * t / most}%` } }))];
  const change = v => h("button", { className: "link", ariaLabel: `${v.ack_at ? "Change" : "Answer"}: ${v.staff_name} in ${v.zone_name}, ${stamp(v.started)}`,
    onclick: guard(async () => { if (await answerBox(v)) { await load(); toast("Answer saved"); } }) }, v.ack_at ? "Change" : "Answer");
  const outcome = v => [v.ack_at ? { genuine: "Violation", permitted: "Was allowed" }[v.outcome] || "False alarm" : h("span", { className: "warn" }, "Not checked"), v.note && h("small", { className: "note" }, v.note)];
  const section = (title, k, t) => h("section", {}, h("div", { className: "head" }, h("h2", {}, title), k && csv(k)), t);
  put(body, h("p", { className: "sum" }, `${m.violations} ${m.violations === 1 ? "violation" : "violations"}, ${m.waiting} not checked yet.`,
      m.alert_seconds != null && ` Alerts typically came ${span(m.alert_seconds)} after entry.`,
      m.false_per_staff_week != null && ` Marked as false alarms: ${m.false_alarms}, or ${m.false_per_staff_week.toFixed(1)} per person per week (target: below 1).`),
    section("Violations", "violations", table(["Entered", "Name", "Area", "#Stayed", "Outcome", "~Reason", "~Role", "~Checked by", ""], r.violations.map(v => [stamp(v.started), v.staff_name, v.zone_name,
      span((v.ended || v.last_seen) - v.started) + (v.ended ? "" : ", still there"), outcome(v), v.reason, v.role_name, v.ack_by ? `${v.ack_by}, ${stamp(v.ack_at)}` : "", change(v)]), "No violations in these dates.")),
    section("Time in each area", "time", table(["Name", "Role", ...zones.map(z => "#" + z)], Object.values(people).map(p => [p.name, p.role, ...zones.map(z => spent(p[z]) || "")]), "No time recorded in these dates.")),
    h("section", { className: "noprint" }, h("div", { className: "head" }, h("h2", {}, "Every movement"), csv("movements")), h("p", { className: "soft" }, "One line for every stay in an area, with its start and end. To see them on the plan, open ", h("a", { href: "#history" }, "Movement history"), ".")),
    section("Attendance", "attendance", table(["Day", "Name", "Role", "First seen", "Last seen"], r.attendance.map(x => [x.workday, x.name, x.role, clock(x.first_seen), clock(x.last_seen)]), "Nobody was seen in these dates.")),
    section("Device problems", null, table(["Started", "Device", "Problem", "Fixed", "#Lasted"], r.health.map(x => [stamp(x.started), x.label, x.kind[0].toUpperCase() + x.kind.slice(1), x.ended ? stamp(x.ended) : h("span", { className: "bad" }, "Not yet"), x.ended ? span(x.ended - x.started) : ""]), "No device problems in these dates.")),
    h("p", { className: "soft" }, `Location history is deleted after ${S.cfg.settings.keep_location_days} days, violations after ${S.cfg.settings.keep_violation_days} days. Time in private areas is never recorded.`));
}
