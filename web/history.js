// Movement history: who was where at one moment, or one person's or one area's day.
import { S, put, h, api, guard, zone, areaName, dot, iso, clock, span, table, dialog, planPicker } from "./util.js";
import { PlanMap } from "./map.js";
import { tabs } from "./reports.js";
const SIDE_TRIP = 20, BRIEF = 60;       // seconds. Why these: "Movement history" in README.md
let q, day, at, data, got = 0, stays, folded, everything = false, map, box, controls;

export async function render(main, query) {
  q = Object.fromEntries(new URLSearchParams(query)); map = null;
  day = q.at ? iso(new Date(q.at * 1000)) : q.day || iso();
  at = Number(q.at) || null;
  controls = h("div", { className: "row noprint" }); box = h("div");
  put(main, h("div", { className: "page" }, h("h1", {}, "Reports"), tabs("#history"), controls, box));
  await load(); choose(); paint();
}
export function leave() { map?.watch.disconnect(); }

async function load() {
  if (data?.day !== day || Date.now() - got > 60000) { data = { day, ...await api("GET", `/api/history?day=${day}`) }; got = Date.now(); }
  prepare();
}
// Attach alerts to stays, then fold in trips of a few seconds that came straight back: most are misread signals.
function prepare() {
  const people = {}; stays = []; folded = [];
  for (const [who, area, name, start, end] of data.visits) {
    if (!personOf(who)) continue;           // removed a moment ago
    const alerts = data.violations.filter(v => v.staff_id === who && v.zone_id === area && v.started < end + 1 && v.ended > start - 1);
    (people[who] ??= []).push({ who, area, name, start, end, alerts });
  }
  for (const list of Object.values(people)) {
    const out = [];
    for (const v of list) {
      const trip = out.at(-1), home = out.at(-2);
      if (!everything && home?.area === v.area && !trip.alerts.length && trip.end - trip.start < SIDE_TRIP && trip.start - home.end < 5 && v.start - trip.end < 5) {
        folded.push(out.pop());
        home.end = v.end; home.alerts = [...new Set([...home.alerts, ...v.alerts])];
      } else out.push(v);
    }
    stays.push(...out);
  }
  stays.sort((a, b) => a.start - b.start);
}

// ---------- choosing what to see ----------
const link = o => "#history?" + new URLSearchParams(o);
const personOf = id => S.cfg.staff.find(p => p.id === Number(id));
function choose() {
  const show = h("select", { ariaLabel: "Show", onchange: guard(async e => {
    const [kind, id] = e.target.value.split(" "); q = id ? { [kind]: id } : {}; await go(day);
  }) }, h("option", { value: "", selected: !q.who && !q.area }, "Everyone at one moment"),
    h("optgroup", { label: "One person's or item's day" }, S.cfg.staff.map(p => h("option", { value: `who ${p.id}`, selected: q.who === String(p.id) }, p.name))),
    h("optgroup", { label: "One area's day" }, S.cfg.zones.filter(z => !z.private).map(z => h("option", { value: `area ${z.id}`, selected: q.area === String(z.id) }, areaName(z)))));
  const date = h("input", { type: "date", value: day, max: iso(), ariaLabel: "Date", onchange: guard(async () => { if (date.value) await go(date.value); }) });
  put(controls, show, date, h("button", { onclick: () => print() }, "Print"));
}
async function go(to) {
  if (at && to !== day) at = new Date(`${to}T${hm(at)}`).getTime() / 1000;     // same time on the other day
  day = to; await load(); window.history.pushState(null, "", here()); paint();
}
const hm = t => new Date(t * 1000).toTimeString().slice(0, 5);
const here = () => link(q.who || q.area ? { ...q, day } : { at: Math.round(at || latest()) });
const remember = () => window.history.replaceState(null, "", here());
const latest = () => stays.length ? Math.max(...stays.map(v => v.end)) - 2 : data.from + 12 * 3600;

