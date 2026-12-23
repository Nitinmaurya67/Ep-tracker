import { S, put, h, s, api, reload, guard, field, pick, toast, dialog, confirmBox, zone, span, mac, planPicker } from "./util.js";
import { PlanMap } from "./map.js";
let main, map, panel, bar, sel, draft, sketch, viewRole, check, drag, teachWas;

export function render(m) {
  main = m; sel = draft = sketch = drag = null;
  viewRole ??= S.cfg.roles[0]?.id;
  if (!S.cfg.roles.some(r => r.id === viewRole)) viewRole = S.cfg.roles[0]?.id;
  build();
}
export function leave() { map?.watch.disconnect(); removeEventListener("keydown", keys); }
export function update() {
  const t = S.live?.teach;
  if (teachWas && !t) { teachWas = null; again("Area taught"); return; }
  if (t) { teachWas = t; const el = document.getElementById("teaching"); if (el) el.textContent = teachText(t); else if (!draft && !sketch) list(); }
}
const teachText = t => `Teaching ${zone(t.zone_id)?.name}: keep walking, ${span(t.left)} left. ${t.count} samples so far.`;

async function again(text) { await reload(); if (sel) sel = zone(sel.id)?.id ? zone(sel.id) : null; draft = sel ? copy(sel) : null; build(); if (text) toast(text); }

function build() {
  leave(); addEventListener("keydown", keys);
  map = new PlanMap({ onresize: draw });
  map.svg.classList.add("edit");
  map.svg.addEventListener("pointerdown", down); map.svg.addEventListener("pointermove", move);
  map.svg.addEventListener("pointerup", up); map.svg.addEventListener("pointercancel", () => drag = null);
  bar = h("div", { className: "bar" }); panel = h("div", { className: "panel" });
  put(main, h("div", { className: "split" }, h("div", { className: "sheet" }, bar, map.svg), panel));
  draw(); side();
}
const side = () => { tools(); draft ? editor() : list(); };

function tools() {
  if (sketch) return put(bar, h("span", {}, "Drag to draw a rectangle, or click each corner. Click the first corner to finish."),
    h("button", { onclick: finish, disabled: sketch.length < 3 }, "Finish"), h("button", { onclick: () => { sketch = null; draw(); side(); } }, "Cancel"));
  put(bar, ...[planPicker(() => { sel = draft = null; build(); }),
    h("button", { className: "main", onclick: () => { sketch = []; sel = draft = null; draw(); side(); } }, "Draw area"),
    h("button", { onclick: guard(addGateway) }, "Add gateway"),
    h("label", {}, h("span", {}, "Show rules for"), pick(S.cfg.roles.map(r => [r.id, r.name]), viewRole, { onchange: e => { viewRole = Number(e.target.value); draw(); } })),
    ...[["allow", "Allowed"], ["limit", "Short visits"], ["deny", "Not allowed"]].map(([c, t]) => h("span", { className: "key" }, h("i", { className: c }), t))].filter(Boolean));
}
const ruleOf = (r, z) => S.cfg.rules.find(x => x.role_id === r && x.zone_id === z) || { mode: "allow", minutes: 3 };

function draw() {
  if (!map.svg.isConnected) return;
  map.svg.classList.toggle("draw", !!sketch);
  map.drawAreas(z => (z.private ? "" : ruleOf(viewRole, z.id).mode) + (sel?.id === z.id ? " on" : ""), sketch ? null : z => { if (!map.moved) open(z); });
  map.drawGateways(g => S.live?.gateways.find(x => x.id === g.id)?.online ?? true, g => ({ class: "gwicon move", "data-gw": g.id }));
  const r = 7 * map.px, top = [];
  if (sketch?.length) {
    top.push(s("polygon", { points: map.path(sketch), class: "sketch" }));
    sketch.forEach((p, i) => { const [x, y] = map.xy(p); top.push(s("circle", { cx: x, cy: y, r, class: i ? "handle" : "handle first" })); });
  }
  if (draft) {
    top.push(s("polygon", { points: map.path(draft.points), class: "sketch", "data-body": 1 }));
    draft.points.forEach((p, i) => {
      const q = draft.points[(i + 1) % draft.points.length], [mx, my] = map.xy([(p[0] + q[0]) / 2, (p[1] + q[1]) / 2]), [x, y] = map.xy(p);
      top.push(s("circle", { cx: mx, cy: my, r: r * .8, class: "handle mid", "data-mid": i }), s("circle", { cx: x, cy: y, r, class: "handle", "data-i": i }));
    });
  }
  put(map.top, ...top);
}

