// The floor plan: a picture, or a grid of metres, with areas, cables, gateways and people drawn over it.
import { S, AT, h, s, role, zone } from "./util.js";
import { route, flow, cableName, GEAR, gearState } from "./cables.js";

export const inside = (x, y, poly) => {
  let hit = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) hit = !hit;
  }
  return hit;
};
export const still = matchMedia("(prefers-reduced-motion: reduce)");
// The signs. A gateway listens: a diamond. An anchor calls: a hexagon with a dot. Both around 0,0 with "radius" r.
export const hexagon = (r, props) => s("polygon", { points: Array.from({ length: 6 }, (_, i) => `${(r * Math.cos(i * Math.PI / 3)).toFixed(2)},${(r * Math.sin(i * Math.PI / 3)).toFixed(2)}`).join(" "), ...props });
export const ART = { switch: "M-.95-.5h1.9v1h-1.9z M-.6 0h.2 M-.1 0h.2 M.4 0h.2", power: "M.25-.75-.35.12h.3L-.2.75l.6-.9H.1z", pc: "M-.8-.65h1.6v1h-1.6z M-.35.7h.7 M0 .35v.35",
  gateway: "M0 .8V-.15 M-.3.8h.6 M-.36-.5a.5.5 0 0 0 0 .7 M.36-.5a.5.5 0 0 1 0 .7 M-.66-.78a.9.9 0 0 0 0 1.26 M.66-.78a.9.9 0 0 1 0 1.26" };

let pen;
function wide(text) {       // width in pixels of a name on its tag
  if (!pen) { pen = document.createElement("canvas").getContext("2d"); pen.font = `600 13px ${getComputedStyle(document.body).fontFamily}`; }
  return pen.measureText(text).width;
}
const short = name => name.length > 14 ? name.slice(0, 13) + "…" : name;
const LAYERS = ["areas", "reach", "cables", "links", "waves", "spots", "gear", "gateways", "names", "dots", "tags", "top", "ruler"];      // bottom to top

export class PlanMap {
  constructor({ crop = false, onresize } = {}) {
    const plan = this.plan = S.cfg.plans.find(p => p.id === S.plan), { w, h: high } = plan;
    for (const name of LAYERS) this[name] = s("g");
    this.svg = s("svg", { role: "group", "aria-label": `Floor plan: ${plan.name}` }, plan.file ? null : this.squares(), ...LAYERS.map(name => this[name]));
    this.img = plan.file && h("img", { src: `${AT}/plans/${plan.file}`, alt: "", draggable: false });
    this.el = h("div", { className: "map" }, this.img, this.svg);
    const edge = plan.file ? 0 : Math.max(w, high) * .016;       // a margin around a plan without a picture, so that what hangs on an outer wall is not cut in half
    let box = [-edge, -edge, w + 2 * edge, high + 2 * edge];
    const mine = list => list.filter(x => x.plan_id === plan.id);
    const pts = [...this.zones().flatMap(z => z.points), ...mine(S.cfg.gateways).map(g => [g.x, g.y]), ...mine(S.cfg.equipment).map(g => [g.x, g.y]), ...mine(S.cfg.cables).flatMap(route)];
    if (crop && this.zones().length) {
      const xs = pts.map(p => p[0] * w), ys = pts.map(p => p[1] * high), pad = w * .025;
      const x = Math.max(-edge, Math.min(...xs) - pad), y = Math.max(-edge, Math.min(...ys) - pad);
      box = [x, y, Math.min(w + edge, Math.max(...xs) + pad) - x, Math.min(high + edge, Math.max(...ys) + pad) - y];
    }
    this.box = box;
    this.svg.setAttribute("viewBox", box.join(" "));
    this.el.style.setProperty("--ratio", box[2] / box[3]);
    if (this.img) Object.assign(this.img.style, { width: `${w / box[2] * 100}%`, height: `${high / box[3] * 100}%`, left: `${-box[0] / box[2] * 100}%`, top: `${-box[1] / box[3] * 100}%` });
    this.drop = !S.me.anchors ? 16 : crop ? 27 : 44;        // area names keep clear of the anchors on the wall above, and of their names
    this.placed = new Map();
    this.watch = new ResizeObserver(() => { if (this.el.isConnected) onresize?.(); });
    this.watch.observe(this.svg);
  }
  squares() {       // without a picture: one square is one metre, or more on a big plan
    const { w, h: high, m_per_px } = this.plan, step = [1, 2, 5, 10, 50].find(m => w * m_per_px / m <= 60) / m_per_px;
    const line = d => s("path", { d, class: "square" });
    const down = Array.from({ length: Math.floor(w / step) + 1 }, (_, i) => `M${i * step} 0V${high}`).join(""), across = Array.from({ length: Math.floor(high / step) + 1 }, (_, i) => `M0 ${i * step}H${w}`).join("");
    return s("g", {}, line(down + across), s("rect", { width: w, height: high, class: "edge" }));
  }
  zones() { return S.cfg.zones.filter(z => z.plan_id === this.plan.id); }
  get px() { return this.box[2] / (this.svg.getBoundingClientRect().width || this.box[2]); }      // one screen pixel in plan units, so that signs stay readable at any size
  at(e) {     // pointer position as fractions of the plan
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(this.svg.getScreenCTM().inverse());
    const f = (v, m) => Math.min(1, Math.max(0, v / m));
    return [f(p.x, this.plan.w), f(p.y, this.plan.h)];
  }
  xy([x, y]) { return [x * this.plan.w, y * this.plan.h]; }
  path(points) { return points.map(p => this.xy(p).map(v => v.toFixed(1)).join(",")).join(" "); }

