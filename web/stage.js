// The moving picture on the Guide page: the room from above, somebody to drag around, and the way from an anchor's call to a spot on the plan.
// The signals are invented, by the usual formula plus some disorder. The working out is the program's own idea on a small scale: how well
// does every square metre fit what the badge heard?
import { s, far } from "./util.js";
import { hexagon, ART, inside, still } from "./map.js";
import { mail } from "./radio.js";
const U = 100, BADGE = 1.2, AT_1M = -59, LOSS = 25, UNSURE = 5.5;      // units per metre; height of the badge; signal at 1 m, loss per tenfold distance (as in tracker/locate.py); dB

export const STEPS = [
  { title: "Anchors call", time: 3600, text: () => "Each anchor on the walls calls out its own number, again and again. That is all it does. It hears nothing, and it needs no cable and no network." },
  { title: "The badge listens", time: 4200, text: v => `While somebody moves, their badge listens every ${v.every} seconds for a moment. It notes the five anchors it hears best and how strong each one is. Strong means near.` },
  { title: "One message", time: 3000, text: () => "The badge sends this list to the gateway in one short radio message. One gateway is enough for the whole lab: it only passes the message on." },
  { title: "The PC works it out", time: 5200, text: () => "For every square metre the program asks: would a badge right here hear this? After one anchor many places still fit. With each further anchor fewer are left." },
  { title: "You see it", time: 3800, text: (v, o) => `The dashboard shows the spot, the area and a circle for how far off it may be. Here it is ${far(o.off)} off. If that role may not be there, the manager gets a quiet alert.` },
];
const ease = p => p < .5 ? 2 * p * p : 1 - (2 - 2 * p) ** 2 / 2, part = (p, a, b) => Math.min(1, Math.max(0, (p - a) / (b - a)));

