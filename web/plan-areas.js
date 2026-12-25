// Areas: where they are, how big they are and who may enter.
import { S, h, api, guard, field, pick, toast, confirmBox, form, zone } from "./util.js";
import { P, changed, size, sizeText } from "./bench.js";
import { Pen, Shape } from "./shape.js";
let pen, shape, draft, before, viewRole;

export function open(q = {}) {
  close();
  if (!S.cfg.roles.some(r => r.id === viewRole)) viewRole = S.cfg.roles[0]?.id;
  if (zone(q.area)) { S.plan = zone(q.area).plan_id; edit(zone(q.area)); }
}
export function close() { pen = shape = draft = null; }
const stop = () => { close(); P.show(); };

export function bar() {
  if (pen) return [h("span", {}, "Drag a rectangle. Or click every corner, then the first one again."),
    h("button", { onclick: () => pen.finish(), disabled: !pen.ready }, "Finish"), h("button", { onclick: stop }, "Cancel")];
  return [h("button", { className: "main", onclick: () => { close(); pen = new Pen({ closed: true, done: begin }); P.show(); } }, "Draw area"),
    h("button", { onclick: guard(readyMade) }, "Ready-made areas"),
    S.cfg.roles.length > 0 && h("label", {}, h("span", {}, "Show rules for"), pick(S.cfg.roles.map(r => [r.id, r.name]), viewRole, { onchange: e => { viewRole = Number(e.target.value); draw(); } })),
    [["allow", "Allowed"], ["limit", "Short visits"], ["deny", "Not allowed"]].map(([c, t]) => h("span", { className: "key" }, h("i", { className: c }), t))];
}
const ruleOf = (r, z) => S.cfg.rules.find(x => x.role_id === r && x.zone_id === z) || { mode: "allow", minutes: 3 };

export function draw() {
  const { map } = P;
  map.el.classList.toggle("draw", !!pen);
  map.drawAreas(z => (z.private ? "" : ruleOf(viewRole, z.id).mode) + (draft?.id === z.id ? " on" : ""), pen ? null : z => {
    if (draft?.id === z.id) return;
    if (draft && JSON.stringify(draft) !== before) return toast(`Save or cancel ${draft.name || "the new area"} first.`, true);
    edit(z); P.show();
  });
  map.drawGateways();
  map.top.replaceChildren(...(pen || shape)?.art(map) || []);
}

// ---------- drawing and dragging ----------
export function down(e, p) { return pen ? pen.down(p) : shape ? shape.grab(e, p) : false; }
export function move(e, p, held) {
  if (pen) pen.move(P.map, p, held); else if (held && shape) { shape.drag(P.map, p); draft.points = shape.points; } else return;
  if (draft) P.tell(sizeText(draft));
  draw();
}
export function up(e, p) {
  if (pen) { pen.up(P.map, p); if (pen) { draw(); P.bar(); } return; }
  draft.points = shape.points; P.tell(""); draw(); P.side();
}
export function key(e) {
  if (e.key === "Escape" && (pen || draft)) return stop(), true;
  if (pen && e.key === "Enter") return pen.finish(), true;
  if (pen && e.key === "Backspace") return pen.back(), draw(), P.bar(), true;
}
function start(d) { draft = d; before = JSON.stringify(d); shape = new Shape(d.points, { closed: true }); }
function begin(points) {
  pen = null;
  start({ plan_id: S.plan, name: "", points, private: false, open: false, alert: "normal", rules: Object.fromEntries(S.cfg.roles.map(r => [r.id, { mode: "deny", minutes: 3 }])) });
  before = ""; P.show(); document.querySelector(".panel input")?.focus();
}
const copy = z => ({ id: z.id, plan_id: z.plan_id, name: z.name, points: z.points.map(p => [...p]), private: !!z.private, open: !!z.open, alert: z.alert,
  rules: Object.fromEntries(S.cfg.roles.map(r => { const { mode, minutes } = ruleOf(r.id, z.id); return [r.id, { mode, minutes }]; })) });
const edit = z => start(copy(z));

// ---------- side panel ----------
export function side() {
  if (draft) return editor();
  const zs = P.map.zones();
  return [h("section", {}, h("h2", {}, "Areas"), h("ul", { className: "plain list" }, zs.map(z => h("li", {}, h("button", { onclick: () => { edit(z); P.show(); } }, h("span", {}, z.name),
      h("span", { className: "soft" }, z.private ? "Private, " : "", sizeText(z)))))),
    !zs.length && h("p", {}, "Draw the first area on the plan, or start with ready-made areas and drag them into place.")),
    zs.length > 0 && h("section", {}, h("h2", {}, "Next steps"), h("p", {}, "Rules for all roles at once are on the ", h("a", { href: "#staff" }, "Staff page"), ". How well each area is recognised is under ", h("a", { href: "#plan?mode=accuracy" }, "Accuracy"), "."))];
}

