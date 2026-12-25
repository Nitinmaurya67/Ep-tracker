// The second picture on the Guide page: the room from the side. How high should the anchors hang, and why on both walls?
import { h, s, put, far } from "./util.js";
import { hexagon } from "./map.js";
const U = 100, CEILING = 4, TALL = 1.7, BADGE = 1.2, HALF = .17;      // units per metre; metres

export function heights(depth, onheight) {
  let high = 3, held = null;
  const people = [{ x: depth * .22, way: 1 }, { x: depth * .5, way: -1 }, { x: depth * .78, way: 1 }];
  const svg = s("svg", { class: "stage side", role: "group", "aria-label": "The lab from the side" }), says = h("div", { className: "says" });
  const slide = h("input", { type: "range", min: 1, max: 3.9, step: .1, value: high, ariaLabel: "Height of the anchors in metres", oninput: e => { high = Number(e.target.value); draw(); } }), read = h("b");
  let px = 1;
  // Does the straight line from an anchor to somebody's badge go through a body? Whose?
  const inWay = (ax, who) => {
    const bx = who.x + who.way * HALF, level = x => BADGE + (high - BADGE) * (x - bx) / (ax - bx), lo = Math.min(ax, bx), up = Math.max(ax, bx);
    return people.find(o => [o.x - HALF * .9, o.x + HALF * .9].some(x => x > lo && x < up && level(x) < TALL));
  };
  function draw() {
    const wide = svg.getBoundingClientRect().width || 600, side = 20, w0 = depth * U; px = w0 / Math.max(100, wide - 2 * side);
    const box = [-side * px, -10 * px, w0 + 2 * side * px, CEILING * U + 28 * px]; svg.setAttribute("viewBox", box.join(" ")); svg.style.aspectRatio = `${box[2]} / ${box[3]}`;
    const y = m => (CEILING - m) * U, note = (x, at, text, more = {}) => s("text", { x, y: at, "font-size": 12 * px, "text-anchor": "middle", class: "note", ...more }, text);
    let clear = 0, own = 0, others = 0;
    const lines = people.flatMap(p => [0, depth].map(ax => {
      const by = inWay(ax, p); if (!by) clear++; else if (by === p) own++; else others++;
      return s("line", { x1: ax * U, y1: y(high), x2: (p.x + p.way * HALF) * U, y2: y(BADGE), class: by ? "sight blocked" : "sight" });
    }));
    const body = (p, i) => s("g", { transform: `translate(${p.x * U} ${y(0)}) scale(${p.way} 1)`, class: "mover", tabindex: 0, role: "button", "data-i": i, "aria-label": `Person ${i + 1}. Arrow keys move, Enter turns round` },
      s("rect", { x: -.3 * U, y: -1.8 * U, width: .6 * U, height: 1.8 * U, fill: "transparent" }), s("rect", { x: -HALF * .75 * U, y: -1.42 * U, width: HALF * 1.5 * U, height: 1.42 * U, rx: .1 * U, class: "shoulders" }),
      s("circle", { cy: -1.56 * U, r: .14 * U, class: "head" }), s("rect", { x: HALF * .62 * U, y: -(BADGE + .07) * U, width: Math.max(.08 * U, 4 * px), height: Math.max(.14 * U, 7 * px), rx: px, class: "badge" }));
    const anchor = x => s("g", { transform: `translate(${x * U} ${y(high)})`, class: "caller up" }, s("circle", { r: 20 * px, fill: "transparent" }), hexagon(11 * px, { class: "gw" }), s("circle", { r: 3.5 * px, class: "gwdot" }));
    const active = document.activeElement?.dataset?.i;
    svg.replaceChildren(s("rect", { width: w0, height: CEILING * U, class: "ground" }), ...[1, 2, 3].flatMap(m => [s("line", { x1: 0, x2: w0, y1: y(m), y2: y(m), class: "level" }), note(18 * px, y(m) + 14 * px, `${m} m`, { "text-anchor": "start" })]),
      s("path", { d: `M0 0V${y(0)}H${w0}V0`, class: "side-wall" }), ...lines, ...people.map(body), anchor(0), anchor(depth), note(w0 / 2, y(0) + 16 * px, `${depth.toFixed(depth % 1 ? 1 : 0)} m from wall to wall`));
    if (active != null) svg.querySelector(`[data-i="${active}"]`)?.focus();
    read.textContent = far(high);
    put(says, h("p", { className: "figure" }, `${clear} of 6 lines are clear`),
      h("p", {}, [others > 0 && `${others} ${others === 1 ? "goes" : "go"} through somebody else.`, own > 0 && `${own} ${own === 1 ? "goes" : "go"} through the wearer's own body.`].filter(Boolean).join(" ") || "Nobody stands in the way."),
      h("p", {}, high < 2.2 ? "Too low. Whoever stands in between blocks the signal, and hands and trolleys reach the anchor." : high <= 3.4 ? "A good height: over most heads, and still near enough that the signal says how far away you are." : "High up fewer people are in the way. But close to the wall the signal now changes little from one step to the next."));
    onheight?.(high);
  }
  const at = e => { const q = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse()); return [q.x / U, CEILING - q.y / U]; };
  let moved, from;
  svg.addEventListener("pointerdown", e => {
    const g = e.target.closest(".mover"), a = e.target.closest(".up");
    if (!g && !a) return;
    held = g ? people[g.dataset.i] : "height"; moved = false; from = e.clientX; svg.setPointerCapture(e.pointerId); e.preventDefault();
  });
  svg.addEventListener("pointermove", e => {
    if (!held) return;
    const [x, y] = at(e);
    if (held === "height") { high = Math.round(10 * Math.min(3.9, Math.max(1, y))) / 10; slide.value = high; } else { if (!moved && Math.abs(e.clientX - from) < 4) return; moved = true; held.x = Math.min(depth - .4, Math.max(.4, x)); }
    draw();
  });
  svg.addEventListener("pointerup", () => { if (held && held !== "height" && !moved) held.way *= -1; held = null; draw(); });
  svg.addEventListener("pointercancel", () => { held = null; });
  svg.addEventListener("keydown", e => {
    const p = people[e.target.closest(".mover")?.dataset.i]; if (!p) return;
    if (e.key === "Enter" || e.key === " ") p.way *= -1; else if (e.key === "ArrowLeft") p.x = Math.max(.4, p.x - .2); else if (e.key === "ArrowRight") p.x = Math.min(depth - .4, p.x + .2); else return;
    e.preventDefault(); draw();
  });
  const watch = new ResizeObserver(draw); watch.observe(svg);
  return { svg, says, slide: h("label", { className: "slide" }, h("span", {}, "Height of the anchors"), slide, read), leave: () => watch.disconnect() };
}