  // ---------- areas ----------
  drawAreas(cls, onpick) {
    const px = this.px;
    this.areas.replaceChildren(...this.zones().map(z => s("polygon", {
      points: this.path(z.points), class: `zone ${z.private ? "private" : ""} ${cls(z)} ${onpick ? "pick" : ""}`,
      onclick: onpick && (() => onpick(z)) }, s("title", {}, z.name))));
    this.names.replaceChildren(...this.zones().map(z => {
      const pts = z.points.map(p => this.xy(p)), y = Math.min(...pts.map(p => p[1]));
      const x = Math.min(...pts.filter(p => p[1] < y + 1).map(p => p[0]));
      return s("text", { x: x + 6 * px, y: y + this.drop * px, class: "zname", "font-size": 12.5 * px, "stroke-width": 3 * px }, z.name);
    }));
  }

  // ---------- gateways, what they are plugged into, and cables ----------
  drawGateways(props = () => ({}), labels) {
    const px = this.px, r = 6.5 * px, { anchors } = S.me, live = id => S.live?.gateways.find(x => x.id === id);
    this.gateways.replaceChildren(...S.cfg.gateways.filter(g => g.plan_id === this.plan.id).map(g => {
      const [x, y] = this.xy([g.x, g.y]), state = !g.mac ? "planned" : live(g.id)?.online ?? true ? "" : anchors && !live(g.id).last ? "planned" : "off";
      const own = props(g);
      return s("g", { ...own, class: `gwicon ${own.class || ""}`, transform: `translate(${x} ${y})`, "data-gw": g.id },
        s("circle", { r: r * 2.6, fill: "transparent" }),
        ...anchors ? [hexagon(r * 1.25, { class: `gw ${state}` }), s("circle", { r: r * .4, class: `gwdot ${state}` })]
          : [s("rect", { x: -r, y: -r, width: 2 * r, height: 2 * r, transform: "rotate(45)", class: `gw ${state}` })],
        labels && this.sign(g.name, this.low(y) ? -13 * px : 24 * px, px),
        s("title", {}, `${anchors ? "Anchor" : "Gateway"}: ${g.name}${{ planned: g.mac ? " (not heard yet)" : " (planned)", off: anchors ? " (not heard)" : " (offline)" }[state] || ""}`));
    }));
  }
  low(y) { return y > this.box[1] + this.box[3] - 30 * this.px; }       // so close to the lower edge that a name has to go above
  sign(text, y, px) { return s("text", { y, "text-anchor": "middle", class: "sign", "font-size": 12 * px, "stroke-width": 3 * px }, text); }
  drawGear(props = () => ({}), labels) {
    const px = this.px, a = 10 * px;
    this.gear.replaceChildren(...S.cfg.equipment.filter(e => e.plan_id === this.plan.id).map(e => {
      const [x, y] = this.xy([e.x, e.y]);
      const own = props(e);
      return s("g", { ...own, class: `gearicon ${gearState(e)} ${own.class || ""}`, transform: `translate(${x} ${y})`, "data-gear": e.id },
        s("circle", { r: a * 1.25, class: "plate" }), s("path", { d: ART[e.kind], transform: `scale(${a * .92})`, class: `art ${e.kind}` }),
        labels && this.sign(e.name, this.low(y) ? -a - 6 * px : a + 15 * px, px), s("title", {}, `${GEAR[e.kind]}: ${e.name}`));
    }));
  }
  // kinds: which to show. What flows goes from the source to the device; a line that lost its device stands still.
  drawCables(kinds, { onpick, on, fresh } = {}) {
    const px = this.px;
    this.cables.replaceChildren(...S.cfg.cables.filter(c => c.plan_id === this.plan.id && kinds.includes(c.kind)).map(c => {
      const { state, back } = flow(c), pts = route(c), points = this.path(back ? [...pts].reverse() : pts);
      const g = s("g", { class: `cable ${c.kind} ${state} ${on === c.id ? "chosen" : ""}`, "data-cable": onpick && c.id, onclick: onpick && (() => onpick(c)) },
        onpick && s("polyline", { points, class: "grip" }), s("polyline", { points, class: "wire" }), s("polyline", { points, class: "pulse" }),
        s("title", {}, `${cableName(c)}${state === "off" ? " (nothing at the far end answers)" : ""}`));
      if (c.id === fresh && !still.matches) {             // a new cable draws itself from its source
        let len = 0; const xy = pts.map(p => this.xy(p));
        xy.slice(1).forEach((p, i) => len += Math.hypot(p[0] - xy[i][0], p[1] - xy[i][1]) / px);
        for (const line of g.querySelectorAll(".wire,.pulse")) line.animate([{ strokeDasharray: `${len} ${len}`, strokeDashoffset: len }, { strokeDasharray: `${len} ${len}`, strokeDashoffset: 0 }], { duration: Math.min(1400, 300 + len), easing: "ease-out" });
      }
      return g;
    }));
  }

