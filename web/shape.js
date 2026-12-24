// Drawing a new outline or cable, and reshaping one by its handles. Points are fractions of the plan.
import { s } from "./util.js";
const off = (map, a, b) => { const [x, y] = map.xy(a), [u, v] = map.xy(b); return Math.hypot(x - u, y - v) / map.px; };     // in screen pixels

// A corner that is almost level with a neighbour is put exactly level: walls are straight, and cables run along them.
export function level(map, p, ...neighbours) {
  const out = [...p];
  for (const q of neighbours.filter(Boolean)) [map.plan.w, map.plan.h].forEach((size, i) => { if (Math.abs(q[i] - p[i]) * size < 7 * map.px) out[i] = q[i]; });
  return out;
}

export class Shape {
  constructor(points, { closed = false, cls = "" } = {}) { this.points = points.map(p => [...p]); this.closed = closed; this.cls = cls; }
  art(map) {
    const { points, closed } = this, r = 7 * map.px, n = points.length;
    const at = (p, props) => { const [cx, cy] = map.xy(p); return s("circle", { cx, cy, r, class: "handle", ...props }); };
    return [s(closed ? "polygon" : "polyline", { points: map.path(points), class: `sketch ${this.cls}`, "data-body": 1 }),
      ...points.slice(0, closed ? n : n - 1).map((p, i) => at([0, 1].map(k => (p[k] + points[(i + 1) % n][k]) / 2), { r: r * .8, class: "handle mid", "data-mid": i })),
      ...points.map((p, i) => at(p, { "data-i": i }))];
  }
  grab(e, p) {          // true if the pointer took hold of a corner, a grey dot (which becomes a corner) or the whole area
    const { i, mid, body } = e.target.dataset; this.held = this.added = null;
    if (mid !== undefined) { this.held = Number(mid) + 1; this.points.splice(this.held, 0, p); this.added = true; }
    else if (i !== undefined) {
      this.held = Number(i);
      if (this.last?.i === this.held && e.timeStamp - this.last.t < 400 && this.points.length > (this.closed ? 3 : 2)) { this.points.splice(this.held, 1); this.held = "gone"; }
      this.last = { i: this.held, t: e.timeStamp };
    } else if (body && this.closed) { this.held = "all"; this.from = p; this.was = this.points.map(q => [...q]); }
    return this.held !== null;
  }
  drag(map, p, snap) {
    const n = this.points.length, i = this.held;
    if (i === "gone") return;
    if (i === "all") {
      const d = [0, 1].map(k => Math.max(-Math.min(...this.was.map(q => q[k])), Math.min(1 - Math.max(...this.was.map(q => q[k])), p[k] - this.from[k])));
      this.points = this.was.map(q => [q[0] + d[0], q[1] + d[1]]);
    } else this.points[i] = snap?.(i, p) || level(map, p, this.closed ? this.points[(i + n - 1) % n] : this.points[i - 1], this.closed ? this.points[(i + 1) % n] : this.points[i + 1]);
  }
}

export class Pen {
  // closed: an area: drag a rectangle or click every corner. Otherwise a cable: click where it starts, every bend, and where it ends.
  // plug(p): the device there, as {ref, at}. done(points, [ref at the start, ref at the end]).
  constructor({ closed = false, cls = "", plug = () => null, done }) { Object.assign(this, { closed, cls, plug, done, points: [], refs: [null, null], hover: null }); }
  get ready() { return this.points.length >= (this.closed ? 3 : 2); }
  finish() { if (this.ready) this.done(this.points, this.refs); }
  back() { this.points.pop(); if (!this.points.length) this.refs = [null, null]; }
  next(map, p) { return this.plug(p)?.at || level(map, p, this.points.at(-1), this.closed && this.points[0]); }
  down(p) { this.from = p; this.fresh = !this.points.length; }
  move(map, p, held) {
    if (held && this.fresh && this.closed) { const [a, b] = this.from; this.points = [[a, b], [p[0], b], p, [a, p[1]]]; this.box = true; }
    else if (held && this.fresh) { this.start(this.from); this.fresh = false; this.hover = this.next(map, p); }
    else if (this.points.length) this.hover = this.next(map, p);
  }
  start(p) { const o = this.plug(p); this.points = [o?.at || p]; this.refs = [o?.ref || null, null]; }
  up(map, p) {
    if (this.box) return this.finish();
    if (this.fresh) return this.start(p);
    const o = this.plug(p), last = this.points.at(-1);
    if (this.closed ? this.ready && off(map, p, this.points[0]) < 14 : off(map, p, last) < 6) return this.finish();
    if (o && o.ref !== this.refs[0]) { this.refs[1] = o.ref; this.points.push(o.at); this.hover = null; return this.closed || this.finish(); }
    this.points.push(this.next(map, p)); this.hover = null;
  }
  art(map) {
    const pts = this.hover && !this.box ? [...this.points, this.hover] : this.points, r = 7 * map.px;
    if (!pts.length) return [];
    return [s(this.closed ? "polygon" : "polyline", { points: map.path(pts), class: `sketch ${this.cls}` }),
      ...this.points.map((p, i) => { const [cx, cy] = map.xy(p); return s("circle", { cx, cy, r, class: i ? "handle" : "handle first" }); })];
  }
}
