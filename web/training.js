// Self-training: how far the next round is, how the last ones went, and the switch. Part of Floor plan, Accuracy. See tracker/learn.py.
import { S, h, s, api, guard, put, fresh, confirmBox, stamp, word } from "./util.js";
import { changed } from "./bench.js";

export const section = () => h("section", { id: "training" }, h("h2", {}, "Self-training"), h("div"), h("div"), h("div"));

const better = gain => `${Math.abs(Math.round(100 * (Math.exp(gain) - 1)))}%`;
// One bar for each round, as high as its gain. Kept ones are filled. The one in the making fills up from below.
function rounds(t) {
  const n = 12, w = 22, high = 56, top = Math.max(.05, ...t.rounds.map(r => r[1])), last = t.rounds.slice(-n + 1), x = i => i * w + 3;
  const bars = last.map(([ts, gain, kept], i) => { const tall = Math.max(3, high * Math.max(0, gain) / top);
    return s("rect", { x: x(i), y: high - tall, width: w - 6, height: tall, rx: 2, class: kept ? "kept" : "not" }, s("title", {}, `${stamp(ts)}: ${kept ? `predicts ${better(gain)} better, kept` : "not clearly better, thrown away"}`)); });
  return s("svg", { viewBox: `0 0 ${n * w} ${high + 2}`, class: "rounds", role: "img", "aria-label": `${last.length} rounds, ${last.filter(r => r[2]).length} of them kept` },
    s("line", { x1: 0, x2: n * w, y1: high + .5, y2: high + .5 }), ...bars,
    s("g", { class: t.busy ? "next busy" : "next" }, s("rect", { x: x(last.length), y: 0, width: w - 6, height: high, rx: 2 }), s("rect", { x: x(last.length), y: 0, width: w - 6, height: high, rx: 2, class: "fill" })));
}
export function update() {
  const box = document.getElementById("training");
  if (!box || !S.live) return;
  const t = S.live.training?.[S.plan], [head, chart, foot] = [...box.children].slice(1), pair = S.me.anchors ? "badge" : "gateway";
  fresh(head, [!!t], () => [h("label", { className: "tick" }, h("input", { type: "checkbox", checked: !!t, onchange: guard(async e => { await api("PUT", "/api/learning", { on: e.target.checked }); await changed(e.target.checked ? "Self-training is on" : "Self-training is off"); }) }), h("span", {}, "Get better by itself")),
    h("p", { className: "soft" }, `While people work, the system guesses what each ${pair} will hear next, and compares. From its mistakes it corrects its map of the signals. A corrected map is kept only if it guesses signals it has not seen before clearly better.`)]);
  chart.hidden = foot.hidden = !t;
  if (!t) return;
  fresh(chart, [t.rounds, t.busy, S.plan], () => rounds(t));
  const part = t.busy ? 1 : t.have / t.need;
  chart.querySelector(".fill")?.setAttribute("transform", `translate(0 ${(1 - part) * 56}) scale(1 ${part})`);
  const kept = t.rounds.filter(r => r[2]);
  fresh(foot, [t.have, t.busy, t.looks], () => [
    h("p", {}, t.busy ? "Learning and checking now…" : t.have < t.need ? `Next round: ${t.have} of ${t.need} signals collected.` : "Enough signals. The next round starts soon."),
    t.rounds.length > 0 && h("p", { className: "soft" }, "One bar for each round, as high as its gain. Filled: kept. Dashed: thrown away."),
    t.looks > 0 && h("p", { className: "soft" }, `Learned from ${t.looks.toLocaleString()} signals so far. `, kept.length ? `The latest map that was kept predicted new signals ${better(kept.at(-1)[1])} better than the one before. ` : "Nothing was clearly better than the map in use, so nothing was changed. ",
      h("button", { className: "link", onclick: guard(async () => { if (await confirmBox("Start self-training over?", "What it learned on this plan is thrown away. Spots you taught stay.", "Start over")) { await api("DELETE", `/api/learning/${S.plan}`); await changed("Self-training starts over"); } }) }, "Start over")),
    h("p", { className: "soft" }, word("Kept are averages for each gateway and part of the plan: no names, no routes. Nothing is learned from people in a private area."))]);
}