// ---------- drawing and dragging ----------
function down(e) {
  map.moved = false;
  const p = map.at(e), d = e.target.dataset, gw = e.target.closest("[data-gw]")?.dataset.gw;
  if (sketch) drag = { kind: "sketch", from: p, before: sketch };
  else if (gw) drag = { kind: "gw", g: S.cfg.gateways.find(g => g.id === gw) };
  else if (draft && d.mid) { const i = Number(d.mid) + 1; draft.points.splice(i, 0, p); drag = { kind: "corner", i }; }
  else if (draft && d.i) drag = { kind: "corner", i: Number(d.i) };
  else if (draft && d.body) drag = { kind: "body", from: p, points: draft.points.map(q => [...q]) };
  else return;
  drag.x = e.clientX; drag.y = e.clientY;
  map.svg.setPointerCapture(e.pointerId); e.preventDefault();
}
function move(e) {
  if (!drag) return;
  if (!map.moved && Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6) return;
  map.moved = true;
  const p = map.at(e);
  if (drag.kind === "sketch") { if (!drag.before.length) { const [a, b] = drag.from; sketch = [[a, b], [p[0], b], p, [a, p[1]]]; } }
  else if (drag.kind === "gw") [drag.g.x, drag.g.y] = p;
  else if (drag.kind === "corner") draft.points[drag.i] = p;
  else {
    const xs = drag.points.map(q => q[0]), ys = drag.points.map(q => q[1]);
    const dx = Math.max(-Math.min(...xs), Math.min(1 - Math.max(...xs), p[0] - drag.from[0]));
    const dy = Math.max(-Math.min(...ys), Math.min(1 - Math.max(...ys), p[1] - drag.from[1]));
    draft.points = drag.points.map(q => [q[0] + dx, q[1] + dy]);
  }
  draw();
}
function up(e) {
  const d = drag; drag = null;
  if (!d) return;
  if (d.kind === "sketch") {
    if (map.moved && !d.before.length) return finish();
    const p = map.at(e), [a, b] = sketch.length ? map.xy(sketch[0]) : [], [x, y] = map.xy(p);
    if (sketch.length >= 3 && Math.hypot(a - x, b - y) < 14 * map.px) return finish();
    sketch.push(p); draw(); tools();
  } else if (d.kind === "gw" && map.moved) guard(async () => {
    if (S.cfg.taught.includes(d.g.plan_id) && !await confirmBox(`Move ${d.g.name}?`, "Areas on this plan were taught with the gateway in its old place. After moving it you will need to teach them again.", "Move gateway")) return again();
    await saveGateway(d.g); await again("Gateway moved");
  })();
  else draw();
}
function keys(e) {
  if (document.querySelector("dialog[open]")) return;
  if (e.key === "Escape" && (sketch || draft)) { sketch = draft = sel = null; draw(); side(); }
  if (e.key === "Enter" && sketch?.length >= 3) finish();
}
function finish() {
  const points = sketch; sketch = null; sel = null;
  draft = { plan_id: S.plan, name: "", points, private: 0, alert_after: 2,
    rules: Object.fromEntries(S.cfg.roles.map(r => [r.id, { mode: "deny", minutes: 3 }])) };
  draw(); side(); panel.querySelector("input")?.focus();
}
const copy = z => ({ ...z, points: z.points.map(p => [...p]), rules: Object.fromEntries(S.cfg.roles.map(r => [r.id, { ...ruleOf(r.id, z.id) }])) });
function open(z) { sel = z; draft = copy(z); draw(); side(); }

