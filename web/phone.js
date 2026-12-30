// Two pictures on the Guide page: setting up an anchor and a badge with MOKO's two apps, on a drawn phone that can be pressed.
// The anchor after the "MK Sensor Series APP User Manual" V1.4 of November 2026, which lists it as L04H-S. The badge after the "LW006 APP Guide" V1.0.
import { h, s, put, pick } from "./util.js";
import { hexagon } from "./map.js";

const row = (name, value, more) => h("div", { className: "line" }, h("span", {}, name), h("b", {}, value), more);
const ANCHOR = [
  { title: "Switch the anchor on", light: "blink", magnet: true,
    text: () => ["Hold a magnet against the Hall mark on the anchor for 3 seconds. Its light then blinks red for 3 seconds: it is on.", "From then on a magnet does not switch it off, unless you allow that in the app."],
    screen: hit => ["", h("p", { className: "idle" }, "Not needed yet"), hit("The light blinks")] },
  { title: "Open the app", text: () => ["Install BeaconX Pro by MOKO, for Android or iPhone. Open it and press MK Sensor.", "The manual calls this anchor L04H-S. If yours is missing in the next step, it may run other software. Then ask MOKO which app it needs."],
    screen: hit => ["Beacon firmware options", row("BXP Nordic", "›"), row("NanoBeacon", "›"), hit(row("MK Sensor", "›")), row("MK Tag", "›"), row("MK BUTTON", "›")] },
  { title: "Connect", light: "twice", text: () => ["Hold the phone right beside the anchor. The one with the signal nearest to zero is yours. Press CONNECT: its light blinks twice. The password from the factory is Moko4321.", "Write down its MAC address. This is what MOKO's badges report, so this program needs it."],
    screen: hit => ["DEVICE (2)", h("div", { className: "device" }, h("div", {}, h("b", {}, "MK Sensor"), h("small", {}, "−31 dBm, beside you")), hit("CONNECT")), h("div", { className: "device" }, h("div", {}, h("b", {}, "MK Sensor"), h("small", {}, "−74 dBm, further away")), h("span", { className: "press" }, "CONNECT"))] },
  { title: "Open SLOT1", text: () => ["A slot is one message the anchor calls out. In the manual SLOT1 is set to “Sensor info”, and that has no major and minor number. If yours says so too, the next step is a must.", "Leave SLOT2 and SLOT3 on No data."],
    screen: hit => ["SLOT", hit(row("SLOT1", "Sensor info ›")), row("SLOT2", "No data ›"), row("SLOT3", "No data ›")] },
  { title: "Give it its number", text: n => [`Set Frame type to iBeacon, Major to 1 and Minor to ${n}. Every anchor gets a minor number of its own.`, "By this number the badges tell your anchors from phones and headphones. The long UUID can stay as it is."],
    screen: (hit, n) => ["SLOT1", hit(row("Frame type", "iBeacon")), row("Major", "1"), row("Minor", n)] },
  { title: "Let it call all the time", text: () => ["Low-power mode and Trigger stay off. Otherwise the anchor sleeps between its calls, and badges miss it. Adv interval 10 means one call a second.", "Tx power: 0 dBm, the same in all anchors. If you choose another, enter it in Settings here too. Then press Save, the disk at the top right."],
    screen: hit => ["SLOT1", row("Low-power mode", "Off"), row("Adv interval", "10", h("small", {}, "× 100 ms")), row("Tx power", "0 dBm"), row("Trigger", "OFF"), hit("Save")] },
  { title: "Check the settings", text: () => ["ADV mode: Legacy. A badge hears Long Range only if it is made and set for it. ADV Channel: all three.", "Change the password, because everybody can read the factory one in the manual. Use one for all anchors and write it down. If it is lost, only a reset helps: put the battery in five times in a row."],
    screen: hit => ["SETTING", row("ADV mode", "Legacy"), row("ADV Channel", "37, 38, 39"), hit(row("Modify password", "›"))] },
  { title: "Label it and stick it up", text: (n, where) => [`Write 1-${n} on the anchor. ${where} All at the same height.`, "In the app's list its name is now N/A instead of MK Sensor. That is normal: an iBeacon message holds no name. Find it by its MAC address.", `Then enter its MAC address for anchor ${n} on the Floor plan page. Or hold a badge beside it and choose it on the Devices page, under “New anchors heard”.`],
    screen: (hit, n, last) => ["Done", h("p", { className: "idle" }, h("b", {}, `1-${n}`), last && "That was the last one."), !last && hit(`Next: anchor ${n + 1}`)] },
];

