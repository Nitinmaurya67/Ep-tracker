// The floor plan: areas, gateways and staff name tags drawn over the plan image.
import { S, s, role, zone } from "./util.js";

export const inside = (x, y, poly) => {
  let hit = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) hit = !hit;
  }
  return hit;
};

let pen;
function wide(text) {       // width in pixels of a name on its tag
  if (!pen) { pen = document.createElement("canvas").getContext("2d"); pen.font = `600 13px ${getComputedStyle(document.body).fontFamily}`; }
  return pen.measureText(text).width;
}

export class PlanMap {
  constructor({ crop = false, onresize } = {}) {
    this.plan = S.cfg.plans.find(p => p.id === S.plan);
    const { w, h } = this.plan;
    this.areas = s("g"); this.names = s("g"); this.gateways = s("g"); this.top = s("g"); this.tags = s("g");
    this.svg = s("svg", { class: "map", role: "group", "aria-label": `Floor plan: ${this.plan.name}` },
      s("image", { href: `/plans/${this.plan.file}`, width: w, height: h }),
      this.areas, this.gateways, this.names, this.tags, this.top);
    let box = [0, 0, w, h];
    const pts = this.zones().flatMap(z => z.points);
    if (crop && pts.length) {
      const xs = pts.map(p => p[0] * w), ys = pts.map(p => p[1] * h), pad = w * .025;
      const x = Math.max(0, Math.min(...xs) - pad), y = Math.max(0, Math.min(...ys) - pad);
      box = [x, y, Math.min(w, Math.max(...xs) + pad) - x, Math.min(h, Math.max(...ys) + pad) - y];
    }
    this.box = box;
    this.svg.setAttribute("viewBox", box.join(" "));
    this.onresize = onresize; this.placed = new Map();
    this.watch = new ResizeObserver(() => { if (this.svg.isConnected) this.onresize?.(); });
    this.watch.observe(this.svg);
  }
  zones() { return S.cfg.zones.filter(z => z.plan_id === this.plan.id); }
  // size of one screen pixel in plan units, so tags stay readable at any size
  get px() {
    const r = this.svg.getBoundingClientRect();
    return r.width ? Math.max(this.box[2] / r.width, this.box[3] / r.height) : 1;
  }
  at(e) {     // pointer position as fractions of the plan
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(this.svg.getScreenCTM().inverse());
    const f = (v, m) => Math.min(1, Math.max(0, v / m));
    return [f(p.x, this.plan.w), f(p.y, this.plan.h)];
  }
  xy([x, y]) { return [x * this.plan.w, y * this.plan.h]; }
  path(points) { return points.map(p => this.xy(p).map(v => v.toFixed(1)).join(",")).join(" "); }

  drawAreas(cls, onpick) {
    const px = this.px;
    this.areas.replaceChildren(...this.zones().map(z => s("polygon", {
      points: this.path(z.points), class: `zone ${z.private ? "private" : ""} ${cls(z)} ${onpick ? "pick" : ""}`,
      onclick: onpick && (() => onpick(z)) }, s("title", {}, z.name))));
    this.names.replaceChildren(...this.zones().map(z => {
      const pts = z.points.map(p => this.xy(p)), y = Math.min(...pts.map(p => p[1]));
      const x = Math.min(...pts.filter(p => p[1] < y + 1).map(p => p[0]));
      return s("text", { x: x + 6 * px, y: y + 16 * px, class: "zname", "font-size": 12.5 * px, "stroke-width": 3 * px }, z.name);
    }));
  }
  drawGateways(online, props = () => ({})) {
    const r = 6 * this.px;
    this.gateways.replaceChildren(...S.cfg.gateways.filter(g => g.plan_id === this.plan.id).map(g => {
      const [x, y] = this.xy([g.x, g.y]);
      return s("g", { class: "gwicon", transform: `translate(${x} ${y})`, ...props(g) },
        s("circle", { r: r * 2.2, fill: "transparent" }),
        s("rect", { x: -r, y: -r, width: 2 * r, height: 2 * r, transform: "rotate(45)", class: `gw ${online(g) ? "" : "off"}` }),
        s("title", {}, `Gateway: ${g.name}${online(g) ? "" : " (offline)"}`));
    }));
  }
  // Name tags are arranged inside the area; the system knows the area, not the exact spot.
  // Where the names do not fit (small screen, busy area) the area shows how many people are in it instead.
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
        spots = this.spots(z, w * px, high * px, px);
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
  spots(z, bw, bh, px) {        // places inside the area for tags of this size, the most central first
    const poly = z.points.map(p => this.xy(p)), xs = poly.map(p => p[0]), ys = poly.map(p => p[1]);
    const x1 = Math.min(...xs), x2 = Math.max(...xs), y1 = Math.min(...ys) + 20 * px, y2 = Math.max(...ys), out = [];
    for (let y = y1 + bh / 2; y < y2 - bh / 2 + 1; y += bh)
      for (let x = x1 + bw / 2 + 3 * px; x < x2 - bw / 2 + 1; x += bw)
        if ([[-1, -1], [1, -1], [1, 1], [-1, 1], [0, 0]].every(([a, b]) => inside(x + a * bw * .48, y + b * bh * .48, poly))) out.push([x, y]);
    const cx = out.reduce((a, p) => a + p[0], 0) / out.length, cy = out.reduce((a, p) => a + p[1], 0) / out.length;
    return out.sort((a, b) => Math.hypot(a[0] - cx, a[1] - cy) - Math.hypot(b[0] - cx, b[1] - cy));
  }
}