function paint() {
  leave(); map = null;
  const gone = (data.now - data.to) / 86400 > S.cfg.settings.keep_location_days;
  const off = data.health.filter(x => x.kind === "tracking off");
  const hidden = folded.filter(v => q.who ? v.who === Number(q.who) : !q.area || v.area === Number(q.area)).length;
  if (q.who || q.area) put(box, q.who ? personDay(off) : areaDay(off));
  else moment();
  box.append(h("div", { className: "row noprint" }, h("label", { className: "tick" }, h("input", { type: "checkbox", checked: everything,
    onchange: e => { everything = e.target.checked; prepare(); paint(); } }), h("span", {}, "Show trips under 20 seconds that came straight back",
    h("small", {}, `Most are misread signals.${hidden ? ` ${hidden} left out here.` : ""}`)))),
    h("p", { className: "soft" }, `Anyone not listed was in a private area, off duty, or their badge was not heard. ${gone ? `Records from this date have been deleted, because location history is kept for ${S.cfg.settings.keep_location_days} days.`
      : `Records are kept for ${S.cfg.settings.keep_location_days} days.`}`));
}

// ---------- everyone at one moment ----------
function moment() {
  at ??= latest();
  const end = Math.min(data.to, data.now), seen = stays.length ? [stays[0].start, Math.max(...stays.map(v => v.end))] : [data.from, end];
  const lo = Math.max(data.from, Math.min(at, seen[0]) - 300), hi = Math.min(end, Math.max(at, seen[1]) + 60);
  map = new PlanMap({ crop: true, onresize: draw });
  const time = h("input", { type: "time", ariaLabel: "Time", onchange: () => { if (time.value) set(new Date(`${day}T${time.value}`).getTime() / 1000); } });
  const slide = h("input", { type: "range", min: Math.round(lo), max: Math.round(hi), step: 10, ariaLabel: "Time of day",
    oninput: () => { at = Number(slide.value); draw(); }, onchange: remember });
  const set = t => { at = Math.min(hi, Math.max(lo, t)); draw(); remember(); };
  const list = h("section");
  put(box, h("div", { className: "board" },
    h("div", { className: "sheet" }, h("div", { className: "bar" }, planPicker(paint), time,
      h("button", { ariaLabel: "1 minute earlier", onclick: () => set(at - 60) }, "−1 min"), h("button", { ariaLabel: "1 minute later", onclick: () => set(at + 60) }, "+1 min"),
      h("div", { className: "slide" }, h("span", { className: "soft" }, clock(lo)), slide, h("span", { className: "soft" }, clock(hi)))), map.el),
    h("div", { className: "panel" }, list)));

  function draw() {
    if (!map?.el.isConnected) return;
    time.value = hm(at); slide.value = at; slide.setAttribute("aria-valuetext", clock(at, true));
    const now = stays.filter(v => v.start <= at && at < v.end), bad = v => v.alerts.some(a => a.started <= at && at < a.ended);
    const people = now.map(v => ({ id: v.who, name: personOf(v.who).name, role_id: personOf(v.who).role_id, kind: personOf(v.who).kind, zone_id: v.area, violation: bad(v) }));
    const alarm = new Set(people.filter(p => p.violation).map(p => p.zone_id));
    map.drawAreas(z => alarm.has(z.id) ? "alarm" : "", z => { if (!z.private) location.hash = link({ area: z.id, day }); });
    map.drawPeople(people, id => location.hash = link({ who: id, day }), (z, who) => dialog(close => [h("h2", {}, `${who.length} people in ${areaName(z)}`),
      h("div", { className: "names" }, who.map(p => h("a", { className: `button ${p.violation ? "danger" : ""}`, href: link({ who: p.id, day }), onclick: () => close() }, dot(p.role_id, p.kind), p.name))),
      h("div", { className: "row end" }, h("button", { onclick: () => close() }, "Close"))]));
    const groups = {};
    for (const v of now) (groups[v.area] ??= []).push(v);
    const trouble = data.health.filter(x => x.started <= at && (!x.ended || at < x.ended));
    const off = trouble.find(x => x.kind === "tracking off"), names = kind => trouble.filter(x => x.kind === kind).map(x => x.label).join(", ");
    const silent = names("gateway offline"), lost = names("badge not seen");
    put(list, h("h2", {}, `${new Date(at * 1000).toLocaleDateString([], { day: "numeric", month: "short" })}, ${clock(at, true)}`),
      off && h("p", { className: "bad" }, `Tracking was off from ${clock(off.started)} to ${clock(off.ended)}, so nothing was recorded.`),
      silent && h("p", { className: "warn" }, `Gateway offline at this time: ${silent}. ${S.me.anchors ? "Without it no report comes through, so everybody may be missing." : "People near it may be missing or shown in the next area."}`),
      lost && h("p", { className: "warn" }, `Badge not heard at this time: ${lost}.`),
      !now.length && !off && h("p", { className: "soft" }, "Nobody was recorded at this time."),
      Object.entries(groups).map(([id, who]) => h("section", { className: "in" }, h("h3", {}, zone(id) ? h("a", { href: link({ area: id, day }) }, areaName(zone(id))) : who[0].name, " ", h("b", {}, who.length)),
        h("ul", { className: "plain people" }, who.map(v => h("li", {}, h("span", {}, dot(personOf(v.who).role_id, personOf(v.who).kind), h("a", { href: link({ who: v.who, day }) }, personOf(v.who).name)),
          h("span", { className: bad(v) ? "bad" : "soft" }, `${clock(v.start)} to ${ongoing(v) ? "now" : clock(v.end)}`)))))));
  }
  draw();
}

