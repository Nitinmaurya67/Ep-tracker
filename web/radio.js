// In the lab: the way of every report, played once when it comes in. The anchors that were heard, the badge, the one gateway, the PC.
// It shows what really arrived; only the moment is late, because the badge first listened and then sent.
import { S, h, s, zone, fresh } from "./util.js";
import { still } from "./map.js";
const HEAR = 700, SEND = 650, PASS = 400, MOST = 5;       // milliseconds for each leg; how many anchors to show

export const mail = px => s("g", { class: "mail" }, s("rect", { x: -9 * px, y: -6 * px, width: 18 * px, height: 12 * px, rx: 1.5 * px }), s("path", { d: `M${-9 * px} ${-6 * px}L0 ${1.5 * px}L${9 * px} ${-6 * px}` }));

export class Radio {
  constructor(map) { this.map = map; this.seen = new Map(); }
  // people: from the live state. only: play just this person's reports.
  update(people, only) {
    let n = 0;
    for (const p of people) {
      if (!p.at || !p.heard) { this.seen.delete(p.id); continue; }
      const before = this.seen.get(p.id);
      this.seen.set(p.id, p.at);
      if (before && before !== p.at && !document.hidden && (!only || only === p.id)) this.play(p, 220 * n++);
    }
  }
  place(d) { return d && d.plan_id === this.map.plan.id ? this.map.xy([d.x, d.y]) : null; }

  play(p, wait) {
    const { map } = this, px = map.px, me = map.xy([p.x, p.y]), g = s("g", {});
    const from = p.heard.slice(0, MOST).map(([id, rssi]) => ({ rssi, at: this.place(S.cfg.gateways.find(a => a.id === id)) })).filter(a => a.at);
    const lines = from.map(a => s("line", { x1: a.at[0], y1: a.at[1], x2: me[0], y2: me[1], class: "heardline", "stroke-width": Math.max(1, (100 + a.rssi) / 10) }));
    g.append(...lines); map.waves.append(g);
    if (still.matches) return setTimeout(() => g.remove(), 1200);        // no movement wanted: only the lines
    const spot = ([x, y], size = 1) => `translate(${x}px, ${y}px) scale(${size})`;
    const go = (el, frames, delay, duration, easing = "linear") => { g.append(el); return el.animate(frames, { delay: wait + delay, duration, easing, fill: "both" }); };
    const ring = (at, delay, cls = "wave") => go(s("circle", { r: 1, class: cls }), [{ transform: spot(at, 5 * px), opacity: 1 }, { transform: spot(at, 24 * px), opacity: 0 }], delay, 600, "ease-out");
    lines.forEach(l => l.animate([{ opacity: 0 }, { opacity: .9, offset: .3 }, { opacity: .9, offset: .7 }, { opacity: 0 }], { delay: wait, duration: HEAR + SEND, fill: "both" }));
    for (const a of from) { ring(a.at, 0); go(s("circle", { r: 3 * px, class: "drop" }), [{ transform: spot(a.at), opacity: 1 }, { transform: spot(me), opacity: 1, offset: .95 }, { transform: spot(me), opacity: 0 }], 0, HEAR, "ease-in"); }
    ring(me, HEAR, "wave sent");
    const hub = this.place(S.cfg.equipment.find(e => e.kind === "gateway")), pc = this.place(S.cfg.equipment.find(e => e.kind === "pc"));
    let last = HEAR + 600;
    const fly = (a, b, delay, time) => { go(mail(px), [{ transform: spot(a), opacity: 0 }, { transform: spot(a), opacity: 1, offset: .02 }, { transform: spot(b), opacity: 1, offset: .98 }, { transform: spot(b), opacity: 0 }], delay, time, "ease-in-out"); last = delay + time; };
    if (hub) { fly(me, hub, HEAR, SEND); ring(hub, last, "wave sent"); if (pc) fly(hub, pc, last, PASS); }
    setTimeout(() => g.remove(), wait + last + 700);
  }
}

// Which badge hears which anchor, and how well: one line per badge, one column per anchor. Shows at a glance an anchor that nobody hears.
export function hearing(el, L, onpick) {
  const anchors = S.cfg.gateways.filter(g => g.plan_id === S.plan), people = L.people.filter(p => p.heard && zone(p.zone_id)?.plan_id === S.plan).sort((a, b) => a.name.localeCompare(b.name));
  const before = el.ats || {}; el.ats = Object.fromEntries(people.map(p => [p.id, p.at]));
  fresh(el, [people.map(p => [p.id, p.at]), anchors.map(a => a.name)], () => people.length > 0 && [h("h2", {}, "What every badge hears"),
    h("div", { className: "scroll", tabIndex: 0 }, h("table", { className: "hearing" },
      h("thead", {}, h("tr", {}, h("th", {}, "Badge of"), h("th", { className: "n" }, "Report"), anchors.map(a => h("th", { className: "n", title: a.name }, a.name.replace(/^Anchor (?=\d+$)/, ""))))),
      h("tbody", {}, people.map(p => {
        const got = new Map(p.heard), row = h("tr", {}, h("td", {}, h("button", { className: "link", onclick: () => onpick(p.id) }, p.name)), h("td", { className: "n soft", "data-age": p.id }),
          anchors.map(a => { const v = got.get(a.id); return h("td", { className: "n", title: `${p.name}, ${a.name}: ${v == null ? "not heard" : `${v} dBm`}`, style: v == null ? null : { background: `color-mix(in srgb, var(--lagoon) ${Math.round(Math.min(1, Math.max(.06, (v + 95) / 40)) * 55)}%, transparent)` } }, v ?? ""); }));
        if (before[p.id] && before[p.id] !== p.at && !still.matches) row.animate([{ opacity: .25 }, { opacity: 1 }], 700);
        return row;
      })))), h("p", { className: "soft" }, "Columns: the anchors by number. Signal in dBm, the darker the stronger. Empty: not in the latest report.")]);
  for (const p of people) { const c = el.querySelector(`[data-age="${p.id}"]`); if (c) c.textContent = `${Math.max(0, Math.round(L.now - p.at))} s ago`; }
}