function editor() {
  const d = draft, name = h("input", { value: d.name, maxLength: 60, required: true, oninput: e => d.name = e.target.value });
  const [w, l] = size(d), resize = i => e => {
    const m = Number(e.target.value), least = Math.min(...d.points.map(p => p[i])), now = size(d)[i];
    if (!(m >= .3)) return P.side();
    d.points = d.points.map(p => p.map((v, k) => k === i ? Math.min(1, least + (v - least) * m / now) : v));
    shape = new Shape(d.points, { closed: true }); draw(); P.side();
  };
  const metres = (label, value, i) => field(label, h("input", { type: "number", min: .3, step: .1, value: value.toFixed(1), onchange: resize(i) }));
  const rules = h("fieldset", { hidden: d.private }, h("legend", {}, "Who may enter"), S.cfg.roles.map(r => {
    const u = d.rules[r.id], mins = h("span", { className: "mins", hidden: u.mode !== "limit" },
      h("input", { type: "number", min: .25, max: 480, step: "any", value: u.minutes, ariaLabel: `Minutes for ${r.name}`, onchange: e => u.minutes = Number(e.target.value) }), " min");
    return h("div", { className: "rule" }, h("span", {}, r.name), pick([["allow", "Allowed"], ["limit", "Short visits"], ["deny", "Not allowed"]], u.mode,
      { ariaLabel: `Rule for ${r.name}`, onchange: e => { u.mode = e.target.value; mins.hidden = u.mode !== "limit"; } }), mins);
  }));
  const walls = h("fieldset", { hidden: d.private }, h("legend", {}, "What is around it"),
    [[false, "Walls", "Even with a door or a hatch."], [true, "Open to other areas", "Signals cannot see an open edge, so alerts here take about half a minute and short visits are often missed."]].map(([v, t, why]) =>
      h("label", { className: "tick" }, h("input", { type: "radio", name: "walls", checked: d.open === v, onchange: () => d.open = v }), h("span", {}, t, h("small", {}, why)))));
  const alerts = h("fieldset", { hidden: d.private }, h("legend", {}, "Alerts"),
    (S.me.anchors ? [["quick", "Quick", "After 2 reports from there in a row. Expect more false alarms."], ["normal", "Normal", "After 3 reports in a row."],
      ["careful", "Careful", "After 5 reports in a row. Fewest false alarms, but short visits are missed."]] :
      [["quick", "Quick", "Within walls about 4 seconds after entry. Expect more false alarms."], ["normal", "Normal", "Within walls about 8 seconds."],
      ["careful", "Careful", "Only when there is hardly any doubt. Fewest false alarms, but some short visits are missed."]]).map(([v, t, why]) =>
      h("label", { className: "tick" }, h("input", { type: "radio", name: "alerts", checked: d.alert === v, onchange: () => d.alert = v }), h("span", {}, t, h("small", {}, why)))));
  return h("form", { onsubmit: guard(async e => {
    e.preventDefault();
    const { id, ...body } = d, old = id && copy(zone(id)), r = await api(id ? "PUT" : "POST", id ? `/api/zones/${id}` : "/api/zones", body);
    close();
    await changed("Area saved", () => id ? api("PUT", `/api/zones/${id}`, old) : api("DELETE", `/api/zones/${r.id}`));
  }) }, h("h2", {}, d.id ? "Edit area" : "New area"), h("p", { className: "soft" }, "Drag the corners to reshape it. Drag a grey dot to add a corner, double-click a corner to remove it."),
    field("Name", name), h("div", { className: "two" }, metres("Width (m)", w, 0), metres("Length (m)", l, 1)),
    h("label", { className: "tick" }, h("input", { type: "checkbox", checked: d.private, onchange: e => { d.private = e.target.checked; rules.hidden = walls.hidden = alerts.hidden = d.private; } }),
      h("span", {}, "Private area", h("small", {}, "For restrooms and changing rooms. Nobody is shown or recorded here."))),
    rules, walls, alerts,
    h("div", { className: "row" }, h("button", { className: "main" }, "Save area"), h("button", { type: "button", onclick: stop }, "Cancel"),
      d.id && h("button", { type: "button", className: "danger", onclick: guard(async () => {
        if (!await confirmBox(`Delete ${d.name}?`, "Its rules are deleted too. Past violations stay in the reports.", "Delete area")) return;
        await api("DELETE", `/api/zones/${d.id}`); close(); await changed("Area deleted");
      }) }, "Delete")));
}

async function readyMade() {
  const kinds = await api("GET", "/api/templates"), have = P.map.zones().length;
  let type = kinds[0].type;
  const about = h("p", { className: "soft" }), say = () => { const k = kinds.find(x => x.type === type); about.textContent = `Areas: ${k.areas.join(", ")}. Groups: ${k.groups.join(", ")}.`; };
  say();
  const sure = h("input", { type: "checkbox" });
  const ok = await form("Ready-made areas", [h("p", {}, "Choose the kind of site that is most like yours. You get its areas, groups and rules, and then drag the areas into place."),
    h("div", { className: "kinds" }, kinds.map(k => h("label", { className: "tick" }, h("input", { type: "radio", name: "kind", checked: k.type === type, onchange: () => { type = k.type; say(); } }), k.name))), about,
    have > 0 && h("label", { className: "tick" }, sure, h("span", {}, `Delete the ${have} areas on this plan first`, h("small", {}, "Their rules go too. This cannot be taken back.")))],
    () => api("POST", `/api/plans/${S.plan}/template`, { type, replace: sure.checked }), "Use these areas");
  if (ok) await changed("Areas added. Drag them into place.");
}
