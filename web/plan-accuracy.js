// Making it accurate and proving it: spots to teach, the forecast, and the walk test.
import { S, h, s, api, guard, pick, put, toast, dialog, confirmBox, store, table, mac, stamp, span, zone, by, word, minutes, wearable } from "./util.js";
import { P, changed, outlook, bar as gauge } from "./bench.js";
import { inside } from "./map.js";
import * as training from "./training.js";
let was;                      // what was being recorded a second ago
export function open() { was = null; }
export function bar() { return testing() ? [h("span", {}, "Walk test: always tap the area you are in.")] : [h("span", {}, "Stand on a spot, tap it here, and turn around once while it listens.")]; }
const testing = () => S.live?.test, recording = () => S.live?.recording?.kind === "spot" && S.live.recording.plan_id === S.plan ? S.live.recording : null;

const listen = () => S.live?.spot_s ?? 10;
function badge() {            // which one is worn for teaching and testing; remembered on this device
  const list = wearable(), last = store.get("badge"), chosen = list.some(p => p.badge === last) ? last : list[0]?.badge;
  return { chosen, field: h("label", {}, h("span", {}, "Badge you are wearing"), pick(list.map(p => [p.badge, `${p.name} (${mac(p.badge)})`]), chosen, { onchange: e => store.set("badge", e.target.value) }),
    h("small", {}, "Wear it the way staff wear it. If its owner is on duty, your walk shows up as theirs.")) };
}
const taught = z => S.cfg.spots.filter(t => t.zone_id === z.id);

// ---------- the plan ----------
export function draw() {
  const { map } = P, px = map.px, rec = recording(), t = testing();
  map.el.classList.toggle("draw", !t);
  map.drawAreas(z => t && t.zone === z.id ? "on" : ""); map.drawGateways();
  const dot = (x, y, cls, title, more = {}) => { const [cx, cy] = map.xy([x, y]); return s("circle", { cx, cy, r: 6.5 * px, class: `spot ${cls}`, ...more }, s("title", {}, title)); };
  map.spots.replaceChildren(...S.cfg.spots.filter(q => q.plan_id === S.plan).map(q => dot(q.x, q.y, `pick ${q.missing.length ? "part" : "full"}`, q.missing.length ? word("Teach this spot again: a gateway is new or was moved") : `Taught ${stamp(q.ts)}`, { "data-spot": q.id })));
  if (rec) {
    const [cx, cy] = map.xy([rec.x, rec.y]), r = 15 * px, round = 2 * Math.PI * r;
    map.spots.append(dot(rec.x, rec.y, "now", "Listening"), s("circle", { cx, cy, r, class: "measure", fill: "none", "stroke-dasharray": `${round * (1 - rec.left / rec.seconds)} ${round}`, transform: `rotate(-90 ${cx} ${cy})`, "stroke-width": 4 * px }));
  }
}
export function down(e) { return !e.target.dataset.spot || !testing(); }
export const up = guard(async (e, p, moved) => {
  if (moved) return;
  const { map } = P, [x, y] = map.xy(p), t = testing(), tapped = S.cfg.spots.filter(q => q.plan_id === S.plan).find(q => { const [a, b] = map.xy([q.x, q.y]); return Math.hypot(a - x, b - y) < 10 * map.px; });
  const z = map.zones().filter(q => inside(x, y, q.points.map(c => map.xy(c)))).sort((a, b) => a.points.length - b.points.length)[0];
  if (t) return z && say(z.id);
  if (tapped) return about(tapped);
  if (S.live?.recording) throw new Error("Still listening. Stay on your spot until the ring is full.");
  const { chosen } = badge();
  if (!chosen) throw new Error("Add a staff member with a badge and a written notice first. You wear that badge while teaching.");
  await api("POST", "/api/spots", { plan_id: S.plan, x: p[0], y: p[1], badge: chosen });
});
async function about(q) {
  const what = await dialog(close => [h("h2", {}, `Taught spot in ${zone(q.zone_id)?.name || "no area"}`), h("p", {}, `Taught ${stamp(q.ts)}.`,
    q.missing.length > 0 && ` Teach it again: ${q.missing.map(id => by(S.cfg.gateways, id)?.name).join(", ")} ${q.missing.length > 1 ? "are" : "is"} new or hangs somewhere else since then.`),
    h("div", { className: "row end" }, h("button", { onclick: () => close() }, "Close"), h("button", { className: "danger", onclick: () => close("remove") }, "Remove this spot"))]);
  if (what) { await api("DELETE", `/api/spots/${q.id}`); await changed("Spot removed"); }
}
export function update() {
  const rec = recording(), done = S.live.recorded, t = testing();
  training.update();
  if (was && !S.live.recording && done?.kind === "spot") {
    was = null;
    navigator.vibrate?.(done.ok ? 80 : [80, 80, 80]);
    return changed().then(() => done.ok ? toast(S.me.anchors ? `Spot taught: your badge heard ${done.gateways} ${done.gateways === 1 ? "anchor" : "anchors"}. Go to the next one.` : `Spot taught: ${done.gateways} ${done.gateways === 1 ? "gateway" : "gateways"} heard you. Go to the next one.`)
      : toast(S.me.anchors ? "No anchor was reported by that badge. Is it the right one, and does it report?" : "No gateway heard that badge. Is it the right one, and does it have power?", true));
  }
  was = rec;
  if (rec) P.tell(`Listening. Turn around ${listen() > 15 ? "slowly" : "once, slowly"}. ${rec.left} s left, ${rec.signals} signals so far.`);
  else P.tell(t ? "" : null);
  const look = JSON.stringify([!!rec, rec?.left, t?.zone, !!t]);
  if (look !== update.look) { const swap = JSON.parse(update.look || "[]")[3] !== !!t; update.look = look; draw(); if (swap) { P.bar(); P.side(); } }
  if (t) results(t);
}

