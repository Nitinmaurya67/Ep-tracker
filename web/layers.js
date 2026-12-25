// Switches above a map for what is shown on it. They double as the key to the signs, and each device remembers its choice.
import { S, h, s, store, word } from "./util.js";
import { hexagon } from "./map.js";
const line = () => [s("line", { x1: 1, y1: 7, x2: 27, y2: 7, class: "wire" }), s("line", { x1: 1, y1: 7, x2: 27, y2: 7, class: "pulse" })];
const SIGNS = {
  people: ["People", 14, () => [s("circle", { cx: 7, cy: 7, r: 5, class: "s-people" })], () => S.cfg.staff.some(p => p.kind === "person")],
  items: ["Items", 14, () => [s("rect", { x: 2.5, y: 2.5, width: 9, height: 9, rx: 1, class: "s-items" })], () => S.cfg.staff.some(p => p.kind === "item")],
  names: ["Names", 0, () => [], () => S.cfg.staff.length > 0],
  areas: ["Areas", 14, () => [s("rect", { x: 1.5, y: 1.5, width: 11, height: 11, class: "zone allow" })], () => true],
  gateways: ["Gateways", 14, () => [S.me.anchors ? s("g", { transform: "translate(7 7)" }, hexagon(6, { class: "gw" }), s("circle", { r: 2, class: "gwdot" }))
    : s("rect", { x: 3, y: 3, width: 8, height: 8, transform: "rotate(45 7 7)", class: "gw" })], p => S.cfg.gateways.some(g => g.plan_id === p)],
  signals: ["Reports coming in", 28, () => [s("line", { x1: 3, y1: 7, x2: 25, y2: 7, class: "heardline" }), s("circle", { cx: 20, cy: 7, r: 3, class: "drop" })], () => S.me.anchors],
  poe: ["PoE cables", 28, line, p => S.cfg.cables.some(c => c.plan_id === p && c.kind === "poe")],
  power: ["Power cables", 28, line, p => S.cfg.cables.some(c => c.plan_id === p && c.kind === "power")],
  spots: ["Taught spots", 14, () => [s("circle", { cx: 7, cy: 7, r: 4.5, class: "spot full" })], p => S.cfg.spots.some(x => x.plan_id === p)],
};

export class Layers {
  constructor(page, keys, onchange, off = []) {      // off: hidden until somebody chooses otherwise
    this.page = page; this.off = store.get(`hidden.${page}`, off);
    this.el = h("div", { className: "layers", role: "group", ariaLabel: "Show on the plan" });
    this.keys = keys; this.onchange = onchange; this.build();
  }
  build() {
    this.el.replaceChildren(...this.keys.filter(k => SIGNS[k][3](S.plan)).map(k => {
      const [name, width, art] = SIGNS[k];
      const b = h("button", { type: "button", className: "layer", "aria-pressed": String(this.on(k)), onclick: () => {
        this.off = this.on(k) ? [...this.off, k] : this.off.filter(x => x !== k); store.set(`hidden.${this.page}`, this.off);
        b.setAttribute("aria-pressed", String(this.on(k))); this.onchange();
      } }, word(name));
      if (width) b.prepend(s("svg", { width, height: 14, viewBox: `0 0 ${width} 14`, class: `cable ${k} on`, "aria-hidden": "true" }, ...art()));
      return b;
    }));
  }
  show(key) { if (!this.on(key)) { this.off = this.off.filter(x => x !== key); this.build(); } }
  on(key) { return !this.off.includes(key); }
  cables() { return ["poe", "power"].filter(k => this.on(k)); }
}