// ---------- side panel ----------
function state(z) {
  const n = S.cfg.samples[z.id];
  return !n ? h("span", { className: "warn" }, "Not taught") : S.cfg.stale.includes(z.id) ? h("span", { className: "warn" }, "Teach again")
    : check?.[z.id] ? h("span", { className: check[z.id].correct < .95 ? "warn" : "soft" }, `${Math.round(check[z.id].correct * 100)}% recognised`) : h("span", { className: "soft" }, "Taught");
}
function list() {
  const zs = map.zones(), left = zs.filter(z => !S.cfg.samples[z.id]).length, t = S.live?.teach;
  put(panel, 
    t ? h("section", {}, h("p", { id: "teaching", className: "warn" }, teachText(t)),
      h("button", { onclick: guard(async () => { teachWas = null; await api("DELETE", "/api/teach"); again("Teaching stopped"); }) }, "Stop teaching")) : "",
    h("section", {}, h("h2", {}, "Areas"), h("ul", { className: "plain areas" }, zs.map(z => h("li", {}, h("button", { onclick: () => open(z) }, z.name, state(z))))),
      !zs.length && h("p", { className: "soft" }, "Draw the first area on the plan.")),
    h("section", {}, h("h2", {}, "How areas are recognised"),
      h("p", {}, left && S.cfg.taught.includes(S.plan) ? h("span", { className: "warn" }, `Not detected until you teach them: ${zs.filter(z => !S.cfg.samples[z.id]).map(z => z.name).join(", ")}. Until then, people there are shown in the area around it.`)
        : left ? `Until the areas on this plan are taught, the system uses the loudest gateway. That is less accurate, and an area without its own gateway cannot be detected. ${left} left to teach.`
        : "Every area is taught, so signals are matched against your own walk-through."),
      S.cfg.taught.includes(S.plan) && h("button", { onclick: guard(async e => { e.target.disabled = true; check = await api("GET", "/api/check"); results(); list(); }) }, "Check accuracy")));
}
const results = () => dialog(close => [h("h2", {}, "Recognised correctly"),
  h("ul", { className: "plain people" }, map.zones().map(z => { const c = check[z.id]; return c && h("li", {}, z.name,
    h("span", { className: c.correct < .95 ? "warn" : "soft" }, `${Math.round(c.correct * 100)}%`, c.confused_with ? `, mixed up with ${c.confused_with}` : "")); })),
  h("p", { className: "soft" }, "Measured on your teaching walks, so daily results may be a little lower. Below 95%, teach the area again or place a gateway in the middle of it."),
  h("div", { className: "row end" }, h("button", { onclick: () => close() }, "Close"))]);

function editor() {
  const d = draft, name = h("input", { value: d.name, maxLength: 60, required: true, oninput: e => d.name = e.target.value });
  const rules = h("fieldset", { hidden: !!d.private }, h("legend", {}, "Who may enter"), S.cfg.roles.map(r => {
    const u = d.rules[r.id], mins = h("span", { className: "mins", hidden: u.mode !== "limit" },
      h("input", { type: "number", min: .25, max: 480, step: "any", value: u.minutes, ariaLabel: `Minutes for ${r.name}`, onchange: e => u.minutes = Number(e.target.value) }), " min");
    return h("div", { className: "rule" }, h("span", {}, r.name), pick([["allow", "Allowed"], ["limit", "Short visits"], ["deny", "Not allowed"]], u.mode,
      { ariaLabel: `Rule for ${r.name}`, onchange: e => { u.mode = e.target.value; mins.hidden = u.mode !== "limit"; } }), mins);
  }));
  const walls = h("fieldset", { hidden: !!d.private }, h("legend", {}, "What is around it"),
    [[2, "Walls: alert after about 4 seconds"], [15, "Open to other areas: alert after about 18 seconds"]].map(([v, t]) =>
      h("label", { className: "tick" }, h("input", { type: "radio", name: "walls", checked: (d.alert_after >= 10) === (v >= 10), onchange: () => d.alert_after = v }), t)),
    h("small", { className: "hint" }, "Signals cannot tell which side of an open boundary someone is on. The longer check avoids false alarms."));
  put(panel, h("form", { onsubmit: guard(async e => {
    e.preventDefault();
    const body = { ...d, private: !!d.private };
    const r = await api(sel ? "PUT" : "POST", sel ? `/api/zones/${sel.id}` : "/api/zones", body);
    sel = draft = null; await again("Area saved");
  }) }, h("h2", {}, sel ? "Edit area" : "New area"), h("p", { className: "soft" }, "Drag the corners to reshape it. Drag a grey dot to add a corner."),
    field("Name", name),
    h("label", { className: "tick" }, h("input", { type: "checkbox", checked: !!d.private, onchange: e => { d.private = e.target.checked; rules.hidden = walls.hidden = d.private; } }),
      h("span", {}, "Private area", h("small", {}, "For restrooms and changing rooms. Nobody is shown or recorded here."))),
    rules, walls,
    h("div", { className: "row" }, h("button", { className: "main" }, "Save area"),
      h("button", { type: "button", onclick: () => { sel = draft = null; draw(); side(); } }, "Cancel"),
      sel && h("button", { type: "button", onclick: guard(() => teach(sel)) }, "Teach this area"),
      sel && h("button", { type: "button", className: "danger", onclick: guard(async () => {
        if (!await confirmBox(`Delete ${sel.name}?`, "Its rules and teaching are deleted. Past violations stay in the reports.", "Delete area")) return;
        await api("DELETE", `/api/zones/${sel.id}`); sel = draft = null; await again("Area deleted");
      }) }, "Delete"))));
}

