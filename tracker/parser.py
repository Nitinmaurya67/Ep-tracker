"""Turns gateway messages into (badge, rssi, battery_mV), and the messages of badges that listen into what they heard.

MOKO's public MKGW1 document says scans are uploaded as JSON over MQTT or HTTP but does not list the field names. Two open
projects that read real MOKO gateways show them: GatewayMAC, BLEMAC, RSSI, RawData and BattVoltage from the MKGW1-BW Pro
(github.com/tanishkaa001/galore-live-beacons), and msg_id, device_info, data, mac, rssi and adv_data from other models
(github.com/reelyactive/barnowl-mokosmart). This accepts the common spellings anywhere in the message instead of assuming
one layout. Messages it cannot read are shown on the Devices page.
"""
import base64
import binascii
import json
import re
from collections import namedtuple

MAC_KEYS = {"mac", "blemac", "blemacaddr", "bleaddr", "macaddress", "macaddr", "devicemac", "advmac",
            "addr", "address", "beaconmac", "tagmac"}
RSSI_KEYS = {"rssi", "blerssi"}
BATT_KEYS = {"battery", "batt", "battvoltage", "batteryvoltage", "batteryvol", "vbatt", "batterymv", "batterylevel", "battlevel", "batteryvalue"}
RAW_KEYS = {"rawdata", "raw", "advdata", "rspdata", "advraw", "data", "srcdata"}


def norm_mac(v):
    """'AA:BB:cc-..' -> 'aabbcc...' or None if it is not a MAC address."""
    s = re.sub(r"[:\-\s]", "", str(v)).lower()
    return s if re.fullmatch(r"[0-9a-f]{12}", s) else None


# What may be, or may hide, a device address. In this order: a time of day (stays readable), twelve hex digits in one piece or
# in pairs, and any other run of twelve or more hex digits however it is divided, because norm_mac() accepts those too.
_ADDRESS = re.compile(r"""(?ix) (?P<time> (?<!\d) (?:19|20)\d\d-\d\d-\d\d [T\s] \d\d:\d\d (?::\d\d (?:\.\d+)?)? (?![0-9a-f]) )
    | (?<![0-9a-f]) (?: [0-9a-f]{12} | [0-9a-f]{2} ([:-]) [0-9a-f]{2} (?:\2 [0-9a-f]{2}){4} ) (?![0-9a-f])
    | (?<![0-9a-f]) [0-9a-f] (?: [\s:.\-]* [0-9a-f] ){11,}""")


PACKED_KEYS = RAW_KEYS | {"frmpayload", "payload", "payloadraw", "phypayload", "bytes"}
_PACKED = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")


def _unpacked(v, key=""):
    """The message without packed bytes (Base64, or a list of numbers). Addresses in there would not be recognised."""
    if isinstance(v, dict):
        return {k: _unpacked(x, _key(k)) for k, x in v.items()}
    if isinstance(v, list):
        return f"({len(v)} bytes)" if len(v) > 5 and all(type(x) is int and 0 <= x < 256 for x in v) else [_unpacked(x, key) for x in v]
    if key in PACKED_KEYS and isinstance(v, str) and _PACKED.fullmatch(v) and not re.fullmatch(r"[0-9a-fA-F]+", v):
        return f"({len(v.rstrip('=')) * 3 // 4} bytes)"
    return v


def masked(raw, known):
    """The text of a message for the technician, without the addresses of devices that are not ours (guests' phones)."""
    try:                                    # as parse() sees it: no escapes, no unusual encoding
        text, plain = json.dumps(_unpacked(json.loads(raw)), ensure_ascii=False, separators=(",", ":")), False
    except (ValueError, RecursionError):
        text, plain = raw.decode("utf-8", "replace").replace("\0", ""), True
    if len(text) > 4000:
        end = 4000                          # half an address at the cut would not be recognised
        while end and (text[end - 1] in "0123456789abcdefABCDEF:.-" or text[end - 1].isspace()):
            end -= 1
        text = text[:end]

    def hide(m):
        if m["time"] or norm_mac(m[0]) in known:
            return m[0]
        return "(other device)" if norm_mac(m[0]) else m[0][:4] + "..."     # longer: raw adverts, which can hold addresses
    text = _ADDRESS.sub(hide, text)
    if plain:                               # not JSON, so nothing says what is packed: whatever is long and without a space
        text = re.sub(r"[A-Za-z0-9+/_-]{16,}={0,2}", lambda m: f"({len(m[0])} characters)", text)
    return text[:1500]


def _key(k):
    return re.sub(r"[^a-z]", "", str(k).lower())


# A battery level is millivolts, or a percentage if it is 100 or less. 1 also stands for "the badge says that it is low".
def _raw_battery(raw):
    """Battery level from raw advertising hex: an unencrypted Eddystone-TLM frame, or MOKO's own "Sensor info" frame."""
    s = re.sub(r"[^0-9a-f]", "", raw.lower())
    m = re.search(r"16aafe2000([0-9a-f]{4})|1601ea80[0-9a-f]{30}([0-9a-f]{4})", s)
    return int(m[1] or m[2], 16) or None if m else None


