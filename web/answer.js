// Answering alerts: the same on the Live page and in Reports.
import { h, api, reload, dialog, field, guard, toast, clock, stamp, span } from "./util.js";

export const ANSWERS = { genuine: "Violation", permitted: "I allowed it", "false alarm": "False alarm" };
const DONE = { genuine: "Marked as a violation.", permitted: "Marked as allowed.", "false alarm": "Marked as a false alarm." };

// Record one answer for all of these alerts, then offer to take it back or explain it.
export async function answer(a, ids, outcome, minutes) {
  const { until, often } = await api("POST", "/api/answer", { ids, outcome, ...(minutes && { allow_minutes: minutes }) });
  const next = often?.alert === "quick" ? "normal" : "careful";
  toast(until ? `${a.staff_name} may be in ${a.zone_name} until ${clock(until)}.` : DONE[outcome] + (often ? ` ${often.name} had ${often.n} in 7 days.` : ""), false,
    ...often ? [["Be surer before alerting there", guard(async () => { await api("PUT", `/api/zones/${often.id}/alert`, { alert: next }); await reload(); toast(`Alerts in ${often.name} are now set to ${next}.`); })]] : [],
    ["Undo", guard(async () => { await api("POST", "/api/answer", { ids, outcome: "" }); toast("Answer taken back"); })],
    ["Add note", guard(async () => { if (await answerBox({ ...a, outcome }, ids)) toast("Note saved"); })]);
}

// The full form, for changing an answer or adding a note. Resolves to true once saved.
export function answerBox(a, ids = [a.id]) {
  let outcome = a.outcome;
  const note = h("textarea", { rows: 3, maxLength: 500, value: a.note || "" }), err = h("p", { className: "bad", role: "alert" });
  return dialog(close => h("form", { onsubmit: async e => {
    e.preventDefault();
    if (!outcome) { err.textContent = "Choose what happened."; return; }
    try { await api("POST", "/api/answer", { ids, outcome, note: note.value }); close(true); } catch (x) { err.textContent = x.message; }
  } }, h("h2", {}, `${a.staff_name} in ${a.zone_name}`),
    h("p", {}, `${a.role_name}. ${a.reason}. ${ids.length > 1 ? `${ids.length} times, the last on` : "Entered"} ${stamp(a.started)}, stayed ${span((a.ended || a.last_seen) - a.started)}.`),
    a.ack_by && h("p", { className: "soft" }, `Answered by ${a.ack_by}, ${stamp(a.ack_at)}.`),
    h("fieldset", {}, h("legend", {}, "What happened?"), Object.entries(ANSWERS).map(([k, t]) =>
      h("label", { className: "tick" }, h("input", { type: "radio", name: "outcome", checked: outcome === k, onchange: () => outcome = k }), t))),
    field("Note (optional)", note), err,
    h("p", {}, h("a", { href: `#history?at=${Math.round(a.alerted)}`, onclick: () => close() }, "See where everyone was at that moment")),
    h("div", { className: "row end" }, h("button", { type: "button", onclick: () => close() }, "Cancel"), h("button", { className: "main" }, "Save answer"))));
}
