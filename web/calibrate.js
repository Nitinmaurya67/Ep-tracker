// How far does a signal reach? Measured with a tape and a badge, one gateway at a time.
import { S, h, s, put, api, reload, guard, field, pick, toast, table, store, mac, far, by, phone, word, wearable } from "./util.js";
const STEPS = [1, 2, 4, 8, 12, 16];
let main, gid, data, metres = 1, turned = false, seconds, was, shown;

export async function render(m, query) {
  main = m; was = shown = null; seconds ??= S.me.anchors ? 30 : 10;
  gid = new URLSearchParams(query).get("gateway") || gid;
  if (!by(S.cfg.gateways, gid)) gid = S.cfg.gateways[0]?.id;
  if (!gid) return put(main, h("div", { className: "page" }, h("h1", {}, "Signal and distance"), h("p", {}, word("Add a gateway on the "), h("a", { href: "#plan?mode=gateways" }, "Floor plan page"), " first.")));
  await load();
}
async function load() { data = await api("GET", `/api/gateways/${gid}/calibration`); show(); }
const again = async text => { await reload(); await load(); if (text) toast(text); };
const signal = (f, m) => f.at_1m - 10 * f.loss * Math.log10(Math.max(.1, Math.hypot(m, data.above)));
const reach = (f, rssi) => Math.sqrt(Math.max(0, 10 ** ((f.at_1m - rssi) / (5 * f.loss)) - data.above ** 2));
const words = f => `${f.at_1m.toFixed(1)} dBm at 1 m, loss ${f.loss.toFixed(2)}`;