def _dbm(v):
    """-61, "-61" or "-61dBm" as a number, else None."""
    m = re.fullmatch(r"\s*(-?\d{1,3}(?:\.\d+)?)\s*(?:dbm)?\s*", str(v), re.I)
    return float(m[1]) if m else None


def _battery(v):
    s = str(v).strip().lower()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(%|m?v)?", s)
    if not m:
        return 1 if s.startswith("low") else None
    n = float(m[1])
    if m[2] == "%":
        return max(1, round(n)) if n <= 100 else None
    if 1.5 <= n <= 4.5:
        return round(n * 1000)
    return int(n) if 1500 <= n <= 4500 else None    # 85 without a unit could be anything, so it is ignored


def parse(message):
    """Return a list of (mac, rssi, battery level or None)."""
    out, stack = [], [message]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
            continue
        if not isinstance(node, dict):
            continue
        mac = rssi = batt = None
        for k, v in node.items():
            kk = _key(k)
            if isinstance(v, (dict, list)):
                stack.append(v)
            elif kk in MAC_KEYS:
                mac = mac or norm_mac(v)
            elif kk in RSSI_KEYS:
                rssi = _dbm(v)
            elif kk in BATT_KEYS:
                batt = batt or _battery(v)
            elif kk in RAW_KEYS and isinstance(v, str):
                batt = batt or _raw_battery(v)
        if mac and rssi is not None and -127 <= rssi < 0:
            out.append((mac, rssi, batt))
    return out


GATEWAY_KEYS = ("gatewaymac", "gwmac", "gatewayaddr", "gwaddr", "gatewayid", "gwid", "gateway", "gw")
ABOUT_IT = {"deviceinfo", "gatewayinfo", "gwinfo", "device", "gateway", "gw"}      # where a gateway tells about itself


def sender(message):
    """The address of the gateway, if the message itself says which one sent it. Needed where all gateways send to one address
    or topic. An address next to a signal strength is that of a badge and never counts."""
    level = [message]
    for _ in range(4):                  # from the outside in
        below = []
        for node in level[:50]:
            if isinstance(node, list):
                below.extend(node[:50])
                continue
            if not isinstance(node, dict):
                continue
            keys = {_key(k): v for k, v in node.items()}
            if keys.keys() & RSSI_KEYS:
                continue
            for k in GATEWAY_KEYS:
                if not isinstance(keys.get(k), (dict, list)) and (mac := norm_mac(keys.get(k, ""))):
                    return mac
            for k in ABOUT_IT & keys.keys():
                if isinstance(keys[k], dict) and (mac := next((m for q, v in keys[k].items() if _key(q) in MAC_KEYS | {"deviceid", "id"} and (m := norm_mac(v))), None)):
                    return mac
            if any(isinstance(v, (dict, list)) for v in node.values()) and (mac := next((m for k in MAC_KEYS if (m := norm_mac(keys.get(k, "")))), None)):
                return mac              # its own address, and beside it the list of what it heard
            below.extend(v for v in node.values() if isinstance(v, (dict, list)))
        level = below
    return None


# ---------- badges that listen (the lab, see anchors.py) ----------
Report = namedtuple("Report", "badge heard battery")        # heard: [((address of an anchor, another name of it...), rssi)]
BADGE_KEYS = ("deveui", "badge", "badgeid", "tagid", "trackerid", "deviceid", "device")     # the first one found counts
OLD_S = 120
RADIO = {"rxinfo", "rxmetadata", "txinfo", "gatewayids", "correlationids", "networkids", "versionids"}     # about the LoRaWAN radio, not about anchors


def device_id(v):
    """The number of a badge that listens: a LoRaWAN DevEUI (16 digits), a Bluetooth address (12), or a short name (a phone)."""
    s = str(v).strip().lower()
    digits = re.sub(r"[:\-\s]", "", s)
    if re.fullmatch(r"[0-9a-f]{12}|[0-9a-f]{16}", digits):
        return digits
    return s if re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,39}", s) else None


def anchor_id(v):
    """The address of an anchor: 12 digits, or the major and minor number of its iBeacon, like 1-5."""
    numbers = re.fullmatch(r"\s*(\d{1,5})\s*[-/:, ]\s*(\d{1,5})\s*", str(v))
    return norm_mac(v) or (f"{int(numbers[1])}-{int(numbers[2])}" if numbers else None)


