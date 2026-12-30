// The Guide page of the lab: how anchors, badges, the one gateway and this program work together, to look at and to try, and how to set it up.
import { S, h, put, fresh, guard, pick, table, zone, minutes, wearable, phone, stamp } from "./util.js";
import { Stage, STEPS } from "./stage.js";
import { heights } from "./heights.js";
import { anchorSteps, badgeSteps } from "./phone.js";
import { spread, onWalls, room, PATTERNS } from "./spread.js";

// By seconds between two reports of a badge that moves: metres off, right area in %, seconds until an alert. From tests/evaluate_lab.py for a room of 22 x 7 m
// with 8 anchors, badges that name five of them and report once a minute when they lie still, 12 rounds with people who change place every 30 to 90 s.
const EVERY = [10, 30, 60], SIMULATED = { 10: { off: 1.9, right: 67, alert: 29 }, 30: { off: 3.1, right: 51, alert: 66 }, 60: { off: 4.5, right: 38 } };
let stage, side, chosen, steps, setup, bars, result, tape, says, playing, numbers, badges, hangs = [], high = 3;

export function render(main) {
  const size = room(), plan = S.cfg.plans.find(p => p.id === S.plan), mine = list => list.filter(x => x.plan_id === S.plan), place = d => [d.x * size.width, d.y * size.depth];
  const have = mine(S.cfg.gateways).length, gear = kind => mine(S.cfg.equipment).find(e => e.kind === kind);
  chosen ??= { count: [6, 8, 10].includes(have) ? have : 8, pairs: 0, every: EVERY.reduce((a, b) => Math.abs(b - S.cfg.settings.report_every_s) < Math.abs(a - S.cfg.settings.report_every_s) ? b : a) };
  says = h("p", { className: "says" }, h("b"), h("span")); steps = h("ol", { className: "story" }); bars = h("ul", { className: "plain bars" }); result = h("div"); tape = h("div"); setup = h("section");
  playing = h("button", { className: "main", onclick: () => { stage.play(); label(); } });
  stage = new Stage({ room: size, areas: S.cfg.zones.filter(z => z.plan_id === S.plan).map(z => ({ name: z.name, points: z.points.map(([x, y]) => [x * size.width, y * size.depth]) })),
    hub: gear("gateway") ? place(gear("gateway")) : [1, size.depth - .6], pc: gear("pc") ? place(gear("pc")) : [Math.min(5.6, size.width * .8), size.depth - .6], told: moment });
  side = heights(Math.min(size.width, size.depth), v => { high = v; });
  numbers = anchorSteps(() => chosen.count, n => hangs[n - 1] || ""); badges = badgeSteps(() => chosen.count);
  put(steps, STEPS.map((x, i) => h("li", {}, h("button", { ariaLabel: `Step ${i + 1}: ${x.title}`, onclick: () => { stage.go(i); label(); } }, h("span", {}, `${i + 1}. ${x.title}`), h("i")))));
  main.append(h("div", { className: "page wide guide" }, h("h1", {}, "How the lab finds a badge"),
    h("p", {}, "The anchors on the walls call, the badge listens, one gateway passes it on. Drag the person around, or press a step."),
    h("section", { className: "sheet scene" }, stage.el, says, h("div", { className: "bar" }, playing, steps)),
    h("div", { className: "cols" },
      h("section", {}, h("h2", {}, "What the badge hears"), bars, h("p", { className: "soft" }, "Signal in dBm: the closer to zero, the stronger. The signals in this picture are invented. Real ones are on the ", h("a", { href: "#live" }, "Live page"), ".")),
      h("section", {}, h("h2", {}, "Try another layout"), h("div", { className: "two" }, choice("Anchors", [6, 8, 10].map(n => [n, n]), "count"), choice("Moving badge reports every", EVERY.map(n => [n, `${n} s`]), "every")),
        h("label", {}, h("span", {}, "Where on the walls"), pick(PATTERNS, chosen.pairs, { onchange: e => { chosen.pairs = Number(e.target.value); changed(); } })), result)),
    h("section", {}, h("h2", {}, "How high, and why on both walls?"), h("p", {}, "A body weakens the signal a lot. Slide the anchors up and down, drag the people, and click somebody to turn them round."),
      h("div", { className: "cols first" }, h("div", { className: "sheet scene" }, side.svg, h("div", { className: "bar" }, side.slide)), h("div", {}, side.says, h("p", {}, "Whichever way somebody faces, their own body hides the wall behind them. That is why anchors hang on both.")))),
    h("div", { className: "cols" }, h("section", {}, h("h2", {}, "Tape measure list"), tape), setup),
    numbers.el, badges.el,
    h("section", {}, h("h2", {}, "What you need"), table(["What", "How many", "What it does"], [
      ["MOKO L04 anchor", "One for each place in the list", "Only calls out its number. Runs on its own battery."],
      ["Phone and a small magnet", "One of each", "The magnet switches the anchors on. MOKO's app BeaconX Pro sets up the anchors, the app MKLoRa the badges."],
      ["Badge that listens and sends by LoRaWAN", "One for each person or item", "Hears the anchors and reports them. Of MOKO's badges the LW006 fits best: it can be charged. The LW004-PB can too. The LW008-MT has a battery that cannot be charged, made for a few reports a day. The M4 badges of the resort only call, like the anchors, so the two would never hear each other."],
      ["LoRaWAN gateway", "One", "Passes the reports on. In India it has to be one for the IN865 band."],
      ["PC", "One", "Runs a LoRaWAN network server, for example ChirpStack, and this program."]]))));
  changed(); label(); update();
}
export function leave() { stage?.leave(); side?.leave(); stage = side = null; }
export function update() { if (stage && S.live) checklist(); }

