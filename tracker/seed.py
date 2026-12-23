"""Starting setup for the supplied restaurant floor plan. Everything here can be changed in the dashboard."""
import json

W, H = 2000, 1116
# Alert delay: 2 s suits rooms with walls. Areas that open onto each other need about 15 s, because
# signals alone cannot tell which side of an invisible line somebody is standing on.
ZONES = [  # name, private, alert delay in seconds, outline in image pixels
    ("Kitchen", 0, 2, [(428, 100), (949, 100), (949, 369), (428, 369)]),
    ("Bar", 0, 15, [(428, 472), (640, 472), (640, 776), (428, 776)]),
    ("Host desk", 0, 15, [(428, 832), (650, 832), (650, 955), (428, 955)]),
    ("Dining area", 0, 15, [(428, 380), (1293, 380), (1293, 955), (650, 955), (650, 832), (428, 832),
                           (428, 776), (640, 776), (640, 472), (428, 472)]),
    ("Restrooms", 1, 0, [(960, 100), (1293, 100), (1293, 369), (1072, 369), (1072, 380), (960, 380)]),
    ("Outdoor seating", 0, 2, [(1310, 384), (1632, 384), (1632, 942), (1310, 942)]),
]
ROLES = [("Kitchen staff", "#8a5a00"), ("Waiter", "#0b6e75"), ("Bartender", "#5b4bb5"),
         ("Host", "#2c6fb0"), ("Manager", "#3d4f52")]
# Bartenders may use the host desk: it is under a metre from the bar with no wall, so policing it
# would only produce false alarms.
# Kitchen staff get a short dining allowance: on this plan it is their only way to the restrooms.
RULES = {
    "Kitchen staff": {"Bar": "deny", "Host desk": "deny", "Dining area": 1, "Outdoor seating": "deny"},
    "Waiter": {"Kitchen": 3, "Bar": "deny"},
    "Bartender": {"Kitchen": 3, "Outdoor seating": "deny"},
    "Host": {"Kitchen": "deny", "Bar": "deny"},
    "Manager": {},
}


def seed(db):
    """Fill an empty database with the plan, areas, roles and rules. No staff and no gateways."""
    if db.one("SELECT 1 FROM plans"):
        return
    with db.tx() as c:
        plan = c.execute("INSERT INTO plans(name,file,w,h) VALUES(?,?,?,?)",
                         ("Restaurant", "default-plan.webp", W, H)).lastrowid
        zid = {}
        for name, private, after, pts in ZONES:
            zid[name] = c.execute("INSERT INTO zones(plan_id,name,points,private,alert_after) VALUES(?,?,?,?,?)",
                                  (plan, name, json.dumps([[x / W, y / H] for x, y in pts]), private, after)).lastrowid
        for name, color in ROLES:
            rid = c.execute("INSERT INTO roles(name,color) VALUES(?,?)", (name, color)).lastrowid
            for zone, z in zid.items():
                rule = RULES[name].get(zone, "allow")
                mode, minutes = (rule, 3) if isinstance(rule, str) else ("limit", rule)
                c.execute("INSERT INTO rules VALUES(?,?,?,?)", (rid, z, mode, minutes))
