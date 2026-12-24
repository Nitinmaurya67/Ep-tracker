"""Turns gateway messages into (badge, rssi, battery_mV).

MOKO's public MKGW1 document says scans are uploaded as JSON over MQTT or HTTP but does not list
the field names, so this accepts the common spellings anywhere in the message instead of
assuming one layout. Messages it cannot read are shown on the Devices page.
"""
import re

MAC_KEYS = {"mac", "blemac", "blemacaddr", "bleaddr", "macaddress", "macaddr", "devicemac", "advmac",
            "addr", "address", "beaconmac", "tagmac"}
RSSI_KEYS = {"rssi", "blerssi"}
BATT_KEYS = {"battery", "batt", "battvoltage", "batteryvoltage", "batteryvol", "vbatt", "batterymv"}
RAW_KEYS = {"rawdata", "raw", "advdata", "advraw", "data", "srcdata"}


def norm_mac(v):
    """'AA:BB:cc-..' -> 'aabbcc...' or None if it is not a MAC address."""
    s = re.sub(r"[:\-\s]", "", str(v)).lower()
    return s if re.fullmatch(r"[0-9a-f]{12}", s) else None


def masked(raw, known):
    """The text of a message for the technician, without the addresses of devices that are not ours (guests' phones)."""
    text = raw[:4000].decode("utf-8", "replace")
    text = re.sub(r"(?i)\b[0-9a-f]{2}(?:([:-])[0-9a-f]{2}(?:\1[0-9a-f]{2}){4}|[0-9a-f]{10})\b",
                  lambda m: m[0] if norm_mac(m[0]) in known else "(other device)", text)
    return re.sub(r"(?i)\b[0-9a-f]{13,}\b", lambda m: m[0][:4] + "...", text)[:1500]      # raw adverts can hold addresses too


def _key(k):
    return re.sub(r"[^a-z]", "", str(k).lower())


def _tlm_battery(raw):
    """Battery millivolts from an unencrypted Eddystone-TLM frame inside raw advertising hex."""
    s = re.sub(r"[^0-9a-f]", "", raw.lower())
    m = re.search(r"16aafe2000([0-9a-f]{4})", s)
    return int(m.group(1), 16) or None if m else None


def _millivolts(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if 1.5 <= v <= 4.5:
        return int(v * 1000)
    return int(v) if 1500 <= v <= 4500 else None   # percentages are ambiguous, so ignored


def parse(message):
    """Return a list of (mac, rssi, battery_mV or None)."""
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
                try:
                    rssi = float(v)
                except (TypeError, ValueError):
                    pass
            elif kk in BATT_KEYS:
                batt = batt or _millivolts(v)
            elif kk in RAW_KEYS and isinstance(v, str):
                batt = batt or _tlm_battery(v)
        if mac and rssi is not None and -127 <= rssi < 0:
            out.append((mac, rssi, batt))
    return out