const label = () => { playing.textContent = stage.playing ? "Pause" : "Play"; };
function choice(name, options, key) {
  const box = h("div", { className: "seg", role: "group", ariaLabel: name });
  box.append(...options.map(([v, t]) => h("button", { type: "button", "aria-pressed": String(v === chosen[key]), onclick: e => {
    chosen[key] = v; for (const b of box.children) b.setAttribute("aria-pressed", String(b === e.currentTarget)); changed(); } }, t)));
  return h("div", { className: "choice" }, h("span", {}, name), box);
}
function moment(step, p, text, now) {        // called for every picture: only touch what changes
  if (says.lastChild.textContent !== text) { says.lastChild.textContent = text; says.firstChild.textContent = `${step + 1}. ${STEPS[step].title}`; }
  [...steps.children].forEach((li, i) => {
    const b = li.firstChild; if (b.ariaCurrent !== (i === step ? "step" : null)) b.ariaCurrent = i === step ? "step" : null;
    b.lastChild.style.transform = `scaleX(${i < step ? 1 : i === step ? p : 0})`;
  });
  fresh(bars, now.heard.map(a => [a.i, a.rssi]), () => now.heard.map(a => h("li", {}, h("span", {}, `Anchor ${a.i + 1}`), h("span", { className: "gauge" }, h("i", { style: { width: `${Math.max(3, (a.rssi + 95) / 40 * 100)}%` } })), h("span", { className: "n" }, a.rssi))));
}

// ---------- another number of anchors, another pattern ----------
const same = spots => { const { width, depth } = room(), have = S.cfg.gateways.filter(g => g.plan_id === S.plan); return have.length === spots.length && spots.every(([x, y]) => have.some(g => Math.hypot(g.x * width - x, g.y * depth - y) < .06)); };
// Wherever somebody stands: how far is the fourth-closest anchor at most?
function fourth(spots, width, depth) {
  let most = 0;
  for (let x = 0; x <= width; x += .5) for (let y = 0; y <= depth; y += .5) most = Math.max(most, spots.map(a => Math.hypot(a[0] - x, a[1] - y)).sort((a, b) => a - b)[3]);
  return most;
}
function changed() {
  const { width, depth } = room(), spots = onWalls(chosen.count, chosen.pairs, width, depth), across = depth > width, there = same(spots);
  stage.set({ anchors: spots, every: chosen.every });
  const known = Math.abs(Math.max(width, depth) - 22) < 1.2 && Math.abs(Math.min(width, depth) - 7) < .6, t = known && SIMULATED[chosen.every], reach = fourth(spots, width, depth), broken = Math.max(...spots.map((_, i) => fourth(spots.filter((_, j) => j !== i), width, depth)));
  put(result, h("p", {}, h("b", {}, `Wherever you stand, four anchors are within ${reach.toFixed(0)} m.`), ` If one fails, within ${broken.toFixed(0)} m. The closer, the clearer the difference between two places.`),
    t && h("p", {}, h("b", {}, `Right area ${t.right}% of the time, typically ${t.off} m off,`), ` with a report every ${chosen.every} s. `, t.alert ? `An alert comes about ${t.alert} s after entering, and shorter visits often bring none.` : "Too slow for alerts.",
      chosen.every > 10 ? " Somebody can cross the whole room between two reports." : " MOKO's badges cannot report more often."),
    t && h("p", {}, "In the simulation eight anchors did a little better than six (67% against 60%) and as well as ten (68%)."),
    t && h("p", { className: "soft" }, "Time and accuracy are simulated, with invented signals and people who change place about every minute. Only the walk test in the real lab tells how good it is."),
    h("button", { disabled: there, onclick: guard(async () => { if (await spread({ ...chosen, height: high })) changed(); }) }, there ? "This is the layout on your plan" : "Put this layout on the plan"));
  const rows = spots.map(([x, y], i) => [`Anchor ${i + 1}`, across ? x < width / 2 ? "Left wall" : "Right wall" : y < depth / 2 ? "Top wall" : "Bottom wall", `${(across ? y : x).toFixed(2)} m`, `1-${i + 1}`]);
  put(tape, h("p", {}, `Measure along the wall from the ${across ? "upper" : "left"} corner, as on the plan. ${across ? "Upper" : "Left"} stays the same for both walls.`), table(["Anchor", "Wall", "#From the corner", "Label"], rows), h("p", { className: "soft gap" }, `On each wall one every ${(2 * Math.max(width, depth) / (2 * Math.ceil(spots.length / 2))).toFixed(2)} m, all at the same height, about 3 m.`));
  hangs = rows.map(([, wall, along]) => `It goes on the ${wall.toLowerCase()}, ${along} from the ${across ? "upper" : "left"} corner.`); numbers.draw(); badges.draw();
}

