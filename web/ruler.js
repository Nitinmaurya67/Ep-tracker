// Drag from one gateway to another: the line shows how far apart they are in metres.
import { s, far } from "./util.js";
import { apart, deviceAt } from "./cables.js";

export class Ruler {
  // free: may start anywhere on the plan, not only at a gateway. told: called with a sentence, or "" when the line goes.
  constructor(map, { free = false, told = () => {} } = {}) { this.map = map; this.free = free; this.told = told; }

  near(p) {             // the gateway or switch under the pointer, if any
    const o = deviceAt(this.map, p);
    return o ? { at: o.at, name: o.d.name } : { at: p };
  }
  start(e) {
    const from = this.near(this.map.at(e));
    if (!this.free && !from.name) return false;
    this.from = from; this.to = null; this.x = e.clientX; this.y = e.clientY;
    return true;
  }
  move(e) {
    if (!this.from || !this.to && Math.hypot(e.clientX - this.x, e.clientY - this.y) < 6) return;
    this.to = this.near(this.map.at(e)); this.draw();
  }
  end() {               // true if a line was drawn, false after a plain click
    if (!this.to) { this.clear(); return false; }
    if (apart(this.from.at, this.to.at, this.map.plan) < .05) { this.clear(); return true; }
    this.say();
    return true;
  }
  between(a, b) {       // the same line without dragging, between two gateways
    [this.from, this.to] = [a, b].map(g => ({ at: [g.x, g.y], name: g.name })); this.draw(); this.say();
  }
  say() { this.told(`${this.from.name && this.to.name ? `${this.from.name} to ${this.to.name}` : "Length of the line"}: ${far(this.metres)}`); }
  get metres() { return apart(this.from.at, this.to.at, this.map.plan); }
  clear() { this.from = this.to = null; this.map.ruler.replaceChildren(); this.told(""); }
  draw() {
    if (!this.to) return;
    const { map } = this, px = map.px, [a, b] = map.xy(this.from.at), [x, y] = map.xy(this.to.at), len = Math.hypot(x - a, y - b) || 1;
    const text = far(this.metres), w = (text.length * 8.5 + 18) * px, hgt = 26 * px, tick = 7 * px, nx = -(y - b) / len * tick, ny = (x - a) / len * tick;
    const end = (p, q) => s("line", { x1: p - nx, y1: q - ny, x2: p + nx, y2: q + ny, class: "measure" });
    map.ruler.replaceChildren(s("line", { x1: a, y1: b, x2: x, y2: y, class: "measure back" }), s("line", { x1: a, y1: b, x2: x, y2: y, class: "measure" }), end(a, b), end(x, y),
      s("g", { transform: `translate(${(a + x) / 2} ${(b + y) / 2})`, class: "metres" }, s("rect", { x: -w / 2, y: -hgt / 2, width: w, height: hgt, rx: 4 * px }),
        s("text", { "text-anchor": "middle", y: 5.5 * px, "font-size": 16 * px }, text)));
  }
}