  // ---------- people and things at their estimated spot ----------
  drawDots(list, { onpick, names = true, chosen } = {}) {
    const px = this.px, here = list.filter(p => p.x != null && zone(p.zone_id)?.plan_id === this.plan.id), seen = new Set(), taken = [];
    const spot = new Map(here.map(p => [p.id, this.xy([p.x, p.y])]));
    const clash = (a, own) => taken.some(b => b.own !== own && a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h);
    for (const [id, [x, y]] of spot) taken.push({ own: id, x: x - 7 * px, y: y - 7 * px, w: 14 * px, h: 14 * px });
    here.sort((a, b) => (b.id === chosen) - (a.id === chosen) || !!b.violation - !!a.violation || a.id - b.id);
    for (const p of here) {
      seen.add(p.id);
      const [x, y] = spot.get(p.id), text = short(p.name), bw = wide(text) + 12, bh = 20, alarm = !!p.violation;
      let t = this.placed.get(p.id);
      if (!t) {
        t = s("g", { tabindex: 0, role: "button", onclick: () => t.act(), onkeydown: e => { if (e.key === "Enter") t.act(); } });
        t.hand = s("g", { class: "hand" }); t.body = s("g"); t.append(t.hand, t.body);
        this.placed.set(p.id, t); this.dots.append(t);
      }
      t.act = () => onpick(here.filter(q => { const [a, b] = spot.get(q.id); return Math.hypot(a - x, b - y) < 13 * px; }).map(q => q.id), p.id);
      const key = [px, text, p.role_id, role(p.role_id).color, alarm, p.kind, p.id === chosen].join("|");
      if (t.key !== key) {
        const fresh = alarm && !t.alarm, r = 7 * px, color = role(p.role_id).color; t.key = key; t.alarm = alarm;
        t.setAttribute("class", `who ${p.kind || "person"} ${alarm ? "alarm" : ""} ${fresh ? "fresh" : ""} ${p.id === chosen ? "chosen" : ""}`);
        t.setAttribute("aria-label", `${p.name}, ${zone(p.zone_id).name}${alarm ? ", not allowed there" : ""}`);
        const shape = (size, props) => p.kind === "item" ? s("rect", { x: -size * .9, y: -size * .9, width: size * 1.8, height: size * 1.8, rx: 1.5 * px, ...props }) : s("circle", { r: size, ...props });
        t.body.replaceChildren(s("circle", { r: 16 * px, fill: "transparent" }), shape(r + 4 * px, { class: "ring", "stroke-width": 3 * px }), shape(r, { class: "core", fill: color, "stroke-width": 2 * px }));
        t.hand.replaceChildren(s("rect", { x: -bw / 2 * px, y: -bh / 2 * px, width: bw * px, height: bh * px, rx: 4 * px, fill: color }), s("text", { "text-anchor": "middle", y: 4.5 * px, "font-size": 13 * px }, text));
      }
      // put the name where it hides nothing, and keep it there as long as that stays true
      const side = 10 + bw / 2, tries = [[side, 0], [-side, 0], [0, -21], [0, 21], [side * .8, -20], [side * .8, 20], [-side * .8, -20], [-side * .8, 20], [0, -42], [0, 42], [side, 40], [-side, -40]];
      const boxAt = ([a, b]) => ({ own: p.id, x: x + (a - bw / 2) * px, y: y + (b - bh / 2) * px, w: bw * px, h: bh * px });
      const free = c => { const b = boxAt(c); return b.x > this.box[0] && b.x + b.w < this.box[0] + this.box[2] && b.y > this.box[1] && b.y + b.h < this.box[1] + this.box[3] && !clash(b, p.id); };
      const i = !names && p.id !== chosen && !alarm ? -1 : t.side >= 0 && free(tries[t.side]) ? t.side : tries.findIndex(free);
      t.side = i; t.hand.classList.toggle("none", i < 0);
      if (i >= 0) { taken.push({ ...boxAt(tries[i]), own: null }); t.hand.style.transform = `translate(${tries[i][0] * px}px, ${tries[i][1] * px}px)`; }
      t.style.transform = `translate(${x}px, ${y}px)`;
    }
    for (const [id, t] of this.placed) if (!seen.has(id)) { t.remove(); this.placed.delete(id); }
  }
  // The chosen person: how far off the spot may be, and lines to the gateways that hear the badge best.
  drawLinks(p, signals) {
    if (!p || p.x == null) { this.links.replaceChildren(); this.line = null; return; }
    const px = this.px, to = this.xy([p.x, p.y]), from = this.line?.id === p.id ? this.line.now : to, start = performance.now();
    const loud = signals.slice(0, 5).map(r => ({ ...r, g: S.cfg.gateways.find(g => g.id === r.id) })).filter(r => r.g);
    const ring = s("circle", { r: p.radius / this.plan.m_per_px, class: "maybe" });
    const lines = loud.map(r => { const [x, y] = this.xy([r.g.x, r.g.y]); return s("line", { x2: x, y2: y, class: "hears", "stroke-width": Math.max(1, (100 + r.rssi) / 9) }); });
    const words = loud.map(r => s("text", { class: "sign", "text-anchor": "middle", "font-size": 12 * px, "stroke-width": 3 * px }, `${r.rssi}`));
    this.links.replaceChildren(ring, ...lines, ...words);
    const me = this.line = { id: p.id, now: from };
    const step = t => {                 // keep up with the dot, which glides for a second
      const k = still.matches ? 1 : Math.min(1, (t - start) / 1000), [x, y] = me.now = [0, 1].map(i => from[i] + (to[i] - from[i]) * k);
      ring.setAttribute("cx", x); ring.setAttribute("cy", y);
      lines.forEach((l, i) => { l.setAttribute("x1", x); l.setAttribute("y1", y);
        words[i].setAttribute("x", x + (l.getAttribute("x2") - x) * .62); words[i].setAttribute("y", y + (l.getAttribute("y2") - y) * .62 + 4 * px); });
      if (k < 1 && this.line === me && this.el.isConnected) requestAnimationFrame(step);
    };
    step(start);
  }