function show() {
  const g = by(S.cfg.gateways, gid), { fit, used, rows } = data, best = fit || used;
  const wear = wearable(), last = store.get("badge");
  const badge = pick(wear.map(p => [p.badge, `${p.name} (${mac(p.badge)})`]), last, { onchange: e => store.set("badge", e.target.value) });
  const other = h("input", { type: "number", min: 0, max: 60, step: .1, value: metres, ariaLabel: "Distance in metres", onchange: e => { metres = Number(e.target.value); show(); } });
  const typed = h("input", { type: "number", min: -120, max: -10, step: .1, placeholder: "-68", ariaLabel: "Signal in dBm" });
  const count = m => rows.filter(r => r.metres === m).length;
  const use = (all, f) => guard(async () => { await api("PUT", `/api/gateways/${gid}/formula`, { ...f ? { at_1m: f.at_1m, loss: f.loss } : { at_1m: null }, all }); await again("Saved. The map uses it from now on."); });
  put(main, h("div", { className: "page wide" }, h("p", {}, h("a", { href: "#devices" }, "Back to devices")), h("h1", {}, "Signal and distance"),
    h("p", {}, `Optional. Every building weakens signals differently. Measuring one ${word("gateway")} with a tape shows how, and makes areas that are not taught yet more accurate.`),
    h("div", { className: "split" }, h("div", {},
      h("section", { className: "sheet pad" }, h("h2", {}, `${g.name}: signal by distance`), chart(), h("div", { className: "legend" },
        h("span", {}, key(s("circle", { cx: 14, cy: 7, r: 5, class: "m" })), word("Badge facing the gateway")), h("span", {}, key(s("circle", { cx: 14, cy: 7, r: 5, class: "m back" })), "Back turned"),
        fit && h("span", {}, key(s("line", { x1: 0, y1: 7, x2: 28, y2: 7, class: "fit" })), "New formula"), h("span", {}, key(s("line", { x1: 0, y1: 7, x2: 28, y2: 7, class: "used" })), "Formula in use")),
        h("p", { id: "point", className: "soft", role: "status" }, "Point at the chart to read a value.")),
      h("section", {}, h("h2", {}, "Measurements"), table(["#Metres", "#Signal", "Badge", "#Off by", ""], rows.map(r => [far(r.metres), `${r.rssi.toFixed(1)} dBm`, r.turned ? "Back turned" : "Facing", far(Math.abs(reach(best, r.rssi) - r.metres)),
        h("button", { className: "link", ariaLabel: `Remove ${far(r.metres)}`, onclick: guard(async () => { await api("DELETE", `/api/distances/${r.id}`); await again(); }) }, "Remove")]), "Nothing measured yet."))),
    h("div", { className: "panel" },
      h("section", {}, field(word("Gateway"), pick(S.cfg.gateways.map(x => [x.id, x.name]), gid, { onchange: guard(async e => { gid = e.target.value; await load(); }) }))),
      h("section", {}, h("h2", {}, "Measure"), h("ol", { className: "steps" }, h("li", {}, word("Mark a distance on the floor, from the point right below the gateway.")), h("li", {}, word("Stand there with the badge and record. Once facing the gateway, once with your back to it."), S.me.anchors && " Move the badge a little all the time: lying still, it reports too seldom.")),
        h("h3", {}, "Distance"), h("div", { className: "names" }, STEPS.map(m => h("button", { className: m === metres ? "main" : "", "aria-pressed": String(m === metres), onclick: () => { metres = m; show(); } }, `${m} m${count(m) ? ` (${count(m)})` : ""}`)), h("span", { className: "cell" }, "or", other, "m")),
        h("div", { className: "two" }, field("Badge", pick([[0, "Facing"], [1, "Back turned"]], Number(turned), { onchange: e => { turned = e.target.value === "1"; } })), field("Listen for", pick(S.me.anchors ? [[30, "30 seconds"], [60, "1 minute"], [90, "1½ minutes"]] : [[10, "10 seconds"], [30, "30 seconds"], [60, "1 minute"]], seconds, { onchange: e => { seconds = Number(e.target.value); } }))),
        wear.length ? [field("Badge you are holding", badge), h("p", { id: "hearing", className: "figure" }), h("div", { className: "row" }, h("button", { className: "main", id: "record", onclick: guard(async () => {
          await api("POST", "/api/distances", { gateway_id: gid, metres, turned, seconds, badge: badge.value }); }) }, `Record at ${far(metres)}`))] : h("p", { className: "warn" }, "Add a staff member with a badge and a written notice first."),
        h("details", {}, h("summary", {}, "Type a value instead"), h("form", { className: "row", onsubmit: guard(async e => { e.preventDefault(); await api("POST", "/api/distances", { gateway_id: gid, metres, turned, rssi: Number(typed.value) }); await again("Added"); }) }, typed, "dBm", h("button", {}, `Add at ${far(metres)}`)))),
      h("section", {}, h("h2", {}, "Result"), data.problem && h("p", { className: rows.length ? "warn" : "soft" }, data.problem),
        fit && h("p", {}, `New formula: ${words(fit)}. `, h("b", {}, `Typically ${far(fit.off)} off.`)),
        h("p", { className: "soft" }, `In use: ${words(used)}${used.off != null ? `, typically ${far(used.off)} off here` : ""}. ${{ measured: "It was measured with the tape.", taught: "It was worked out from the taught spots.", usual: "It is the usual value from published measurements." }[used.from]}`),
        h("div", { className: "row" }, fit && h("button", { className: "main", onclick: use(false, fit) }, word("Use for this gateway")), fit && h("button", { onclick: use(true, fit) }, word("Use for all gateways")), used.from === "measured" && h("button", { onclick: use(false) }, "Go back"))),
      h("section", {}, h("h2", {}, "Signal to metres"), table(["#Signal", "#Along the floor"], [-55, -60, -65, -70, -75, -80, -85, -90].map(r => [`${r} dBm`, reach(best, r) ? far(reach(best, r)) : "right below"])))))));
  update();
}
const key = art => s("svg", { width: 28, height: 14, viewBox: "0 0 28 14", class: "chart key", "aria-hidden": "true" }, art);