def reports(message, sender=""):
    """[Report] from the message of a network server (ChirpStack, The Things Stack), or of an app that posts plain JSON:
    {"badge": "phone-1", "anchors": [{"major": 1, "minor": 5, "rssi": -70}, {"mac": "...", "rssi": -81}]}.
    `sender`: whose message it is if it does not say so itself. A report can be empty: the badge works, but heard no anchor,
    or it heard them too long ago to say anything about now."""
    out = []
    for m in message if isinstance(message, list) else [message]:
        if not isinstance(m, dict):
            continue
        heard, names, battery, old, stack = [], {}, None, False, [m]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(reversed(node))
                continue
            if not isinstance(node, dict):
                continue
            mac = rssi = major = minor = None
            for k, v in node.items():
                kk = _key(k)
                if kk == "age":
                    old = old or bool(m_ := re.fullmatch(r"(\d{1,9})\s*s?", str(v))) and int(m_[1]) > OLD_S
                elif isinstance(v, (dict, list)):
                    if kk not in RADIO:
                        stack.append(v)
                elif kk in BADGE_KEYS:
                    names.setdefault(kk, device_id(v))
                elif kk in RSSI_KEYS:
                    rssi = _dbm(v)
                elif kk in MAC_KEYS:
                    mac = mac or norm_mac(v)
                elif kk in BATT_KEYS:
                    b = _battery(v)
                    battery = b if b == 1 else battery or b
                elif kk.endswith("major"):
                    major = v
                elif kk.endswith("minor"):
                    minor = v
            both = anchor_id(f"{major}-{minor}")
            if rssi is not None and -127 <= rssi < 0 and (both or mac):
                heard.append((tuple(a for a in (both, mac) if a), rssi))
        badge = next((names[k] for k in BADGE_KEYS if names.get(k)), None) or device_id(sender)
        if badge:
            raw, level = _undecoded(m)
            out.append(Report(badge, [] if old else heard or raw, battery or level))
    return out


def radio(message):
    """[(number of a LoRaWAN gateway, how well it heard the badge)]: through which gateways this message came."""
    out = {}
    for m in message if isinstance(message, list) else [message]:
        if not isinstance(m, dict):
            continue
        up = m.get("uplink_message")
        heard = m.get("rxInfo") or isinstance(up, dict) and up.get("rx_metadata")
        for r in heard if isinstance(heard, list) else []:
            if isinstance(r, dict):
                ids = r.get("gateway_ids") if isinstance(r.get("gateway_ids"), dict) else {}
                g = device_id(r.get("gatewayId") or r.get("gatewayID") or ids.get("eui") or ids.get("gateway_id") or "")
                if g:
                    out[g] = _dbm(r.get("rssi"))
    return list(out.items())[:10]


def _undecoded(m):
    """(the anchors, the battery level) in the undecoded message of a MOKO badge, so that it also works without a decoder in the
    network server. After the decoders that MOKO's customers use: github.com/LoRaWAN-Product-Decoder/MOKOSMART-LoRaWAN-Product-Decoder"""
    up = m.get("uplink_message") if isinstance(m.get("uplink_message"), dict) else {}
    raw = m.get("data") or up.get("frm_payload")
    try:
        b = base64.b64decode(raw, validate=True) if isinstance(raw, str) else b""
    except (ValueError, binascii.Error):
        b = b""
    found = _layout(m.get("fPort") or up.get("f_port"), b)
    if not found:
        return [], None
    start, size, address, age, battery = found
    if (len(b) - start) % size or age > OLD_S:
        return [], battery
    heard = []
    for i in range(start, len(b), size):
        mac, rssi = b[i + address:i + address + 6], b[i if address else i + 6]
        if rssi > 128:
            heard.append(((mac.hex(), mac[::-1].hex()), rssi - 256.0))      # some write the address the other way round
    return heard, battery


def _layout(port, b):
    """(where the anchors begin, bytes for each, where in them the address is, age in seconds, battery level), or None if this
    does not look like a list of anchors. A list also comes when the badge heard fewer than it was told to wait for."""
    n = len(b)
    if n < 10:
        return None
    share, bluetooth_failed = max(1, b[0] & 127) if b[0] & 127 <= 100 else None, (3, 4, 5)
    volts = 1 if b[0] & 4 else 2200 + 100 * (b[2] >> 4)
    if port in (None, 2) and b[5] == 2 and b[6] == n - 7:           # LW008-MT
        return 7, 7, 0, b[3] * 256 + b[4], volts
    if port == 4 and b[3] in bluetooth_failed and b[4] == n - 5:
        return 5, 7, 0, 0, volts
    if port in (8, 9) and b[5] == n - 6:                            # LW006: newer ones add the voltage of every anchor
        bluetooth = b[3] & 15 == 1 if port == 8 else b[4] & 15 in bluetooth_failed
        return (6, 7 if (n - 6) % 9 else 9, 1, b[1] * 256 + b[2] if port == 8 else 0, share) if bluetooth else None
    if port in (8, 12) and share:                                   # LW004-PB, from version 3
        return 4, 7, 0, b[2] * 256 + b[3], share
    if port in (9, 13) and share:
        return 3, 7, 0, 0, share
    return None
