# Staff tracker

Shows which area each on-duty staff member is in, checks it against their role, and alerts managers quietly.
Trolleys and other items can wear a badge too. The same plan shows the gateways, their PoE and power cables, and distances in metres.
Runs on one PC at the resort. Needs only Python 3.10 or newer; no internet and no extra packages.

| Command | What it does |
|---|---|
| `python run.py --demo` | Demo with invented staff, this computer only: http://localhost:8080 |
| `python run.py` | The real system, open to phones and PCs on the resort network |
| `python run.py --autostart on` | Starts the real system with Windows from now on (`off` to undo) |
| `python run.py --backup D:\Backup` | Copies the data, also while the system is running |
| `python -m unittest` | Automated tests |
| `python -m tests.evaluate` | Simulated accuracy, alert speed and false alarms (about five minutes) |

## Hardware

| Item | Use |
|---|---|
| MOKO MKGW1-BW Pro gateway (label may read GW-001BWP), 6 pieces | One each: kitchen, bar, host desk, dining area, restroom passage, outdoor seating |
| MOKO M4 tag, one per person | Staff badge. Its datasheet lists only sticker or zip tie mounting, so fix it to the name badge |
| PoE switch (802.3af) | Powers the gateways through the network cable: up to 15.4 W per port, cables of at most 100 m ([source](https://www.ionos.com/digitalguide/server/know-how/ieee-8023af/)) |
| Always-on PC with a fixed network address | Runs this program |

- The gateway is IP20 and rated to 45 °C: keep it away from cooking heat, steam and washing, and put the outdoor one in a weatherproof plastic box (not metal, which blocks the signal).
- Dragino LoRaWAN sensors and LoRaWAN gateways are not part of this. They cannot hear BLE badges.
- The supplied plan's outside labels (8 m, 5 m) do not match its 1.2 m table spacing, which suggests roughly 12 x 12 m. Measure one real wall and set the scale (Floor plan, Measure) before buying cables.

## Setting it up

1. **Start the program** with `python run.py`, then open http://localhost:8080 on that PC and create the administrator account. This first step only works on the server PC itself. Allow Python through Windows Firewall for private networks.
2. **Configure each gateway** in its own web page (see its manual). Change its default password. Then set:
   - upload by **HTTP**, format **JSON**, upload interval **1 second**
   - address: copy it from the **Devices** page and end it with that gateway's MAC address
   - filter: only your badges, by MAC address or name, so guests' phones are never uploaded. If a working gateway then counts as offline whenever no badge is near it, remove the filter: silent gateways make locating less exact, and this program drops guests' phones anyway
3. **Configure each M4 tag** in MOKO's app: legacy 1M advertising (not long range), 0 dBm, every **500 ms while moving** and every **2 s while still**. Turn on the Eddystone-TLM frame so battery level is reported. Check that the **motion trigger is on**: the M4 Pro datasheet lists it as off by default.
   - Going by the datasheet (1.5 years at one signal a second), the battery should then last roughly 1.5 to 2 years.
4. **Floor plan page.** Its five tabs, in this order:
   - **Measure:** drag a line along a wall you have measured with a tape, and type its length. Every distance depends on this.
   - **Areas:** draw or reshape areas, or start from ready-made ones, and choose who may enter. Say whether an area has walls or is open to its neighbours.
   - **Gateways:** add them where they will hang. You can plan places before you own the gateways: the page forecasts how well each area will be recognised.
   - **Cables:** see "Cables and distances" below.
   - **Accuracy:** teach the areas, then do the walk test. See "Making it accurate" below.
5. **Staff page:** add people, their role, shift, badge ("Find badge nearby") and the date they received written notice. Nobody is tracked before that date is filled in. Items need no shift and no notice.
6. **Devices page:** "Watch what arrives from the gateways" shows the messages while you connect a gateway.
7. **Make it start by itself:** run `python run.py --autostart on` and choose Yes when Windows asks. Add any options you use, such as `--cert`, to the same command. From then on the tracker starts with the PC, before anyone signs in, and again within a minute if it ever stops. The command checks that it really started.
   - Set Windows never to sleep, and the PC's BIOS to switch on after a power cut.
   - Run the command again if you move this folder. Problems are written to `data/server.log`.
8. **Run a trial for 2 to 4 weeks.** Mark each alert as Violation, I allowed it, or False alarm. Reports then show your real false alarm rate.

If the Devices page shows "Messages that could not be read", the gateway uses field names this program does not know. MOKO's public document does not list them, so check this with one gateway before mounting all six.

### Phone alerts

The dashboard works in any phone browser and shows alerts while it is open. For alerts with the page closed, install the free ntfy app and put an ntfy topic address in Settings, preferably from your own ntfy server. Names are left out of these messages unless you turn them on.

### HTTPS and MQTT (optional)

`--cert FILE --key FILE` turns on HTTPS. Use it before allowing sign-in over Wi-Fi that guests can also join; better still, keep this system on a separate staff network.
`--mqtt HOST` also reads from an MQTT broker (needs `python -m pip install paho-mqtt`). The topic must end with the gateway MAC, as MOKO's default `/gw/pub/<mac>` does.

## Daily use

- **Answer alerts** on the Live page: Violation, I allowed it, or False alarm. When someone goes to the same area several times in one shift, that is one card and one answer.
- **Allow for 30 minutes** also stops new alerts for that person in that area. It is listed under "Allowed for now", where you can end it early.
- **Wrong tap?** Press Undo, or open Reports and press Change. You can add a note as well. Changed answers are logged.
- **Who was where:** Reports, then Movement history. Pick a date and time to see everyone, or look at one person's or one area's whole day.
- **Time without tracking** (power cut, sleeping PC, closed program) is recorded. The Live page tells you, and Reports and Movement history show it.
- **Phones** show the number of people in an area when the names do not fit. Tap the number, or look at the list under the map.

## Cables and distances

- **Distance between gateways:** on the Live page, drag from one gateway to another. Under Floor plan, Measure, you can also measure between any two points, and see a list of all distances.
- **Draw a cable:** Floor plan, Cables, "Draw PoE cable" or "Draw power cable". Click the device where it starts, every bend, and the device at the other end. "Connect the other gateways" draws one cable to each gateway at once.
- **Change it:** click the cable. Drag its dots, plug an end into another device, change its kind, or delete it. Every step can be undone.
- **Show or hide** PoE cables, power cables, areas, people and more with the buttons above the plan. Each device remembers its choice.
- **What the movement means:** pulses run along a cable from the switch or socket to the device. They stop, and the cable turns red, when the gateway at its end is silent. If all gateways on a switch are silent, the page names the switch.
- The page adds up the metres per kind, warns above 100 m of PoE cable, and says how many ports and how much power the switch needs.

## Making it accurate

1. **Set the scale** (Measure).
2. **Hang the gateways well:** 2.5 to 3.5 m high, in the open, not on metal or above a ceiling. One in every room with walls, and gateways around the edge, so that people are between them and not outside.
3. **Teach about one spot per 5 m²** (Accuracy). Wear a badge like staff do, tap where you stand, and turn around once for 10 seconds. If a gateway really moves, the page says which spots to teach again. Correcting its place on the plan does not need new teaching.
4. **Do the walk test.** Walk through all areas and tap where you are. It gives the real percentage for every area. Nothing else does.
5. **If an area stays weak,** in order of effect in the simulation:
   - Make one area out of two that have no wall between them. Bar and host desk as one: about 3 to 4 points more.
   - Add one or two gateways near the weak border. Eight instead of six: about 2 to 4 points more. Only moving the six around brought nothing.
   - Choose "Short visits" instead of "Not allowed" where people often work right next to the border. This does not improve the location, but it stops false alarms.
6. **Alerts:** every area can be set to quick, normal or careful. After three false alarms in a week the program offers the next more careful setting.

"Signal test" on the Devices page is optional. It measures with a tape how a signal weakens with distance in your building, which helps areas that are not taught yet.

## What to expect

**These figures come from a radio simulation of your floor plan, not from your building.** No real gateway or badge has been connected yet. The simulation follows published measurements where they exist and assumes trouble where they do not (badges that differ, furniture, changes after the teaching). It covers 42 made-up buildings and 52 staff-hours of people who go where they may. Repeat it with `python -m tests.evaluate`.

| Goal | In the simulation | Reached? |
|---|---|---|
| Right area 95% of the time | Rooms with walls (kitchen, outdoor seating) 97%. Open areas: bar and host desk about 80%, dining area 75%. All together 83% | Only for rooms with walls |
| Right area, or less than 1 m from it | 89% | Close to 90% |
| Position on the map | Typically 1.4 m off, 90% within 3.9 m | |
| Alert within 5 seconds | Rooms with walls: typically 6 s, 90% within 21 s. Open areas: typically 24 s, and most short visits are missed | Nearly, for rooms with walls |
| Under 1 false alarm per person per week | About 10 at the normal setting, about 2 at careful (48-hour week) | No |
| Badge battery of a year | 1.5 to 2 years by the datasheet | To be seen |

- **Why not 95% everywhere:** nearly all mistakes happen within 2 m of a border. More than 2 m away from one, the area is right about 96% of the time. No Bluetooth signal shows on which side of an open bar counter somebody stands.
- **Teaching matters:** without taught spots the right area drops from 83% to about 76%, and bar and host desk to about 55%.
- **The system follows badges, not people.** It cannot see a badge that was left in a locker or lent to somebody else.
- **Treat an alert as a reason to look, not as proof.** For discipline, use only visits that somebody confirmed.

### Quick, normal or careful

Rooms with walls, false alarms per 100 staff-hours, and how real visits of 25 seconds or more were noticed:

| Setting | False alarms | Alert after, typically (90%) | Visits missed |
|---|---|---|---|
| Quick | 31 | 4 s (9 s) | 1 of 89 |
| Normal | 12 | 6 s (19 s) | 4 of 89 |
| Careful | 3 | 12 s (41 s) | 27 of 89 |

False alarms are from 90 staff-hours of people who follow the rules. Another 52 staff-hours gave 29 at normal and 4 at careful, so chance plays a large part. In 16 of the 17 false alarms that were looked at one by one, the person really stood 1 to 4 m from the area, most often next to the kitchen hatch. In open areas about 7 of 10 visits of 25 seconds or more are missed at normal, because no wall tells the sides apart.

### Movement history

Of the stays that were written down in the simulation, these were real: 94% of those that lasted a minute or more, 60% of the shorter ones, and 32% of those under 20 seconds that came straight back. So the page folds in the last kind and marks the short ones as uncertain. "Show everything" brings them back.

## Sources

- **Signal and echoes:** [Powar, Gao and Harle 2017](https://www.repository.cam.ac.uk/bitstream/1810/297672/3/multichannelbeacon.pdf) (the three radio channels differ), [body shadowing](https://pmc.ncbi.nlm.nih.gov/articles/PMC6211019/) (10 to 20 dB), [loss with distance](https://pmc.ncbi.nlm.nih.gov/articles/PMC7085643/).
- **What others reached:** [Room-level study, Sensors 2021](https://mdpi.com/1424-8220/21/11/3665) (a house with 10 rooms: 98% with 6 devices, 86% with 3), [Tsanousa et al. 2021](https://mdpi.com/1424-8220/21/8/2723/htm) (four rooms with a gateway each: 96%), [Faragher and Harle 2015](https://www.cl.cam.ac.uk/~rkh23/site/publication/pub42) (one device per 30 m²: under 2.6 m off, 95% of the time). All of them are rooms with walls or plain distances, not open areas side by side.
- **Placing gateways:** [Juniper Mist deployment guide](https://juniper.net/documentation/us/en/software/mist/product-updates/uploads/Mist-Location-Deployment-Guide.pdf), [Cisco Meraki guidelines](https://documentation.meraki.com/MR/Monitoring_and_Reporting/Real-Time_Location_Services_(RTLS)).
- **PoE limits:** [IONOS on 802.3af](https://www.ionos.com/digitalguide/server/know-how/ieee-8023af/), [Netgear](https://kb.netgear.com/209/What-is-PoE-Power-over-Ethernet).
- **Hardware:** [MKGW1-BW Pro](https://www.mokosmart.com/mokosmart-mkgw1-gateway-iot-cloud-platform/), [M4 Lite](https://docs.mokosmart.com/wp-content/uploads/2025/02/M4-Lite-Product-Brief_V2.0.pdf).

## Privacy

- Staff are tracked only during their shift, and only after written notice is recorded.
- Private areas (restrooms by default) are never shown or stored.
- Unknown Bluetooth devices, such as guests' phones, are dropped at once.
- Location history is deleted after 30 days and violations after 180 days. Both can be changed in Settings.
- Removing a staff member deletes their location history. Changes are logged, and so is who looked at reports and movement history.

Have a lawyer check the staff notice and the time limits against the DPDP Act 2023 and its 2025 Rules.

## Backup

`python run.py --backup D:\Backup` puts a copy of the database and floor plans in a new dated folder. Use this instead of copying the `data` folder by hand, which can give a damaged copy while the tracker is running. It holds personal data, so protect it.

To restore: stop the tracker (`python run.py --autostart off`, or close its window), delete the files in `data` that start with `tracker.db`, and copy the backup's files there.