function chart() {
  const W = phone.matches ? 380 : 720, H = phone.matches ? 300 : 340, L = 52, R = 14, T = 12, B = 40, { rows, fit, used } = data, most = Math.max(16, ...rows.map(r => r.metres)) * 1.04;
  const values = [...rows.map(r => r.rssi), signal(fit || used, most), signal(fit || used, 0)], lo = Math.floor(Math.min(...values) / 10) * 10, hi = Math.ceil(Math.max(...values) / 10) * 10;
  const x = m => L + m / most * (W - L - R), y = v => T + (hi - v) / (hi - lo) * (H - T - B);
  const curve = (f, cls) => s("path", { class: cls, d: Array.from({ length: 81 }, (_, i) => `${i ? "L" : "M"}${x(i / 80 * most).toFixed(1)} ${y(Math.max(lo, Math.min(hi, signal(f, i / 80 * most)))).toFixed(1)}`).join("") });
  const cross = s("line", { class: "cross", y1: T, y2: H - B, visibility: "hidden" }), step = most > 40 ? 10 : most > 20 || phone.matches ? 4 : 2, up = [], along = [];
  for (let v = lo; v <= hi; v += 10) up.push(s("line", { class: "grid", x1: L, x2: W - R, y1: y(v), y2: y(v) }), s("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, v));
  for (let m = 0; m <= most; m += step) along.push(s("text", { x: x(m), y: H - B + 18, "text-anchor": "middle" }, m));
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Signal strength against distance. The table below has the same values." }, ...up, ...along,
    s("text", { x: (L + W) / 2, y: H - 4, "text-anchor": "middle" }, "Metres along the floor"), s("text", { x: 14, y: T + (H - T - B) / 2, "text-anchor": "middle", transform: `rotate(-90 14 ${T + (H - T - B) / 2})` }, "Signal in dBm"), cross,
    curve(used, "used"), fit && curve(fit, "fit"), ...rows.map(r => s("circle", { cx: x(r.metres), cy: y(r.rssi), r: 5.5, class: `m ${r.turned ? "back" : ""}` })));
  svg.addEventListener("pointermove", e => {
    const box = svg.getBoundingClientRect(), px = (e.clientX - box.left) / box.width * W, py = (e.clientY - box.top) / box.height * H, m = Math.max(0, Math.min(most, (px - L) / (W - L - R) * most));
    const near = rows.map(r => ({ r, off: Math.hypot(x(r.metres) - px, y(r.rssi) - py) })).sort((a, b) => a.off - b.off)[0], hit = near?.off < 24 && near.r, at = hit ? hit.metres : m;
    cross.setAttribute("x1", x(at)); cross.setAttribute("x2", x(at)); cross.setAttribute("visibility", "visible");
    document.getElementById("point").textContent = `At ${far(at)}: ${hit ? `measured ${hit.rssi.toFixed(1)} dBm ${hit.turned ? "with the back turned" : word("facing the gateway")}, ` : ""}${fit ? `new formula ${signal(fit, at).toFixed(0)} dBm, ` : ""}in use ${signal(used, at).toFixed(0)} dBm.`;
  });
  svg.addEventListener("pointerleave", () => cross.setAttribute("visibility", "hidden"));
  return svg;
}
export function update() {
  const rec = S.live?.recording, done = S.live?.recorded, el = document.getElementById("hearing"), go = document.getElementById("record");
  if (was && !rec && done?.kind === "distance") {
    was = null; navigator.vibrate?.(80);
    return done.ok ? again(`Recorded from ${done.signals} signals`) : toast(`Only ${done.signals} signals came in. Is it the right badge, and ${S.me.anchors ? "does it hear this anchor" : "is the gateway online"}?`, true);
  }
  was = rec?.kind === "distance" ? rec : null;
  if (el) { el.textContent = was ? `${was.left} s left, ${was.signals} signals` : ""; el.hidden = !was; }
  if (go) go.disabled = !!rec;
}