export class Stage {
  // room: { width, depth } in metres; areas: [{ name, points: [[x, y] in metres] }]; hub, pc: [x, y]; told(step, p, text, now): called as it moves
  constructor({ room, areas, hub, pc, told }) {
    Object.assign(this, { room, areas, hub, pc, told, step: 0, p: 0, playing: !still.matches, every: 10, height: 3, anchors: [], me: { x: room.width * .4, y: room.depth * .6, facing: -.6 } });
    const names = ["floor", "heat", "zones", "shell", "waves", "lines", "gear", "walls", "guess", "person", "post"];
    for (const n of names) this[n] = s("g");
    this.el = s("svg", { class: "stage", role: "group", "aria-label": "The lab from above" }, ...names.map(n => this[n]));
    this.size = Math.max(1, Math.sqrt(room.width * room.depth / 170)); this.cells = [];
    const nx = Math.ceil(room.width / this.size - .01), ny = Math.ceil(room.depth / this.size - .01);
    for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) this.cells.push([(i + .5) * room.width / nx, (j + .5) * room.depth / ny]);
    this.heat.append(...this.cells.map(([x, y]) => s("rect", { x: (x - room.width / nx / 2) * U, y: (y - room.depth / ny / 2) * U, width: room.width / nx * U, height: room.depth / ny * U, class: "cell", "fill-opacity": 0 })));
    this.boxes = [...this.heat.children];
    this.drag();
    this.sized = new ResizeObserver(() => this.build()); this.sized.observe(this.el);
    this.seen = new IntersectionObserver(([e]) => { this.visible = e.isIntersecting; if (this.visible) this.run(); }); this.seen.observe(this.el);
  }
  leave() { this.gone = true; this.sized.disconnect(); this.seen.disconnect(); }

  // ---------- what stays where it is ----------
  build() {
    const { width, depth } = this.room, wide = this.el.getBoundingClientRect().width || 1000, side = 18, top = 40, grow = Math.min(1.35, Math.max(1, wide / 900)), px = this.px = width * U / Math.max(100, wide - 2 * side * grow) * grow;      // px: one screen pixel, a little more on a big screen
    const w = width * U + 2 * side * px, high = depth * U + (top + 16) * px;
    this.el.setAttribute("viewBox", `${-side * px} ${-top * px} ${w} ${high}`); this.el.style.aspectRatio = `${w} / ${high}`;
    const every = wide / width > 26 ? 1 : wide / width > 14 ? 2 : 5, tape = -20 * px, word = (x, y, text, more = {}) => s("text", { x, y, "font-size": 12 * px, "text-anchor": "middle", class: "note", ...more }, text);
    this.floor.replaceChildren(s("rect", { width: width * U, height: depth * U, class: "ground" }), s("line", { x1: 0, x2: width * U, y1: tape, y2: tape, class: "tape" }),
      ...Array.from({ length: Math.floor(width) + 1 }, (_, m) => s("line", { x1: m * U, x2: m * U, y1: tape, y2: tape + (m % every ? 4 : 8) * px, class: "tape" })),
      ...Array.from({ length: Math.floor(width / every) + 1 }, (_, i) => word(i * every * U, tape - 5 * px, i * every === 0 ? "0 m" : i * every)));
    this.shell.replaceChildren(s("rect", { width: width * U, height: depth * U, class: "shell" }));
    this.zones.replaceChildren(...this.areas.map(a => s("polygon", { points: a.points.map(([x, y]) => `${x * U},${y * U}`).join(" "), class: "part" })), ...this.areas.map(a => {
      const x = Math.min(...a.points.map(q => q[0])), y = Math.min(...a.points.map(q => q[1])), room = Math.max(...a.points.map(q => q[0])) - x;
      return room * U / px > a.name.length * 7 + 14 ? word(x * U + 7 * px, y * U + 30 * px, a.name, { "text-anchor": "start", class: "note strong" }) : null;
    }).filter(Boolean));
    const sign = ([x, y], kind, title) => s("g", { transform: `translate(${x * U} ${y * U})`, class: "gearicon" }, s("circle", { r: 15 * px, class: "plate" }), s("path", { d: ART[kind], transform: `scale(${11 * px})`, class: `art ${kind}` }), s("title", {}, title));
    this.hubring = s("circle", { cx: this.hub[0] * U, cy: this.hub[1] * U, class: "wave sent" }); this.pcring = s("circle", { cx: this.pc[0] * U, cy: this.pc[1] * U, class: "wave sent" });
    this.gear.replaceChildren(this.hubring, this.pcring, sign(this.hub, "gateway", "The one LoRaWAN gateway"), sign(this.pc, "pc", "The PC with this program"));
    this.letter = mail(px * 1.3); this.post.replaceChildren(this.letter);
    const big = this.big = Math.max(.52 * U, 26 * px);
    this.ear = s("circle", { r: big, class: "ear" });
    this.body = s("g", {}, s("ellipse", { rx: big * .3, ry: big * .5, class: "shoulders" }), s("circle", { r: big * .24, class: "head" }), s("rect", { x: big * .25, y: -big * .1, width: big * .14, height: big * .2, rx: px, class: "badge" }));
    this.person.replaceChildren(this.ear, s("circle", { r: Math.max(big, 24 * px), fill: "transparent" }), this.body);
    this.circle = s("circle", { class: "maybe" }); this.link = s("line", { class: "off" });
    this.dot = s("g", {}, s("circle", { r: 7.5 * px, class: "core" }), this.tag = s("g", {}, s("rect", { x: 13 * px, y: -11 * px, width: 40 * px, height: 22 * px, rx: 4 * px }), s("text", { x: 33 * px, y: 4.5 * px, "font-size": 13 * px, "text-anchor": "middle" }, "Hari")));
    this.guess.replaceChildren(this.circle, this.link, this.dot);
    this.hang(); this.think(); this.show();
  }
  hang() {              // the anchors, moved to where the chosen layout has them
    const { px } = this, r = 11 * px;
    while (this.walls.childElementCount > this.anchors.length) { this.walls.lastChild.remove(); this.waves.lastChild.remove(); }
    this.anchors.forEach(([x, y], i) => {
      let g = this.walls.children[i];
      if (!g) { g = s("g", { class: "caller" }); this.walls.append(g); this.waves.append(s("circle", { class: "wave" })); }
      g.replaceChildren(hexagon(r, { class: "gw" }), s("text", { y: 4 * px, "font-size": 11.5 * px, "text-anchor": "middle" }, i + 1), s("title", {}, `Anchor ${i + 1}: ${x.toFixed(2)} m from the left`));
      g.style.transform = `translate(${x * U}px, ${y * U}px)`;
    });
  }
  set(what) { Object.assign(this, what); if (this.px) { this.hang(); this.think(); this.show(); } }

  // ---------- what the badge hears, and what follows from it ----------
  hear() {
    const { me } = this;
    return this.anchors.map(([x, y], i) => {
      const dx = x - me.x, dy = y - me.y, body = 3.5 * (1 - Math.cos(Math.atan2(dy, dx) - me.facing)), odd = 3 * Math.sin(1.7 * me.x + 2.3 * i) * Math.cos(1.3 * me.y + 1.1 * i);
      return { i, x, y, rssi: Math.round(this.loud(x, y, me.x, me.y) + 3.5 - body + odd) };
    }).filter(a => a.rssi > -95).sort((a, b) => b.rssi - a.rssi);
  }
  loud(x, y, u, v) { return AT_1M - 3.5 - LOSS * Math.log10(Math.max(.5, Math.hypot(x - u, y - v, this.height - BADGE))); }
  think() {             // for every square: how well does it fit, after one anchor, after two, ...
    const heard = this.heard = this.hear().slice(0, 5), sum = this.cells.map(() => 0);
    this.fits = heard.map(a => {
      this.cells.forEach(([x, y], c) => { sum[c] -= Math.min(9, ((a.rssi - this.loud(a.x, a.y, x, y)) / UNSURE) ** 2 / 2); });
      const best = Math.max(...sum); return sum.map(v => Math.exp(v - best));
    });
    const last = this.fits.at(-1) || this.cells.map(() => 1), all = last.reduce((a, b) => a + b, 0), mean = i => last.reduce((a, f, c) => a + f * this.cells[c][i], 0) / all;
    const at = this.at = [mean(0), mean(1)];
    this.radius = Math.max(.7, Math.sqrt(last.reduce((a, f, c) => a + f * ((this.cells[c][0] - at[0]) ** 2 + (this.cells[c][1] - at[1]) ** 2), 0) / all));
    this.off = Math.hypot(at[0] - this.me.x, at[1] - this.me.y);
    this.lines.replaceChildren(...heard.flatMap(a => {
      const mid = [a.x + (this.me.x - a.x) * .42, a.y + (this.me.y - a.y) * .42];
      return [s("g", {}, s("line", { x1: a.x * U, y1: a.y * U, x2: this.me.x * U, y2: this.me.y * U, class: "heardline", "stroke-width": Math.max(1.2, (100 + a.rssi) / 8) }),
        s("text", { x: mid[0] * U, y: mid[1] * U + 4 * this.px, "font-size": 12 * this.px, "stroke-width": 3 * this.px, "text-anchor": "middle", class: "sign" }, a.rssi), s("circle", { r: 4 * this.px, class: "drop" }))];
    }));
    this.k = null;
  }
  area() { return this.areas.find(a => inside(this.at[0], this.at[1], a.points)); }

  // ---------- one moment of the story: step and how far into it (0 to 1) ----------
  show() {
    if (!this.px) return;
    const { step, p, px, me, held } = this, near = held || step === 1, put = (el, [x, y], more = "") => { el.style.transform = `translate(${x * U}px, ${y * U}px) ${more}`; };
    put(this.body, [me.x, me.y], `rotate(${me.facing}rad)`); put(this.ear, [me.x, me.y]); this.person.lastChild.previousSibling.style.transform = `translate(${me.x * U}px, ${me.y * U}px)`;
    const calling = !held && step < 2 && (this.playing || p < 1);
    [...this.waves.children].forEach((c, i) => {
      const [x, y] = this.anchors[i], q = (p * STEPS[step].time / 1800 + i * .37) % 1; c.style.opacity = calling ? (1 - q) * .75 : 0;
      if (calling) { c.setAttribute("cx", x * U); c.setAttribute("cy", y * U); c.setAttribute("r", (.25 + q * 2.6) * U); }
    });
    this.ear.style.opacity = near ? 1 : 0; if (near) this.ear.setAttribute("r", this.big * (1.05 + .12 * Math.sin(p * 40)));
    // lines from the anchors, one after the other
    const k = held ? this.heard.length : step === 3 ? Math.min(this.heard.length, Math.floor(part(p, .04, .86) * this.heard.length) + 1) : this.heard.length;
    [...this.lines.children].forEach((g, i) => {
      const from = .08 + i * .1, q = near ? held ? 1 : part(p, from, from + .3) : 1, on = near ? q > 0 ? .9 : 0 : step === 2 ? .2 : step === 3 ? i === k - 1 ? .95 : i < k ? .25 : 0 : 0;
      g.style.opacity = on;
      const drop = g.lastChild, a = this.heard[i], t = held ? 0 : q; drop.style.opacity = !held && step === 1 && q > 0 && q < 1 ? 1 : 0;
      put(drop, [a.x + (me.x - a.x) * t, a.y + (me.y - a.y) * t]); g.children[1].style.opacity = near ? q === 1 ? 1 : 0 : step === 3 && i === k - 1 ? 1 : 0;
    });
    // the message: badge, gateway, PC
    const a = ease(part(p, .05, .5)), b = ease(part(p, .56, .92)), from = b > 0 ? this.hub : [me.x, me.y], to = b > 0 ? this.pc : this.hub, t = b > 0 ? b : a;
    this.letter.style.opacity = !held && step === 2 && p < .96 ? 1 : 0; put(this.letter, [from[0] + (to[0] - from[0]) * t, from[1] + (to[1] - from[1]) * t]);
    for (const [ring, x, y] of [[this.hubring, .46, .72], [this.pcring, .9, 1]]) { const q = part(p, x, y), on = !held && step === 2 && q > 0 && q < 1; ring.style.opacity = on ? 1 - q : 0; ring.setAttribute("r", (15 + 26 * q) * px); }
    // the squares that fit
    const heat = held ? this.fits.length : step === 3 ? k : step === 4 ? -1 : 0;
    if (this.k !== heat) { this.k = heat; const f = this.fits[Math.abs(heat) === 1 && heat < 0 ? this.fits.length - 1 : heat - 1]; this.boxes.forEach((c, i) => c.setAttribute("fill-opacity", !heat || !f ? 0 : (f[i] * (heat < 0 ? .22 : .62)).toFixed(3))); }
    // the spot on the plan
    const found = held ? 1 : step === 4 ? 1 : step === 3 ? part(p, .88, 1) : 0;
    this.guess.style.opacity = found; put(this.dot, this.at); this.tag.style.opacity = held || step === 4 ? 1 : 0;
    put(this.circle, this.at); this.circle.setAttribute("r", this.radius * U * (.4 + .6 * found));
    this.link.style.opacity = step === 4 || held ? 1 : 0; for (const [n, v] of [["x1", this.at[0]], ["y1", this.at[1]], ["x2", me.x], ["y2", me.y]]) this.link.setAttribute(n, v * U);
    const here = found === 1 && (step === 4 || held) ? this.area() : null; [...this.zones.querySelectorAll("polygon")].forEach((z, i) => z.classList.toggle("on", this.areas[i] === here));
    const strong = this.heard[0];
    this.told(step, p, !held ? STEPS[step].text(this, this) : strong ? `Here the badge hears anchor ${strong.i + 1} best. The program's best guess is ${far(this.off)} off, in: ${this.area()?.name || "no area"}.` : "Here the badge hears no anchor.", this);
  }

  // ---------- time ----------
  run() {
    if (this.busy || this.gone) return;
    this.busy = true; let before = performance.now();
    const tick = t => {
      if (this.gone || !this.visible || !this.playing || !this.el.isConnected) { this.busy = false; return; }
      requestAnimationFrame(tick);
      if (t - before < 30) return;                    // about 30 pictures a second are enough, also for a slow PC
      const gone = Math.min(100, t - before); before = t;
      if (this.held || !this.px) return;
      this.p += gone / STEPS[this.step].time;
      if (this.p >= 1.12) { this.step = (this.step + 1) % STEPS.length; this.p = 0; }       // a short pause before the next step
      const { p } = this; this.p = Math.min(1, p); this.show(); this.p = p;
    };
    requestAnimationFrame(tick);
  }
  play(on = !this.playing) { this.playing = on; this.p = Math.min(1, this.p); if (on) { if (this.p === 1 && still.matches) this.p = 0; this.run(); } this.show(); }
  go(step) { this.step = step; this.p = this.playing ? 0 : 1; this.show(); }

  // ---------- dragging the person ----------
  drag() {
    const g = this.person, to = (x, y) => {
      const { me, room } = this, dx = x - me.x, dy = y - me.y;
      if (Math.hypot(dx, dy) > .06) { const want = Math.atan2(dy, dx), turn = Math.atan2(Math.sin(want - me.facing), Math.cos(want - me.facing)); me.facing += turn * .35; }
      me.x = Math.min(room.width - .3, Math.max(.3, x)); me.y = Math.min(room.depth - .3, Math.max(.3, y)); this.think(); this.show();
    };
    const at = e => { const q = new DOMPoint(e.clientX, e.clientY).matrixTransform(this.el.getScreenCTM().inverse()); return [q.x / U, q.y / U]; };
    Object.entries({ tabindex: 0, role: "button", class: "mover", "aria-label": "Somebody with a badge. Drag, or use the arrow keys, to move them around" }).forEach(([k, v]) => g.setAttribute(k, v));
    g.addEventListener("pointerdown", e => { this.held = true; g.setPointerCapture(e.pointerId); g.classList.add("held"); e.preventDefault(); this.show(); });
    g.addEventListener("pointermove", e => { if (this.held) to(...at(e)); });
    const drop = () => { if (!this.held) return; this.held = false; g.classList.remove("held"); this.step = this.playing ? 1 : 4; this.p = this.playing ? 0 : 1; this.show(); };
    g.addEventListener("pointerup", drop); g.addEventListener("pointercancel", drop);
    let later;
    g.addEventListener("keydown", e => {
      const way = { ArrowLeft: [-.5, 0], ArrowRight: [.5, 0], ArrowUp: [0, -.5], ArrowDown: [0, .5] }[e.key];
      if (!way) return;
      e.preventDefault(); this.held = true; to(this.me.x + way[0], this.me.y + way[1]); clearTimeout(later); later = setTimeout(drop, 1500);
    });
  }
}