async function teach(z) {
  const have = S.cfg.staff.filter(x => x.badge);
  if (!have.length) throw new Error("Add a staff member with a badge first. You carry that badge while teaching.");
  const who = pick(have.map(x => [x.badge, `${x.name} (${mac(x.badge)})`]));
  const go = await dialog(close => [h("h2", {}, `Teach ${z.name}`),
    h("p", {}, `Wear a badge the way staff wear it and walk slowly through all of ${z.name} for ${span(S.cfg.teach_seconds[z.id])}. Go into the corners, turn around, and stay inside the area.`),
    field("Badge you will wear", who, "Ask its owner to hand it over. Their location is still recorded if they are on duty."),
    h("div", { className: "row end" }, h("button", { onclick: () => close() }, "Cancel"), h("button", { className: "main", onclick: () => close(true) }, "Start walking"))]);
  if (!go) return;
  await api("POST", "/api/teach", { zone_id: z.id, badge: who.value });
  check = null; sel = draft = null; draw(); side(); toast("Teaching started");
  panel.scrollIntoView();       // on a phone, so that the time left can be seen while walking
}

const saveGateway = g => api("PUT", `/api/gateways/${g.id}`, { plan_id: g.plan_id, name: g.name, x: g.x, y: g.y });
async function addGateway() {
  const heard = S.live?.new_gateways || [];
  const id = h("input", { value: mac(heard[0]) || "", placeholder: "A1:B2:C3:D4:E5:F6" }), name = h("input", { maxLength: 60, placeholder: "Kitchen" });
  const ok = await dialog(close => [h("h2", {}, "Add gateway"),
    heard.length ? h("p", {}, `Sending data but not placed yet: ${heard.map(mac).join(", ")}`) : h("p", { className: "soft" }, "The MAC address is printed on the back of the gateway."),
    field("MAC address", id), field("Name", name),
    h("div", { className: "row end" }, h("button", { onclick: () => close() }, "Cancel"), h("button", { className: "main", onclick: () => close(true) }, "Add gateway"))]);
  if (!ok) return;
  const key = id.value.trim().toLowerCase().replace(/[^a-z0-9_]/g, "");
  if (!/^[0-9a-f]{12}$/.test(key)) throw new Error("A gateway address has 12 letters and digits, like A1:B2:C3:D4:E5:F6.");
  if (S.cfg.gateways.some(g => g.id === key)) throw new Error("That gateway is already on a plan.");
  await saveGateway({ id: key, plan_id: S.plan, name: name.value, x: .5, y: .5 });
  await again("Gateway added in the middle of the plan. Drag it to its place.");
}
