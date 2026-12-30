# Staff tracker

Shows which area each on-duty staff member is in, checks it against their role, and alerts managers quietly.
Trolleys and other items can wear a badge too. The same plan shows the gateways, their PoE and power cables, and distances in metres.
Runs on one PC at the resort. Needs only Python 3.10 or newer; no internet and no extra packages.

One program, two separate environments. Switch between them at the top left:

| | Resort | Lab |
|---|---|---|
| Address | http://localhost:8080/ (teal header) | http://localhost:8080/lab/ (violet header) |
| On the walls | MOKO gateways that listen | MOKO L04 anchors that only call |
| Badges | Only call (MOKO M4) | Listen, and report by LoRaWAN |
| Gateways | Six or more | One |
| Map updates | Every second | Every 10 seconds while a badge moves, every minute while it lies still |

Each has its own database, accounts, people, plan, reports and message address. Nothing done in one can change the other.
The sections up to "Movement history" are about the resort. The lab has its own section below.

| Command | What it does |
|---|---|
| `python run.py --demo` | Demo with invented staff, this computer only: http://localhost:8080 |
| `python run.py` | The real system, open to phones and PCs on the resort network |
| `python run.py --autostart on` | Starts the real system with Windows from now on (`off` to undo) |
| `python run.py --backup D:\Backup` | Copies the data, also while the system is running |
| `python -m unittest` | Automated tests |
| `python -m tests.evaluate` | Simulated accuracy, alert speed and false alarms of the resort (about five minutes) |
| `python -m tests.evaluate_lab` | The same for the lab (about two minutes). Options: `anchors=8 pairs=0 every=10 still=60 first=0 seeds=12` |

## Hardware

