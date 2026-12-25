import { S, AT, put, h, api, reload, guard, field, toast, store } from "./util.js";
import { chime } from "./sound.js";
import * as live from "./live.js";
import * as plan from "./plan.js";
import * as staff from "./staff.js";
import * as reports from "./reports.js";
import * as history from "./history.js";
import * as devices from "./devices.js";
import * as calibrate from "./calibrate.js";
import * as settings from "./settings.js";
import * as guide from "./guide.js";

const VIEWS = { live: ["Live", live], plan: ["Floor plan", plan], staff: ["Staff", staff], reports: ["Reports", reports],
  devices: ["Devices", devices], guide: ["Guide", guide, , "lab"], settings: ["Settings", settings], history: ["Movement history", history, "reports"], distance: ["Signal and distance", calibrate, "devices"] };    // third: its tab, fourth: only there
const $ = id => document.getElementById(id);
const here = v => !v[3] || S.me.anchors;
let view, title, lastLive = 0, known = null, turn = 0;

async function show() {
  const [key, query] = location.hash.slice(1).split("?"), name = VIEWS[key] && here(VIEWS[key]) ? key : "live", mine = ++turn;
  view?.leave?.();
  view = VIEWS[name][1];
  for (const a of $("nav").children) a.toggleAttribute("aria-current", a.hash === "#" + (VIEWS[name][2] || name));
  title = VIEWS[name][0]; document.title = `${title} | ${S.cfg.settings.site_name}`;
  $("main").className = name;
  put($("main"));
  await guard(async () => {
    await reload();
    if (mine !== turn) return;                  // another page was opened in the meantime
    await view.render($("main"), query);
    if (S.live && mine === turn) view.update?.();
  })();
}

function onLive(e) {
  S.live = JSON.parse(e.data); lastLive = Date.now();
  const n = S.live.alerts.length, d = S.live.health.length;
  badge("#live", n); badge("#devices", d);
  document.title = `${n ? `(${n}) ` : ""}${title} | ${S.cfg.settings.site_name}`;
  const fresh = known ? S.live.alerts.filter(a => !known.has(a.id)) : [];
  known ??= new Set();
  for (const a of S.live.alerts) a.ids.forEach(i => known.add(i));
  if (fresh.length) {
    if (navigator.userActivation?.hasBeenActive !== false) navigator.vibrate?.(250);
    if (store.get("sound", false)) chime();
    if ("Notification" in window && Notification.permission === "granted")
      for (const a of fresh) new Notification(`${a.zone_name}: ${a.reason.toLowerCase()}`, { body: `${a.staff_name}, ${a.role_name}`, tag: "v" + a.id, silent: true });
  }
  banner(); view?.update?.();
}
function badge(hash, n) {
  const a = [...$("nav").children].find(x => x.hash === hash);
  a.querySelector("b")?.remove();
  if (n) a.append(h("b", {}, n));
}
function banner() {
  const b = $("notice"), stopped = Date.now() - lastLive > 7000;
  document.body.classList.toggle("stopped", stopped);
  b.className = stopped ? "stop" : "";
  b.textContent = stopped ? "Live view stopped. What you see may be out of date. Reconnecting…"
    : S.live?.phone_error || (S.live?.mqtt && !S.live.mqtt.ok ? S.live.mqtt.text : "")
    || (S.me.demo ? S.me.anchors ? "Demo: the people, their movements and the signals are invented." : "Demo: the staff and their movements are invented." : "");
  b.hidden = !b.textContent;
}

function gate(me) {
  const user = h("input", { autocomplete: "username", required: true }), first = me.setup;
  const pw = h("input", { type: "password", autocomplete: first ? "new-password" : "current-password", required: true });
  put($("main"), h("form", { className: "gate", onsubmit: guard(async e => {
    e.preventDefault();
    await api("POST", first ? "/api/setup" : "/api/login", { username: user.value, password: pw.value });
    location.reload();
  }) }, switcher(me), h("h1", {}, first ? `Create the administrator account${me.places.length > 1 ? ` for: ${me.title}` : ""}` : me.site_name),
    me.waiting && !first ? h("p", {}, "This system is not set up yet. Open it on the server computer to create the first account.") : [
      field("Username", user), field("Password", pw, first && "At least 10 characters."),
      h("button", { className: "main" }, first ? "Create account" : "Sign in")]));
}

// Two environments in one program: each has its own plan, people, accounts and history. This only goes from one to the other.
const switcher = me => me.places.length > 1 && h("nav", { className: "places", ariaLabel: "Environment" }, me.places.map(p =>
  h("a", { href: `${p.at}/`, "aria-current": p.at === AT ? "true" : null }, p.title)));

async function start() {
  S.me = await api("GET", "/api/me");
  if (!S.me.user) return gate(S.me);
  await reload();
  $("site").textContent = S.cfg.settings.site_name;
  if (S.me.places.length > 1) { $("site").after(switcher(S.me)); $("site").classList.toggle("same", S.cfg.settings.site_name === S.me.title); }
  $("nav").append(...Object.entries(VIEWS).filter(([, v]) => !v[2] && here(v)).map(([k, [t]]) => h("a", { href: "#" + k }, t)));
  if (!S.me.demo) $("who").append(h("button", { onclick: guard(async () => { await api("POST", "/api/logout", {}); location.reload(); }) }, "Sign out"));
  $("top").hidden = false;
  addEventListener("hashchange", show);
  await show();
  lastLive = Date.now();
  const connect = () => {
    const es = new EventSource(AT + "/api/live");
    es.onmessage = onLive;
    es.onerror = () => { if (es.readyState === 2) setTimeout(connect, 3000); };
  };
  connect(); setInterval(banner, 2000);
}
start().catch(e => toast(e.message, true));