// ---------- side panel ----------
export function side() {
  if (!wearable().length) return h("section", {}, h("h2", {}, "Accuracy"), h("p", {}, "Add a staff member with a badge and the date of the written notice on the ", h("a", { href: "#staff" }, "Staff page"), " first. You wear that badge while teaching and testing."));
  if (testing()) return test();
  const need = S.cfg.spots_needed, zones = P.map.zones(), have = z => Math.min(taught(z).filter(q => !q.missing.length).length, need[z.id]);
  const left = zones.reduce((n, z) => n + need[z.id] - have(z), 0), all = zones.reduce((n, z) => n + need[z.id], 0), again = S.cfg.spots.filter(q => q.plan_id === S.plan && q.missing.length).length;
  return [h("section", {}, badge().field),
    h("section", {}, h("h2", {}, "Teach the areas"), all > 0 && [gauge(1 - left / all), h("p", {}, left ? `${all - left} of ${all} spots taught. About ${minutes(left)} ${minutes(left) > 1 ? "minutes" : "minute"} left.` : "Every area is taught.")],
      again > 0 && h("p", { className: "warn" }, `${again} yellow ${again === 1 ? "spot has" : "spots have"} to be taught again, because ${word("a gateway")} is new or was moved.`),
      h("ol", { className: "steps" }, h("li", {}, "Stand where staff usually stand."), h("li", {}, "Tap that place on the plan."), h("li", {}, listen() > 15 ? `Turn around slowly until the ring is full (${listen()} seconds, so that the badge reports more than once).` : `Turn around once until the ring is full (${listen()} seconds).`), h("li", {}, "Go about 2 m on and repeat."))),
    h("section", {}, h("h2", {}, "What to expect"), outlook(z => h("span", { className: have(z) < need[z.id] ? "warn" : "" }, `${have(z)} of ${need[z.id]}`)),
      h("p", { className: "soft" }, "Worked out from the plan and the taught spots. The walk test shows how good it really is.")),
    training.section(),
    h("section", {}, h("h2", {}, "Walk test"), h("p", {}, "Walk through all areas and tap where you are. The system compares that with what it sees. The badge has to belong to somebody on duty, or to an item."),
      h("button", { className: "main", onclick: guard(async () => { await api("POST", "/api/test", { badge: badge().chosen }); }) }, "Start walk test"),
      S.cfg.tests.map(t => finished(t)))];
}
const score = rows => { const v = Object.values(rows), n = v.reduce((a, r) => a + r[0], 0); return n ? v.reduce((a, r) => a + r[1], 0) / n : null; };
const percent = x => `${Math.round(100 * x)}%`;
function rowsTable(rows) {
  return table(["Area", "Right", "#Time"], Object.entries(rows).map(([name, [n, ok, wrong]]) => {
    const [most, times] = Object.entries(wrong).sort((a, b) => b[1] - a[1])[0] || [];
    return [name, [`${percent(ok / n)}`, gauge(ok / n), most && times / n >= .05 && h("small", { className: "note" }, `${percent(times / n)} shown as ${most}`)].filter(Boolean), span(n)];
  }), "Tap the area you are in to begin.");
}
const finished = t => h("details", {}, h("summary", {}, `${stamp(t.ts)}: ${percent(score(t.result))} right`), rowsTable(t.result));
const say = guard(id => api("PUT", "/api/test", { zone_id: id }));

function test() {
  return [h("section", {}, h("h2", {}, "Where are you now?"), h("div", { className: "names", id: "whereami" }, P.map.zones().filter(z => !z.private).map(z => h("button", { "data-z": z.id, "aria-pressed": "false", onclick: () => say(z.id) }, z.name)), h("button", { "data-z": 0, "aria-pressed": "false", onclick: () => say(null) }, "Pause")),
    h("p", { id: "testsays", className: "hint" })), h("section", {}, h("h2", {}, "So far"), h("div", { id: "testrows" })),
    h("section", {}, h("div", { className: "row" }, h("button", { className: "main", onclick: guard(async () => { await api("DELETE", "/api/test?keep=1"); await changed("Walk test saved"); }) }, "Finish and save"),
      h("button", { onclick: guard(async () => { if (await confirmBox("Throw this test away?", "Its result is not saved.", "Throw away")) { await api("DELETE", "/api/test"); await changed(); } }) }, "Stop without saving")))];
}
function results(t) {
  const rows = document.getElementById("testrows"), says = document.getElementById("testsays");
  if (!rows) return;
  const paused = !t.zone && Object.keys(t.rows).length > 0;
  for (const b of document.querySelectorAll("#whereami button")) { const on = Number(b.dataset.z) === (t.zone || (paused ? 0 : null)); b.className = on ? "main" : ""; b.setAttribute("aria-pressed", String(on)); }
  says.textContent = paused ? "Paused. Tap your area to go on. Pause also when you go into a private area: nobody is followed there." : !t.zone ? "Tap it here or on the plan, and again each time you go into another area." : t.walking ? `Starts counting in ${t.walking} s.` : `The system shows you in: ${zone(t.shown)?.name || "no area yet"}.`;
  const total = score(t.rows);
  put(rows, total != null && h("p", { className: "figure" }, `${percent(total)} right`), rowsTable(t.rows));
}