  // ---------- history: only the area is known ----------
  // Name tags are arranged inside the area. Where they do not fit, the area shows how many people are in it instead.
  drawPeople(people, onpick, oncrowd) {
    const px = this.px, seen = new Set(), groups = {};
    for (const p of people) if (p.zone_id && zone(p.zone_id)?.plan_id === this.plan.id) (groups[p.zone_id] ??= []).push(p);
    for (const [zid, list] of Object.entries(groups)) {
      const z = zone(zid), bad = list.filter(p => p.violation), others = list.filter(p => !p.violation);
      const name = p => ({ id: p.id, text: p.name.length > 9 ? p.name.slice(0, 8) + "…" : p.name, color: role(p.role_id).color,
        alarm: !!p.violation, label: `${p.name}, ${z.name}`, act: () => onpick(p.id) });
      const count = (ps, word) => ({ id: "area" + zid, text: ps.length + word, alarm: ps.some(p => p.violation),
        label: `${ps.length}${word === " more" ? word : ""} people in ${z.name}`, act: () => oncrowd(z, list) });
      const tries = [[list.map(name), 80, 30], [list.map(name), 0, 25]];
      if (list.length > 1) {
        if (bad.length && others.length) tries.push([[...bad.map(name), count(others, " more")], 0, 25]);
        tries.push([[count(list, " people")], 0, 25], [[count(list, "")], 0, 25]);
      }
      let tags, w, high, spots;
      for ([tags, w, high] of tries) {
        w ||= Math.max(...tags.map(t => wide(t.text))) + 16;
        spots = this.places(z, w * px, high * px, px);
        if (spots.length >= tags.length) break;
      }
      if (spots.length < tags.length) spots = [this.middle(z)];       // one tag in an area smaller than the tag
      tags.forEach((t, i) => { seen.add(t.id); this.tag(t, spots[i], (w - 5) * px, 22 * px, px); });
    }
    for (const [id, t] of this.placed) if (!seen.has(id)) { t.remove(); this.placed.delete(id); }
  }
  tag({ id, text, color, alarm, label, act }, [x, y], bw, bh, px) {
    let t = this.placed.get(id);
    if (!t) {
      t = s("g", { tabindex: 0, role: "button", onclick: () => t.act(), onkeydown: e => { if (e.key === "Enter") t.act(); } });
      this.placed.set(id, t); this.tags.append(t);
    }
    t.act = act;
    const key = [px, bw, text, color, alarm, label].join("|");
    if (t.key !== key) {
      const fresh = alarm && !t.alarm; t.key = key; t.alarm = alarm;
      t.setAttribute("class", `tag ${color ? "" : "count"} ${alarm ? "alarm" : ""} ${fresh ? "fresh" : ""}`);
      t.setAttribute("aria-label", label);
      t.replaceChildren(
        s("rect", { class: "ring", x: -bw / 2 - 3 * px, y: -bh / 2 - 3 * px, width: bw + 6 * px, height: bh + 6 * px, rx: 6 * px, "stroke-width": 3 * px }),
        s("rect", { class: "box", x: -bw / 2, y: -bh / 2, width: bw, height: bh, rx: 4 * px, fill: color, "stroke-width": px }),
        s("text", { "text-anchor": "middle", y: 4.5 * px, "font-size": 13 * px }, text));
    }
    t.style.transform = `translate(${x}px, ${y}px)`;
  }
  middle(z) {
    const poly = z.points.map(p => this.xy(p)), mid = i => (Math.min(...poly.map(p => p[i])) + Math.max(...poly.map(p => p[i]))) / 2;
    return [mid(0), mid(1)];
  }
  places(z, bw, bh, px) {        // places inside the area for tags of this size, the most central first
    const poly = z.points.map(p => this.xy(p)), xs = poly.map(p => p[0]), ys = poly.map(p => p[1]);
    const x1 = Math.min(...xs), x2 = Math.max(...xs), y1 = Math.min(...ys) + 20 * px, y2 = Math.max(...ys), out = [];
    for (let y = y1 + bh / 2; y < y2 - bh / 2 + 1; y += bh)
      for (let x = x1 + bw / 2 + 3 * px; x < x2 - bw / 2 + 1; x += bw)
        if ([[-1, -1], [1, -1], [1, 1], [-1, 1], [0, 0]].every(([a, b]) => inside(x + a * bw * .48, y + b * bh * .48, poly))) out.push([x, y]);
    const cx = out.reduce((a, p) => a + p[0], 0) / out.length, cy = out.reduce((a, p) => a + p[1], 0) / out.length;
    return out.sort((a, b) => Math.hypot(a[0] - cx, a[1] - cy) - Math.hypot(b[0] - cx, b[1] - cy));
  }
}
