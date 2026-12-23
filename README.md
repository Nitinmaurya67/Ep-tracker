# Staff tracker

Shows which area each on-duty staff member is in, checks it against their role, and alerts managers quietly.
Runs on one PC at the resort. Needs only Python 3.10 or newer; no internet and no extra packages.

| Command | What it does |
|---|---|
| `python run.py --demo` | Demo with invented staff, this computer only: http://localhost:8080 |
| `python run.py` | The real system, open to phones and PCs on the resort network |
| `python run.py --autostart on` | Starts the real system with Windows from now on (`off` to undo) |
| `python run.py --backup D:\Backup` | Copies the data, also while the system is running |
| `python -m unittest` | Automated tests |
| `python -m tests.evaluate` | Simulated accuracy, alert speed and false alarms (under a minute) |

## Hardware

| Item | Use |
|---|---|
| MOKO MKGW1-BW Pro gateway (label may read GW-001BWP), 6 pieces | One each: kitchen, bar, host desk, dining area, restroom passage, outdoor seating |
| MOKO M4 tag, one per person | Staff badge. Its datasheet lists only sticker or zip tie mounting, so fix it to the name badge |
| PoE switch (802.3af) | Powers the gateways through the network cable |
| Always-on PC with a fixed network address | Runs this program |

- The gateway is IP20 and rated to 45 °C: keep it away from cooking heat, steam and washing, and put the outdoor one in a weatherproof plastic box (not metal, which blocks the signal).
- Dragino LoRaWAN sensors and LoRaWAN gateways are not part of this. They cannot hear BLE badges.
- The supplied plan's outside labels (8 m, 5 m) do not match its 1.2 m table spacing, which suggests roughly 12 x 12 m. Measure the real building before running cables.

## Setting it up

1. **Start the program** with `python run.py`, then open http://localhost:8080 on that PC and create the administrator account. This first step only works on the server PC itself. Allow Python through Windows Firewall for private networks.
2. **Configure each gateway** in its own web page (see its manual). Change its default password. Then set:
   - upload by **HTTP**, format **JSON**, upload interval **1 second**
   - address: copy it from the **Devices** page and end it with that gateway's MAC address
   - filter: only your badges, by MAC address or name, so guests' phones are never uploaded. If a working gateway then counts as offline whenever no badge is near it, remove the filter: silent gateways make locating less exact, and this program drops guests' phones anyway
3. **Configure each M4 tag** in MOKO's app: legacy 1M advertising (not long range), 0 dBm, every **500 ms while moving** and every **2 s while still**. Turn on the Eddystone-TLM frame so battery level is reported.
   - Going by the datasheet (1.5 years at one signal a second), the battery should then last roughly 1.5 to 2 years. In simulation 1, 2 and 3 s are equally accurate, while 5 s is right at the edge of the accuracy goal.
4. **Areas page:** add the gateways and drag them to where they hang. Draw or reshape areas and choose who may enter.
5. **Staff page:** add people, their role, shift, badge ("Find badge nearby") and the date they received written notice. Nobody is tracked before that date is filled in.
6. **Teach every area** (Areas page, open an area, Teach this area). Wear a badge and walk through it for 1.5 to 4 minutes. Then press **Check accuracy**. Every gateway on the plan must be working while you teach. Teach again after adding or moving a gateway or large furniture; a new gateway is not used until every area has been taught with it.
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

## What to expect

These figures come from a radio **simulation** of the supplied plan with six gateways, each sending about once a second on its own clock. They are not measurements.

| | Result | Goal |
|---|---|---|
| Correct area, all areas taught, 6 s after entering | about 96% | 95% |
| Same, before teaching | about 94% | 95% |
| Alert for areas with walls | 4 s typical, 5 s for 90% | 5 s |
| Alert for open areas beside each other (bar, dining) | about 19 s | 5 s |
| Violations of 25 s or more that raised no alert | 4, against 54 alerts | none |
| False alarms from rule-following staff | 10 in 18 staff-hours | under 1 per person per week |

**The false alarm goal is not met in simulation.** They come from people standing right beside the glass wall or the bar. Waiting longer did not help. What does: allow the role in the neighbouring area, avoid rules between areas with no wall, and place gateways in the middle of areas.

**Movement history** is as good as the area detection behind it. In the same simulation, recorded stays of a minute or more were right 98% of the time for staff who follow the rules, but shorter ones only about half the time. So stays under a minute are marked as less certain, and trips under 20 seconds that came straight back are left out unless they raised an alert (only about 1 in 4 was real); a tick box shows them. Never act against someone because of one brief entry.

The system follows badges, not people. A badge left in a locker looks like a person standing still.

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
