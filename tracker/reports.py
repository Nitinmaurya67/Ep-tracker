"""Reports for a range of dates (both ends included)."""
import csv
import io
import statistics
from datetime import datetime, timedelta

OUTCOMES = {"genuine": "Violation", "permitted": "Was allowed", "false alarm": "False alarm"}
# An area made private later disappears from old records too.
SHOWN = "NOT EXISTS (SELECT 1 FROM zones z WHERE z.id=v.zone_id AND z.private)"


def bounds(first, last):
    try:
        a = datetime.strptime(first, "%Y-%m-%d")
        b = datetime.strptime(last, "%Y-%m-%d") + timedelta(days=1)
    except ValueError:
        raise ValueError("Choose a date.")
    if b <= a or (b - a).days > 366:
        raise ValueError("Choose an end date on or after the start date, at most a year apart.")
    return a.timestamp(), b.timestamp()


def build(db, first, last):
    a, b = bounds(first, last)
    vio = db.all("SELECT * FROM violations WHERE started>=? AND started<? ORDER BY started DESC", a, b)
    time_in = db.all(
        "SELECT s.id AS staff_id,s.name,r.name AS role,v.zone_name,SUM(v.ended-v.started) AS seconds "
        "FROM visits v JOIN staff s ON s.id=v.staff_id JOIN roles r ON r.id=s.role_id "
        f"WHERE v.workday BETWEEN ? AND ? AND {SHOWN} GROUP BY s.id,v.zone_name ORDER BY s.name", first, last)
    attendance = db.all(
        "SELECT v.workday,s.name,r.name AS role,MIN(v.started) AS first_seen,MAX(v.ended) AS last_seen "
        "FROM visits v JOIN staff s ON s.id=v.staff_id JOIN roles r ON r.id=s.role_id "
        "WHERE s.kind='person' AND v.workday BETWEEN ? AND ? GROUP BY v.workday,s.id ORDER BY v.workday DESC,s.name", first, last)
    health = db.all("SELECT * FROM health WHERE started<? AND (ended IS NULL OR ended>=?) ORDER BY started DESC", b, a)
    waits = [v["alerted"] - v["started"] for v in vio if v["reason"] == "Not allowed here"]
    false = sum(v["outcome"] == "false alarm" for v in vio)
    person_days = len({(x["workday"], x["name"]) for x in attendance})
    return {"from": first, "to": last, "violations": vio, "time": time_in, "attendance": attendance, "health": health,
            "summary": {"violations": len(vio), "waiting": sum(v["ack_at"] is None for v in vio),
                        "false_alarms": false, "alert_seconds": statistics.median(waits) if waits else None,
                        # one working week is counted as six days on duty
                        "false_per_staff_week": false / (person_days / 6) if person_days else None}}


def day(db, date):
    """Every recorded stay on one date, midnight to midnight, with what is needed to judge it."""
    a, b = bounds(date, date)
    return {
        "from": a, "to": b, "now": round(datetime.now().timestamp()),
        # nobody is tracked for longer than one shift, so no stay is longer than a day
        "visits": [[v["staff_id"], v["zone_id"], v["zone_name"], round(v["started"]), round(v["ended"])] for v in db.all(
            f"SELECT * FROM visits v WHERE started>? AND started<? AND ended>? AND {SHOWN} ORDER BY started", a - 86400, b, a)],
        "violations": db.all("SELECT staff_id,zone_id,reason,outcome,started,COALESCE(ended,last_seen) AS ended FROM violations "
                             "WHERE started<? AND COALESCE(ended,last_seen)>=?", b, a),
        "health": db.all("SELECT kind,ref,label,started,ended FROM health WHERE kind IN ('tracking off','gateway offline','anchor not heard','badge not seen') "
                         "AND started<? AND (ended IS NULL OR ended>?) ORDER BY started", b, a)}


def _t(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S") if ts else ""


def _safe(v):
    """Stop spreadsheet programs from running a name such as '=cmd()' as a formula."""
    return "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" else v


def movements(db, first, last):
    a, b = bounds(first, last)
    return db.all("SELECT s.name,r.name AS role,v.zone_name,v.started,v.ended FROM visits v JOIN staff s ON s.id=v.staff_id "
                  f"JOIN roles r ON r.id=s.role_id WHERE v.started<? AND v.ended>=? AND {SHOWN} ORDER BY v.started", b, a)


def to_csv(rep, kind):
    """rep: from build(), or for the kind "movements" the list from movements()."""
    if kind == "movements":
        head = ["Name", "Role", "Area", "From", "To", "Minutes"]
        rows = [[r["name"], r["role"], r["zone_name"], _t(r["started"]), _t(r["ended"]), round((r["ended"] - r["started"]) / 60, 1)] for r in rep]
    elif kind == "violations":
        head = ["Name", "Role", "Area", "Reason", "Entered", "Alerted", "Left", "Minutes", "Acknowledged by", "Acknowledged at", "Outcome", "Note"]
        rows = [[v["staff_name"], v["role_name"], v["zone_name"], v["reason"], _t(v["started"]), _t(v["alerted"]), _t(v["ended"]),
                 round(((v["ended"] or v["last_seen"]) - v["started"]) / 60, 1), v["ack_by"] or "", _t(v["ack_at"]),
                 OUTCOMES.get(v["outcome"], ""), v["note"] or ""] for v in rep["violations"]]
    elif kind == "time":
        head = ["Name", "Role", "Area", "Minutes"]
        rows = [[r["name"], r["role"], r["zone_name"], round(r["seconds"] / 60, 1)] for r in rep["time"]]
    elif kind == "attendance":
        head = ["Workday", "Name", "Role", "First seen", "Last seen"]
        rows = [[r["workday"], r["name"], r["role"], _t(r["first_seen"]), _t(r["last_seen"])] for r in rep["attendance"]]
    else:
        raise ValueError("Unknown report.")
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(head)
    w.writerows([[_safe(c) for c in r] for r in rows])
    return "\ufeff" + out.getvalue()        # the mark makes Excel read names in any language correctly