// ---------- one person's or one area's day ----------
const OUTCOME = { genuine: "violation", permitted: "was allowed", "false alarm": "false alarm" };
const ongoing = v => data.now - v.end < 15;
const remark = v => v.alerts.length ? h("span", { className: v.alerts.some(a => !a.outcome || a.outcome === "genuine") ? "bad" : "" },
  `Alert: ${[...new Set(v.alerts.map(a => OUTCOME[a.outcome] || "not checked"))].join(", ")}`) : ongoing(v) ? "Still there" : v.end - v.start < BRIEF ? "Brief, less certain" : "";
const jump = t => h("a", { href: link({ at: t }), ariaLabel: `Where everyone was at ${clock(t, true)}` }, clock(t, true));
const title = name => h("h2", {}, `${name}, ${new Date(data.from * 1000).toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" })}`);

function rows(list, gaps, cells) {      // stays, and times without tracking, in order
  const all = [...list.map(v => [v.start, v]), ...gaps.map(x => [x.started, null, x])].sort((a, b) => a[0] - b[0]);
  return all.map(([from, v, x]) => {
    const end = v ? v.end : x.ended || data.now, still = v ? ongoing(v) : !x.ended;
    const r = cells(v, x && h("span", { className: "bad" }, x.kind === "tracking off" ? "Tracking was off" : "Badge not heard"),
      jump(from), still ? "Now" : clock(end, true), span(end - from), v ? remark(v) : "");
    r.soft = v && !v.alerts.length && !still && end - from < BRIEF;
    return r;
  });
}
function personDay(off) {
  const p = personOf(q.who);
  if (!p) return h("p", { className: "soft" }, "This person has been removed, and their location history with them.");
  return [title(p.name), table(["From", "~To", "Area", "#Stayed", "Remark"], rows(stays.filter(v => v.who === p.id),
    [...off, ...data.health.filter(x => x.kind === "badge not seen" && Number(x.ref) === p.id)], (v, gap, from, to, stayed, note) =>
    [from, to, gap || v.name, stayed, note]), `Nothing was recorded for ${p.name} on this date.`)];
}
function areaDay(off) {
  const z = zone(q.area);
  if (!z || z.private) return h("p", { className: "soft" }, "This area has been deleted or made private.");
  return [title(areaName(z)), table(["Name", "From", "~To", "#Stayed", "Remark"], rows(stays.filter(v => v.area === z.id), off, (v, gap, from, to, stayed, note) =>
    [gap || h("a", { href: link({ who: v.who, day }) }, personOf(v.who).name), from, to, stayed, note]), `Nobody was recorded in ${z.name} on this date.`)];
}
