// Small helpers shared by every screen.
export const S = { cfg: null, live: null, me: null, plan: null };
export const phone = matchMedia("(max-width: 900px)");
export const AT = document.documentElement.dataset.place ? `/${document.documentElement.dataset.place}` : "";      // which environment this page belongs to
// In the lab, anchors hang where the resort has gateways. The one gateway there is called "LoRaWAN gateway" and is never put through this.
export const word = text => !S.me?.anchors ? text : text.replace(/\b([Aa]) gateway/g, "$1n anchor").replace(/gateway/g, "anchor").replace(/Gateway/g, "Anchor");

export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "style") Object.assign(el.style, v);
    else if (k in el && k !== "list" && k !== "form") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(9).filter(k => k != null && k !== false));
  return el;
}
export const put = (el, ...kids) => el.replaceChildren(...kids.flat(9).filter(k => k != null && k !== false && k !== ""));
// Rebuild what is inside `el` only when `key` changes, so a tap never lands on a button that was just replaced.
export function fresh(el, key, build) {
  key = JSON.stringify(key);
  if (el.key !== key) { el.key = key; put(el, build()); }
}
export function s(tag, props = {}, ...kids) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v); else el.setAttribute(k, v);
  }
  el.append(...kids.filter(k => k != null));
  return el;
}

export async function api(method, path, body, raw) {
  let r;
  try {
    r = await fetch(AT + path, { method, headers: { "X-Tracker": "1" }, body: raw ?? (body === undefined ? undefined : JSON.stringify(body)) });
  } catch { throw new Error("The server did not answer. Check that it is running and that you are on the same network."); }
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && !path.endsWith("login")) { location.reload(); }
  if (!r.ok) throw new Error(data.error || "That did not work. Try again.");
  return data;
}
export async function reload() { S.cfg = await api("GET", "/api/config"); if (!S.cfg.plans.some(p => p.id === S.plan)) S.plan = S.cfg.plans[0].id; }

let timer;
export function toast(text, fail, ...buttons) {      // buttons: [label, what it does]
  const t = document.getElementById("toast");
  put(t, h("span", {}, text), buttons.map(([label, act]) => h("button", { onclick: () => { t.className = ""; act(); } }, label)));
  t.className = fail ? "on fail" : "on";
  clearTimeout(timer); timer = setTimeout(() => t.className = "", fail ? 6000 : buttons.length ? 10000 : 2500);
}
export const guard = f => async (...a) => { try { return await f(...a); } catch (e) { toast(e.message, true); } };

// A dialog. build(close) returns its content; resolves with whatever close() is given.
export function dialog(build) {
  return new Promise(done => {
    const d = h("dialog", { onclose: () => { d.remove(); done(d.result); } });
    d.append(...[build(v => { d.result = v; d.close(); }, d)].flat());
    document.body.append(d); d.showModal();
  });
}
export const confirmBox = (title, text, action) => dialog(close => [
  h("h2", {}, title), h("p", {}, text),
  h("div", { className: "row end" }, h("button", { onclick: () => close(false) }, "Cancel"),
    h("button", { className: "danger", onclick: () => close(true) }, action))]);
export function field(label, input, hint) { return h("label", {}, h("span", {}, label), input, hint && h("small", {}, hint)); }
// A form in a dialog. `save` may throw: its message is shown and the dialog stays open. extra: more buttons, [label, what close() gets].
export const form = (title, content, save, label = "Save", extra) => dialog(close => {
  const err = h("p", { className: "bad", role: "alert" });
  return h("form", { onsubmit: async e => {
    e.preventDefault(); err.textContent = "";
    try { close(await save() ?? true); } catch (x) { err.textContent = x.message; }
  } }, h("h2", {}, title), content, err, h("div", { className: "row end" },
    extra && h("button", { type: "button", className: "danger", onclick: () => close(extra[1]) }, extra[0]),
    h("button", { type: "button", onclick: () => close() }, "Cancel"), h("button", { className: "main" }, label)));
});
export const pick = (options, value, props = {}) => h("select", props,
  options.map(([v, t]) => h("option", { value: v, selected: String(v) === String(value) }, t)));

// What this device remembers: which layers are shown, sound, light or dark. The colours count everywhere, the rest for one environment.
const slot = key => key === "theme" ? key : AT + key;
export const store = {
  get(key, usual) { try { return JSON.parse(localStorage[slot(key)]) ?? usual; } catch { return usual; } },
  set(key, value) { try { localStorage[slot(key)] = JSON.stringify(value); } catch { /* private window: just not remembered */ } } };

export const by = (list, id) => list.find(x => x.id === Number(id) || x.id === id);
export const role = id => by(S.cfg.roles, id);
export const zone = id => by(S.cfg.zones, id);
export const areaName = z => S.cfg.plans.length > 1 ? `${z.name} (${by(S.cfg.plans, z.plan_id).name})` : z.name;
export const dot = (id, kind) => h("i", { className: kind === "item" ? "dot thing" : "dot", style: { background: role(id)?.color } });
export const iso = (d = new Date()) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export const clock = (t, seconds) => t ? new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", ...(seconds && { second: "2-digit" }) }) : "";
export const stamp = t => t ? new Date(t * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
export const when = t => t && iso(new Date(t * 1000)) === iso() ? clock(t) : stamp(t);     // the date only if it was not today
export function span(sec) {
  sec = Math.max(0, Math.round(sec));
  if (sec < 60) return `${sec} s`;
  if (sec < 3600) return `${Math.floor(sec / 60)} min ${sec % 60} s`;
  return `${Math.floor(sec / 3600)} h ${Math.floor(sec % 3600 / 60)} min`;
}
export const far = m => `${m < 19.95 ? m.toFixed(1) : Math.round(m)} m`;
export const mac = b => !b ? b : /^[0-9a-f]{12}$/.test(b) ? b.toUpperCase().match(/../g).join(":") : /^[0-9a-f]{16}$/.test(b) ? b.toUpperCase() : b;     // the second: a DevEUI
export const battery = v => !v ? "Not reported" : h("span", { className: v < (v <= 100 ? 20 : 2500) ? "bad" : "" }, v === 1 ? "Low" : v <= 100 ? `${v}%` : `${(v / 1000).toFixed(2)} V`);      // see parser.py
export const minutes = spots => Math.ceil(spots * ((S.live?.spot_s ?? 10) + 10) / 60);       // to teach that many: listening, and walking to the next
// Whose badge may be worn for teaching and testing: an item's, or that of somebody who was told in writing.
export const wearable = () => S.cfg.staff.filter(p => p.badge && (p.kind === "item" || p.notice_date));
export function planPicker(onchange) {
  return S.cfg.plans.length > 1 && h("label", {}, h("span", {}, "Floor plan"),
    pick(S.cfg.plans.map(p => [p.id, p.name]), S.plan, { onchange: e => { S.plan = Number(e.target.value); onchange(); } }));
}
// Headings: "#" in front aligns numbers right, "~" leaves the column out on phones, "" is for buttons, kept in view.
export function table(heads, rows, empty) {
  if (!rows.length) return h("p", { className: "soft" }, empty);
  const cls = t => t === "" ? "act" : { "#": "n", "~": "big" }[t[0]] || "";
  return h("div", { className: "scroll", tabIndex: 0 }, h("table", {},
    h("thead", {}, h("tr", {}, heads.map(t => h("th", { className: cls(t) }, t.replace(/^[#~]/, ""))))),
    h("tbody", {}, rows.map(r => h("tr", { className: r.soft ? "soft" : "" }, r.map((c, i) => h("td", { className: cls(heads[i]) }, c)))))));
}