const small = text => h("small", {}, text);
const BADGE = [
  { title: "Charge it and connect", text: () => ["Charge the badge and switch it on with its power button. Install MKLoRa by MOKO, choose LW006 and press CONNECT beside its name. The factory password is in the badge's own guide.", "After 3 minutes without a touch the app signs out. Save on every page before you leave it."],
    screen: hit => ["DEVICE (1)", h("div", { className: "device" }, h("div", {}, h("b", {}, "LW006-3B4F"), small("−38 dBm, beside you")), hit("CONNECT"))] },
  { title: "Join the LoRaWAN network", text: () => ["LORA, then Connection Settings: mode OTAA, region IN865 for India. In the Advanced Setting ADR stays on.", "Enter the DevEUI and the AppKey you see there in your network server too, for example ChirpStack. Treat the AppKey like a password."],
    screen: hit => ["Connection Settings", row("LoRaWAN Mode", "OTAA"), hit(row("Region/Subnet", "IN865")), row("ADR", "On")] },
  { title: "Name the five strongest", text: () => ["POSITION, then Bluetooth Fix. Number of MAC: 5, the most it can name. Fix Mechanism: RSSI Priority. Then it listens for the whole time and names the strongest anchors.", "The factory setting is Time Priority with 3: whichever three it hears first, near or far. Positioning Timeout 3 s is enough for anchors that call once a second."],
    screen: hit => ["Bluetooth Fix", row("Positioning Timeout", "3 s"), row("Number of MAC", "5"), hit(row("Fix Mechanism", "RSSI Priority"))] },
  { title: "Hear only your anchors", text: (n, where, count) => [`Filter by Raw Data: switch iBeacon on, major 1 to 1, minor 1 to ${count}. Switch all other types off. Then set Filter Relationship to Only raw data.`, "As long as the relationship is Null, no filter works. Phones and headphones nearby would take the five places."],
    screen: (hit, n, last, count) => ["Bluetooth Fix", hit(row("Filter Relationship", "Only raw data")), row("iBeacon", "On"), row("iBeacon major", "1 ~ 1"), row("iBeacon minor", `1 ~ ${count}`), row("Other types", "Off")] },
  { title: "Report while it moves", text: () => ["GENERAL, then Device Mode: Motion Mode. Switch on Fix on start and Fix in trip, with a report interval of 10 s in trip. That is the shortest there is.", "Set every Pos-Strategy to BLE. From the factory they are all on GPS, which hardly works indoors."],
    screen: hit => ["Motion Mode", row("Fix on start", "On"), row("Fix in trip", "On"), row("Report interval in trip", "10 s"), hit(row("Pos-Strategy in trip", "BLE"))] },
  { title: "And while it lies still", text: () => ["Trip end timeout 3 means: 30 seconds without a movement, and it counts as still. Then Fix on end sends 255 reports, one every 60 s, for about four hours. After that Fix on Stationary State goes on, one every minute. All with BLE.", "Without these steps somebody who sits still would vanish from the plan. The same times stand in Settings here: 10 and 60 seconds."],
    screen: hit => ["Motion Mode", row("Trip end timeout", "3", small("× 10 s")), row("Fix on end", "On"), row("Number of fix on end", "255"), row("Report interval on end", "60 s"), hit(row("Fix on Stationary State", "1 min"))] },
  { title: "Give it to somebody", text: () => ["Enter its DevEUI on the Staff page. Then walk around with it and look at the Devices page: it should name five anchors in every message.", "A report every 10 seconds empties the battery much faster than MOKO's own examples with a few reports a day. Plan to charge it often, and note how long it lasts."],
    screen: hit => ["Done", h("p", { className: "idle" }, h("b", {}, "✓"), "Same steps for every badge"), hit("Next badge")] },
];