| Item | Use |
|---|---|
| MOKO MKGW1-BW Pro gateway (label may read GW-001BWP), 6 pieces | One each: kitchen, bar, host desk, dining area, restroom passage, outdoor seating |
| MOKO M4 tag, one per person | Staff badge. Its datasheet lists only sticker or zip tie mounting, so fix it to the name badge |
| PoE switch (802.3af) | Powers the gateways through the network cable: up to 15.4 W per port, cables of at most 100 m ([source](https://www.ionos.com/digitalguide/server/know-how/ieee-8023af/)) |
| Always-on PC with a fixed network address | Runs this program |

- The gateway is IP20 and rated to 45 °C: keep it away from cooking heat, steam and washing, and put the outdoor one in a weatherproof plastic box (not metal, which blocks the signal).
- Dragino LoRaWAN sensors and LoRaWAN gateways are not part of the resort setup. They cannot hear BLE badges.
- The supplied plan's outside labels (8 m, 5 m) do not match its 1.2 m table spacing, which suggests roughly 12 x 12 m. Measure one real wall and set the scale (Floor plan, Measure) before buying cables.

## Setting it up

1. **Start the program** with `python run.py`, then open http://localhost:8080 on that PC and create the administrator account. This first step only works on the server PC itself. Allow Python through Windows Firewall for private networks.
2. **Configure each gateway** in its own web page (see its manual). Change its default password. Then set:
   - "Server Access": upload by **HTTP**, format **JSON**, upload interval **1 second**
   - "Bluetooth Scanning": switch on **Raw ADV Data** and all items of the message. The battery level of a badge is in there
   - address: copy it from the **Devices** page and end it with that gateway's MAC address
   - filter: only your badges, by MAC address or name, so guests' phones are never uploaded. If a working gateway then counts as offline whenever no badge is near it, remove the filter: silent gateways make locating less exact, and this program drops guests' phones anyway
3. **Configure each M4 tag** in MOKO's app **BeaconX Pro**, option "MK Sensor" (their app manual V1.4 covers the M4, M4 Sensor and M4 Pro). Connect with the factory password printed there, then:
   - **SLOT1:** frame type "Sensor info", Tx power 0 dBm. This program reads the battery level from it, or from an Eddystone-TLM frame, if the gateway passes on the raw message
   - **Trigger: on** (off from the factory). Motion detection, "Device start moving", static verify period 30 s. When moving: Adv interval 5 (500 ms), total duration 0 (no end)
   - **"Advertising before triggered": on,** Adv interval 20 (2 s) and **Low-power mode off.** MOKO's own example has it on with 3600 s of standby: a badge lying still would then be silent for an hour and be reported as not heard
   - **SETTING:** ADV mode **Legacy** (not Long Range), ADV Channel all three, Battery ADV mode Voltage or Percentage, this program reads both. Change the password: everybody can read the factory one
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

MOKO's public document does not list the field names of the messages. This program knows those that two open projects saw from real MOKO gateways, one of them the MKGW1-BW Pro (see Sources). It has not been tried with a gateway of your own yet, so check one before mounting all six. If the Devices page shows "Messages that could not be read", its field names are different.

### Phone alerts

The dashboard works in any phone browser and shows alerts while it is open. For alerts with the page closed, install the free ntfy app and put an ntfy topic address in Settings, preferably from your own ntfy server. Names are left out of these messages unless you turn them on.

### Available gateways and badges

- **Devices page, "Available gateways":** every gateway that reaches this program but is not in use yet shows up by itself. Choose which place on the plan it is, or "A new place on the plan", and press **Connect**.
- **"Available badges":** press "Look for badges" and hold the new badge next to a gateway. Choose who gets it. In the lab, new badges show up by themselves with their first report.
- In the resort, unknown Bluetooth devices are looked at only for half a minute after somebody presses that button. Guests' phones are never listed otherwise.

### MQTT (optional)

Off until you turn it on in **Settings, MQTT**. Port 1884 and the topic `/v1/devices/me/telemetry` are filled in already. No extra package is needed. The resort and the lab each have their own switch and can share the port.

| Choice | When |
|---|---|
| **Gateways connect straight to this PC** | Simplest: no other program is needed. Settings shows what to enter in the gateway |
| **Read from a broker that runs already** | When a broker such as Mosquitto runs on port 1884 already. Two programs cannot share one port |

- **A new gateway has to be connected once.** It shows up under Available gateways, and nothing it sends counts before an administrator presses Connect. Give every gateway a user name and password: they are how this program knows it again.
- **One topic for all gateways:** then every message has to say which gateway sent it. This program looks for the gateway's address in the message, then at the end of the topic, then in the name (client ID) the gateway connects with. If the Devices page shows "Messages that could not be read", set the client ID of each gateway to its MAC address. MOKO's usual topics end with that address.
- **ThingsBoard:** `v1/devices/me/telemetry` is the topic on which devices send to ThingsBoard, with an access token as the user name ([source](https://thingsboard.io/docs/edge/reference/mqtt-api)). ThingsBoard keeps these messages to itself, so this program cannot read them there. Let the gateways send to this PC.
- MQTT without encryption can be read by others in the same network. Keep gateways on a network that guests cannot join.
- Allow the port in Windows Firewall for private networks.

### HTTPS (optional)

`--cert FILE --key FILE` turns on HTTPS. Use it before allowing sign-in over Wi-Fi that guests can also join; better still, keep this system on a separate staff network.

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
4. **Do the walk test.** With the badge's owner on duty, walk through all areas and tap where you are. "Pause" stops it while you do something else. It gives the real percentage for every area. Nothing else does.
5. **If an area stays weak,** in order of effect in the simulation (tried with an earlier version, before self-training):
   - Make one area out of two that have no wall between them. Bar and host desk as one: about 3 to 4 points more.
   - Add one or two gateways near the weak border. Eight instead of six: about 2 to 4 points more. Only moving the six around brought nothing.
   - Choose "Short visits" instead of "Not allowed" where people often work right next to the border. This does not improve the location, but it stops false alarms.
6. **Leave self-training on.** See below.
7. **Alerts:** every area can be set to quick, normal or careful. After three false alarms in a week the program offers the next more careful setting.

"Signal test" on the Devices page is optional. It measures with a tape how a signal weakens with distance in your building, which helps areas that are not taught yet.

### Self-training

The program also gets better by itself while people work, in the resort and in the lab. Floor plan, Accuracy shows every round as a bar, and has the switch and "Start over".

1. **Collect.** It notes what was heard lately, in memory only and without names.
2. **Guess and compare.** From where people most likely are, it guesses what will be heard next, and compares that with what is really heard.
3. **Correct.** From the mistakes it corrects its map of the signals: how strong each gateway or anchor is in each part of the plan.
4. **Prove it.** The corrected map has to guess the last third of the signals, which it has not seen before, clearly better than the old one. If it does not, it is thrown away.

| | Resort | Lab |
|---|---|---|
| One round | 1,500 signals, about 5 minutes with 5 people | 450 reports, about 15 minutes with 5 people who change place every few minutes, longer if they sit |
| Wait between rounds | At least 10 minutes | At least 10 minutes |
| What one signal counts | Little, because signals a second apart are nearly the same | More, because reports are at least 10 seconds apart |
| Right area, nothing taught | 75% without, 82% with self-training (8 points more, give or take 3) | 72% without, 79% with it (6 points more, give or take 2) |
| Right area, everything taught | 88% without, 89% with it (no clear difference) | Not tried |

The percentages are simulated, each in 9 made-up buildings or rooms, after 30 minutes of learning in the resort and 80 in the lab.

- **It does not replace the walk test.** It only knows that it guesses signals better, not that the area is right.
- **It saves teaching, but not all of it.** Teach at least the areas that stay weak.
- **Privacy:** what it keeps are averages for each gateway and part of the plan. Nothing is learned from private areas, or from people off duty.
- **After a gateway is moved,** what was learned about it is forgotten and learned again.
- **Why not reinforcement learning?** That needs a reward after every guess, and nobody tells the program whether the area was right. So it learns from what it can check by itself: the next signals. The method is called expectation maximisation. Others have done this too: 15 minutes of walking without marked places made a [2018 system](https://www.mdpi.com/1424-8220/19/4/752) 28.6% more exact, and a [2007 paper](https://cse.hkust.edu.hk/~qyang/Docs/2007/XiaoYongChaiTCM07.pdf) needed fewer taught places.

## What to expect

**These figures come from a radio simulation of your floor plan, not from your building.** No real gateway or badge has been connected yet. The simulation follows published measurements where they exist and assumes trouble where they do not (badges that differ, furniture, changes after the teaching). It covers 12 made-up buildings, with spots taught as described above and no self-training yet. Repeat it with `python -m tests.evaluate`.

| Goal | In the simulation | Reached? |
|---|---|---|
| Right area 95% of the time | Rooms with walls: kitchen and outdoor seating 98 to 99%, the small restrooms 72%. Open areas (bar, host desk, dining area) 83 to 86%. All together 88%, give or take 2 | Only for rooms with walls |
| Right area, or less than 1 m from it | 93% | Above 90% |
| Position on the map | Typically 1.1 m off, 90% within 3.2 m | |
| Alert within 5 seconds | Rooms with walls: typically 8 s, 90% within 22 s, or 4 s at the quick setting. Open areas: typically 24 s, 90% within 47 s, and short visits are often missed | Nearly, for rooms with walls |
| Under 1 false alarm per person per week | About 8 at the normal setting (8 in 47 staff-hours; a week is 48). At careful none in 22 staff-hours, too few to promise 1 a week | No |
| Badge battery of a year | 1.5 to 2 years by the datasheet | To be seen |

- **Why not 95% everywhere:** most mistakes are made next to an open border, such as host desk and dining area. No Bluetooth signal shows on which side of an open bar counter somebody stands.
- **Teaching matters:** without taught spots the right area drops from 88% to about 82%, and the bar to about 62%. Self-training wins back a good part of that.
- **Which way somebody faces** is now part of the calculation, because a badge on the chest is much weaker from behind. That alone brought about 4 points in the resort and 9 in the lab.
- **The system follows badges, not people.** It cannot see a badge that was left in a locker or lent to somebody else.
- **Treat an alert as a reason to look, not as proof.** For discipline, use only visits that somebody confirmed.

### Quick, normal or careful

The same simulated shifts at each setting. "Missed" are visits of 25 seconds or more that brought no alert.

| Setting | | False alarms | Real visits with an alert | Alert after, typically (90%) | Missed |
|---|---|---|---|---|---|
| Quick | Walls | 2 | 73 | 4 s (12 s) | 1 |
| Normal | Walls | 2 | 69 | 9 s (17 s) | 4 |
| Careful | Walls | 0 | 66 | 12 s (29 s) | 7 |
| Quick | Open edges | 12 | 88 | 18 s (45 s) | 23 |
| Normal | Open edges | 2 | 61 | 23 s (53 s) | 50 |
| Careful | Open edges | 0 | 45 | 31 s (57 s) | 66 |

False alarms are from 22 staff-hours of people who follow the rules, so chance plays a large part. The limits were chosen on other simulated shifts than these.

### Movement history

Of the stays that were written down in the simulation, these were real: 94% of those that lasted a minute or more, 54% of the shorter ones, and 32% of those under 20 seconds that came straight back. So the page folds in the last kind and marks the short ones as uncertain. "Show everything" brings them back.

## The lab

A room of 22 x 7 m with one gateway. The **Guide** page there shows with a moving picture how it works, lets you try other layouts, and lists what is still to do.

### How it works

1. **Anchors call.** Every L04 on the wall sends out its own number, again and again. It hears nothing.
2. **The badge listens,** and notes how strongly it hears each anchor.
3. **The badge reports** the five strongest by LoRaWAN: every 10 seconds while it moves, every minute while it lies still.
4. **The one gateway passes it on** to the network server on the PC, which sends it to this program.
5. **The program works out the place** and checks the rules, as in the resort.

One gateway is enough because it takes no part in finding the place. The anchors do that.

### What you need

| Item | How many | Note |
|---|---|---|
| MOKO L04 anchor | 8 | Own battery, no cable |
| Phone with MOKO's apps BeaconX Pro (anchors) and MKLoRa (badges), and a small magnet | 1 | The magnet switches the anchors on |
| Badge that listens to Bluetooth and sends by LoRaWAN: **MOKO LW006** | One per person | It can be charged. **The M4 badges do not work here:** they only call, like the anchors, so neither would hear the other |
| LoRaWAN gateway for the IN865 band | 1 | The MOKO gateways of the resort are Bluetooth gateways and cannot do this |
| LoRaWAN network server, for example [ChirpStack](https://github.com/chirpstack/chirpstack-docker) | 1 | Can run on the same PC, in Docker |

What MOKO's listening badges can and cannot do, from their app guides and decoders (see Sources):

| | LW006 | LW004-PB | LW008-MT |
|---|---|---|---|
| Battery | Can be charged | Can be charged | **Cannot be charged.** Made for a few reports a day, so not for staff |
| Anchors named in one report | At most 5 | At most 15 | At most 5 |
| Shortest time between reports | 10 s in motion mode, otherwise 1 minute | 10 s in motion mode, otherwise 1 minute | 10 s in motion mode, otherwise 30 s or more |
| What it says about an anchor | MAC address and signal | MAC address and signal | MAC address and signal |

- **None of them names the major and minor number.** So this program needs the MAC address of every anchor. The number is still useful: the badge's filter goes by it, and it is the label on the anchor.
- **A report every 5 seconds is not possible** with any of them.

### Setting it up

1. **Set up the anchors** at a table, one after the other. The lab's Guide page shows every step on a drawn phone.
   - **Switch it on:** a magnet at the Hall mark for 3 seconds. The light blinks red.
   - **Connect:** app BeaconX Pro, option "MK Sensor", the device with the strongest signal, factory password as in the manual. Write down its MAC address.
   - **SLOT1:** frame type **iBeacon** instead of "Sensor info", major 1, minor 1 to 8. The manual shows new devices on "Sensor info", which holds no such number at all.
   - **Same page:** Low-power mode off, Trigger off, Adv interval 10 (one call a second), Tx power 0 dBm, the same in all anchors. Then save.
   - **SETTING:** ADV mode Legacy, ADV Channel all three. Change the password and write it down. If it is lost, putting the battery in five times in a row brings back the factory settings, all of them.
   - Write the number on the anchor. In the app's list its name is now N/A, because an iBeacon message holds no name. Find it by its MAC address.
2. **Stick them on the two long walls,** all about 3 m high, one wall and the other in turn. The Guide's tape measure list says where: every 5.5 m on each wall, the first at 1.38 m on one and at 4.13 m on the other. For other sizes: Floor plan, Anchors, "Spread evenly".
3. **Open http://localhost:8080/lab/** on the PC and create the lab's own administrator account.
4. **Enter the MAC address of every anchor** (Floor plan, Anchors). Or hold a badge right beside one anchor after the other: Devices, "New anchors heard", then "It is Anchor 3". Only badges of other makers may name numbers: then type `1-1`, `1-2` and so on.
5. **Register the gateway and the badges** in the network server. LW006, LW004-PB and LW008-MT need no decoder, because this program reads their messages itself. For other badges enter the decoder of their maker.
6. **Set up the badges** with the app MKLoRa. The Guide page shows every step on a drawn phone. For the LW006:
   - **LORA, Connection Settings:** OTAA, region IN865, ADR on.
   - **POSITION, Bluetooth Fix:** Number of MAC 5, Bluetooth Fix Mechanism **RSSI Priority** (from the factory it names the first three it hears, not the strongest), Positioning Timeout 3 s.
   - **Filter by Raw Data:** iBeacon on, major 1 to 1, minor 1 to 8, all other types off. Then set **Filter Relationship to Only raw data.** With "Null", as from the factory, no filter works, and phones take the five places.
   - **GENERAL, Device Mode, Motion Mode:** Fix on start and Fix in trip on, report interval in trip 10 s. Trip end timeout 3 (30 s). Fix on end on, 255 times, every 60 s. Fix on Stationary State on, every 1 minute.
   - **Every Pos-Strategy to BLE.** From the factory they are all on GPS.
   - Other times are possible: enter them in Settings here too.
7. **Add an HTTP integration** in the network server, format JSON, with the address from the lab's Devices page. The program also understands The Things Stack and plain JSON.
   - **ChirpStack in Docker on this PC:** in its `docker-compose.yml` change `"8080:8080"` to `"8081:8080"`, because this program already uses port 8080, and `eu868` to `in865`. Its page is then at http://localhost:8081. In the address of the integration write `host.docker.internal` instead of `localhost`.
8. **Add people** with their badge number (DevEUI) and the date of their written notice.
9. **Do the walk test** (Floor plan, Accuracy). Teach only areas that come out below about 80%: in the simulated lab, teaching everything made no clear difference (77% against 75%, each give or take 5). Meanwhile the lab trains itself.

The four areas in the lab are examples. Change them on the Floor plan page.

### What to expect

**Simulated, not measured.** No real anchor or listening badge has been connected yet. The model is that of the resort. The badges behave as MOKO's do: they name the five strongest anchors, every 10 seconds while they move and every minute while they lie still.

| | In the simulation |
|---|---|
| Position on the map | Typically 1.7 to 1.9 m off, 90% within 5 to 7 m |
| Right area | 67 to 77% of the time (give or take 5), the lower figure for people who keep changing place. The four example areas have no walls between them |
| Alert | Typically 29 s after entering, 90% within about a minute. 70 forbidden visits brought one, 46 others of 30 seconds or more did not |
| 6, 8 or 10 anchors | For people who keep changing place: 60%, 67% and 68%, each give or take 3 to 6. So eight is a good number |
| Anchors in turn, or face to face | No clear difference |
| "RSSI Priority" or "Time Priority" in the badge | 67% against 65%: no clear difference, but the program assumes that the strongest are named |
| False alarms | For visitors who stay beside an area they may not enter: 5 in 45 hours at the normal setting, 2 in 45 hours at careful. That is about one a day for each of them, so alerts in a room without walls are a hint, not more |

How often a moving badge reports matters more than the number of anchors (people who change place every 30 to 90 seconds, 8 anchors):

| Report every | Right area | Typically off | Alert, typically |
|---|---|---|---|
| 10 s | 67% (±4) | 1.9 m | 29 s |
| 30 s | 51% (±5) | 3.1 m | About a minute, and most visits bring none |
| 60 s | 38% (±4) | 4.5 m | None |

Reporting only once a minute while lying still costs nothing you would notice (67% against 69% with 10 seconds all the time) and spares the battery.

- **The lab is slower and less exact than the resort,** because a badge says something only every few seconds. It cannot reach "alert within 5 seconds".
- **More reports cost battery.** A report every 10 seconds is thousands a day, and MOKO's battery figures are for a few a day. No figure was found for an LW006 set like this. Note how long it lasts in the first days, and plan to charge it often.
- **An anchor that stops working** is noticed when badges keep passing close by without hearing it. A badge names only five, so this takes time: with five people walking around, typically a quarter of an hour, sometimes much longer. One that nobody goes near is not checked.

## Sources

- **Signal and echoes:** [Powar, Gao and Harle 2017](https://www.repository.cam.ac.uk/bitstream/1810/297672/3/multichannelbeacon.pdf) (the three radio channels differ), [body shadowing](https://pmc.ncbi.nlm.nih.gov/articles/PMC6211019/) (10 to 20 dB), [loss with distance](https://pmc.ncbi.nlm.nih.gov/articles/PMC7085643/).
- **What others reached:** [Room-level study, Sensors 2021](https://mdpi.com/1424-8220/21/11/3665) (a house with 10 rooms: 98% with 6 devices, 86% with 3), [Tsanousa et al. 2021](https://mdpi.com/1424-8220/21/8/2723/htm) (four rooms with a gateway each: 96%), [Faragher and Harle 2015](https://www.cl.cam.ac.uk/~rkh23/site/publication/pub42) (one device per 30 m²: under 2.6 m off, 95% of the time). All of them are rooms with walls or plain distances, not open areas side by side.
- **Placing gateways:** [Juniper Mist deployment guide](https://juniper.net/documentation/us/en/software/mist/product-updates/uploads/Mist-Location-Deployment-Guide.pdf), [Cisco Meraki guidelines](https://documentation.meraki.com/MR/Monitoring_and_Reporting/Real-Time_Location_Services_(RTLS)).
- **PoE limits:** [IONOS on 802.3af](https://www.ionos.com/digitalguide/server/know-how/ieee-8023af/), [Netgear](https://kb.netgear.com/209/What-is-PoE-Power-over-Ethernet).
- **Hardware:** [MKGW1-BW Pro](https://www.mokosmart.com/mokosmart-mkgw1-gateway-iot-cloud-platform/), [M4 Lite](https://docs.mokosmart.com/wp-content/uploads/2025/02/M4-Lite-Product-Brief_V2.0.pdf), [L04 anchor](https://store.mokosmart.com/product/l04-ble-navigation-anchor/), [LW006 badge](https://fcc.report/FCC-ID/2AO94-LW006/7064164.pdf), [LW004-PB](https://www.monolitic.com/wp-content/uploads/2024/05/DS-Lorawan-Panic-Button-V3.0.pdf). MOKO's "MK Sensor Series APP User Manual" V1.4 (a PDF from MOKO) for the settings of anchors and M4 badges.
- **Listening badges:** [LW006 app guide](https://www.choovio.com/wp-content/uploads/2024/09/LW006-Smart-Badge-APP-Guide-V1.0.pdf), [LW008 app guide](https://www.choovio.com/wp-content/uploads/2024/09/LW008-MTP-APP-Guide-V1.0.pdf), [LW008-MT specification](https://www.choovio.com/wp-content/uploads/2024/09/LW008-MT-Series-Specification-V1.0-.pdf) (battery), [decoders](https://github.com/LoRaWAN-Product-Decoder/MOKOSMART-LoRaWAN-Product-Decoder) (what is in a message), source of the apps for [LW008-MT](https://github.com/MKLoRa/MKLoRa-LW008-MT-Android) and [LW004-PB](https://github.com/MKLoRa/MKLoRa-LW004-PB-Android) (what can be set).
- **Messages of MOKO's Bluetooth gateways:** [galore-live-beacons](https://github.com/tanishkaa001/galore-live-beacons) (MKGW1-BW Pro), [barnowl-mokosmart](https://github.com/reelyactive/barnowl-mokosmart) (other models).
- **LoRaWAN in India:** [regional parameters of the LoRa Alliance](https://lora-alliance.org/wp-content/uploads/2021/05/RP002-1.0.3-FINAL-1.pdf) (IN865). The licence-free band is 865 to 868 MHz, and equipment needs a WPC approval, says [a vendor](https://www.macnman.com/success-stories/blogs/lorawan-india-in865-wpc-rules). Ask yours for the certificate. The government's own text was not checked.
- **DPDP Act and Rules:** [dates](https://en.wikipedia.org/wiki/Digital_Personal_Data_Protection_Rules,_2025), [use for employment](https://www.sansalegal.com/post/how-to-rely-on-the-employment-legitimate-use-under-section-7-i-of-the-dpdp-act).

## Privacy

- Staff are tracked only during their shift, and only after written notice is recorded.
- Private areas (restrooms by default) are never shown or stored.
- Unknown Bluetooth devices, such as guests' phones, are dropped at once.
- Self-training keeps only averages of signals: no names, no routes, and nothing from private areas.
- Location history is deleted after 30 days and violations after 180 days. Both can be changed in Settings.
- Removing a staff member deletes their location history. Changes are logged, and so is who looked at reports and movement history.

Have a lawyer check the staff notice and the time limits against the DPDP Act 2023 and its 2025 Rules. Most duties start in May 2027. The Act has an exception for employment (section 7), but writers disagree whether notice is needed then, and none of them deals with tracking where staff are. So keep the written notice.

## Backup

`python run.py --backup D:\Backup` puts a copy of the databases and floor plans, of the resort and of the lab, in a new dated folder. Use this instead of copying the `data` folder by hand, which can give a damaged copy while the tracker is running. It holds personal data, so protect it.

To restore: stop the tracker (`python run.py --autostart off`, or close its window), delete the files in `data` and in `data\lab` that start with `tracker.db`, and copy the backup's files to the same places.