// ---------- what is done already ----------
function checklist() {
  const on = S.live.gateways, anchors = S.cfg.gateways, numbered = anchors.filter(g => g.mac).length, heard = anchors.filter(g => g.mac && on.find(x => x.id === g.id)?.online).length;
  const need = Object.values(S.cfg.spots_needed).reduce((a, b) => a + b, 0), have = Object.entries(S.cfg.spots_needed).reduce((a, [z, n]) => a + Math.min(n, S.cfg.spots.filter(t => t.zone_id === Number(z) && !t.missing.length).length), 0);
  const wear = wearable().length, test = S.cfg.tests[0], count = test && Object.values(test.result).reduce(([n, ok], r) => [n + r[0], ok + r[1]], [0, 0]);
  const weak = count?.[0] ? Object.entries(test.result).filter(([, r]) => r[0] && r[1] < .8 * r[0]).map(([name]) => name) : null;
  const list = [
    [anchors.length && numbered === anchors.length, "Set up the anchors and stick them on the walls", `${numbered} of ${anchors.length} entered.`, "The phone below shows each step. Then enter the address of every anchor on the plan.", ["#plan?mode=gateways", "Enter the addresses"]],
    [S.live.hub.last, "Connect the gateway", S.live.hub.last ? "Reports are coming in." : "Nothing has come in yet.", "Its network server sends the reports to an address of this program.", ["#devices", "See the address"]],
    [wear, "Set up the badges and add people", `${wear} ready.`, "The second phone below shows the settings. Add people with the date of the written notice: without it nobody is tracked.", ["#staff", "Open Staff"]],
    [numbered && heard === anchors.length, "Check that every anchor is heard", `${heard} of ${anchors.length} heard.`, "Walk once along both walls with a badge.", ["#devices", "Open Devices"]],
    [count?.[0], "Do the walk test", count?.[0] ? `${Math.round(100 * count[1] / count[0])}% right on ${stamp(test.ts)}.` : "Not done yet.", "It shows how good the lab really is.", ["#plan?mode=accuracy", "Start"]],
    [weak && !weak.length || have >= need && need, "Teach only what stays weak", !weak ? "The walk test shows where." : weak.length ? `Below 80%: ${weak.join(", ")}.` : "No area is below 80%.", `Meanwhile the lab trains itself. All ${need} spots would take about ${minutes(need)} minutes.`, ["#plan?mode=accuracy", "Teach"]]];
  fresh(setup, list.map(x => [!!x[0], x[2]]), () => [h("h2", {}, "Set it up"), h("ol", { className: "plain todo" }, list.map(([done, what, how, why, [href, go]], i) => h("li", { className: done ? "done" : "" }, h("i", { ariaHidden: "true" }, done ? "✓" : i + 1),
    h("div", {}, h("b", {}, what), h("p", {}, h("span", { className: done ? "good" : "warn" }, how), ` ${why}`)), h("a", { href }, go))))]);
}