function anchorPicture() {
  const label = s("text", { y: 21, "text-anchor": "middle" }), el = s("svg", { viewBox: "-70 -75 140 150", role: "img", "aria-label": "The anchor" },
    hexagon(46, { class: "case" }), s("circle", { cy: -18, r: 5, class: "light" }), s("path", { d: "M-7 12v-9a7 7 0 0 1 14 0v9", class: "hall" }), label,
    s("g", { class: "magnet" }, s("rect", { x: -9, y: 0, width: 18, height: 13, class: "north" }), s("rect", { x: -9, y: 13, width: 18, height: 13, class: "south" })));
  return { el, show(now, n, last) { el.setAttribute("class", `anchor ${now.light || ""} ${now.magnet ? "magnetic" : ""} ${last ? "labelled" : ""}`); label.textContent = last ? `1-${n}` : ""; } };
}

// A list of steps beside a phone that shows each. many: what there are several of, to choose from; count(), where(n): see below; picture: what lies beside the phone
function drawn({ id, title, intro, note, steps, many, count, where = () => "", picture }) {
  let step = 0, n = 1;
  const top = h("div", { className: "top" }), screen = h("div", { className: "screen" }), list = h("ol", { className: "recipe" }), choose = h("span");
  const phone = h("div", { className: "phone", role: "group", ariaLabel: "Drawn phone" }, top, screen), last = () => !many || n === count();
  const go = (to, focus) => {
    if (to >= steps.length) { to = 0; if (many) n = Math.min(count(), n + 1); }
    step = Math.max(0, to); draw();
    if (focus) (phone.querySelector(".hit") || list.querySelector("[aria-current]")).focus({ preventScroll: true });
  };
  function draw() {
    n = Math.min(n, count());
    const now = steps[step], end = step === steps.length - 1, hit = what => h("button", { type: "button", className: "hit", onclick: () => go(step + 1, true) }, what), [title, ...content] = now.screen(hit, n, last(), count());
    put(top, title); put(screen, h("div", { className: "slide-in" }, content)); phone.classList.toggle("asleep", !title); picture?.show(now, n, end);
    if (many) put(choose, pick(Array.from({ length: count() }, (_, i) => [i + 1, `${many} ${i + 1}`]), n, { ariaLabel: `Which ${many.toLowerCase()}`, onchange: e => { n = Number(e.target.value); draw(); } }));
    put(list, steps.map((x, i) => h("li", { className: i < step ? "done" : "" }, h("button", { type: "button", ariaCurrent: i === step ? "step" : null, onclick: () => { go(i); list.querySelector("[aria-current]").focus({ preventScroll: true }); } }, h("i", { ariaHidden: "true" }, i < step ? "✓" : i + 1), x.title),
      i === step && x.text(n, where(n), count()).map((t, j) => h("p", { className: j ? "soft" : "" }, t)))));
    back.disabled = !step; next.disabled = end && last(); next.textContent = !end ? "Next step" : `Next ${(many || "one").toLowerCase()}`;
  }
  const back = h("button", { type: "button", onclick: () => go(step - 1) }, "Back"), next = h("button", { type: "button", className: "main", onclick: () => go(step + 1) }, "Next step");
  draw();
  return { draw, el: h("section", { id }, h("div", { className: "head" }, h("h2", {}, title), choose), h("p", {}, intro),
    h("div", { className: "sheet handson" }, h("div", { className: "pair" }, phone, picture?.el), h("div", {}, list, h("div", { className: "row" }, back, next))), h("p", { className: "soft gap" }, note)) };
}

// count(): how many anchors; where(n): a sentence saying where anchor n hangs
export const anchorSteps = (count, where) => drawn({ id: "anchor-steps", title: "Set up an anchor", many: "Anchor", count, where, steps: ANCHOR, picture: anchorPicture(),
  intro: "Press the marked place on the phone, or a step. Do this at a table, before the anchors go on the walls.",
  note: "Drawn after MOKO's app manual V1.4. The manual does not show the iBeacon page itself, so step 5 may look a little different in your app." });
export const badgeSteps = count => drawn({ id: "badge-steps", title: "Set up a badge", count, steps: BADGE,
  intro: "This is for MOKO's LW006, which you can charge. From the factory it uses GPS and reports every 30 minutes, so without these steps nothing shows up here.",
  note: "Drawn after MOKO's guide for the LW006 app, V1.0. The LW004-PB and the LW008 use the same app, with small differences. No real badge has been tried with this program yet." });
