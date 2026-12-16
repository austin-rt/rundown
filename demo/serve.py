"""Made-up data for trying Rundown without any accounts: five calendars of an imaginary design studio, served as iCal
feeds, and a stand-in for the Wave API holding a few meetings with action items.

    python demo/serve.py            # listens on :9100
    curl -X POST localhost:9100/demo/add-event -d '{"feed":"company","title":"Launch review","start":"14:30","minutes":30}'
    curl -X POST localhost:9100/demo/add-todo  -d '{"text":"Book the room","due":"today"}'

Event times are in the zone named by the TZ environment variable (UTC by default), so run it with the same TZ as the server.
"""
import datetime as dt
import json
import os
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

import icalendar

TZ = ZoneInfo(os.environ.get("TZ", "UTC"))
ME = "Jordan"

# feed -> (name shown on the screen, colour). Each pretends to come from a different service.
FEEDS = {
    "company": ("Company (Google)", "#3b82f6"),
    "design": ("Design (iCloud)", "#a855f7"),
    "engineering": ("Engineering (Outlook)", "#10b981"),
    "sales": ("Sales (Fastmail)", "#f59e0b"),
    "studio": ("Studio rooms", "#ef4444"),
}

# (feed, weekday 0=Monday, start, end, title). A time of None makes an all-day event; a weekday pair spans days.
EVENTS = [
    ("company", 0, "09:00", "09:30", "Weekly kickoff"),
    ("design", 0, "10:00", "11:00", "Brand refresh review"),
    ("engineering", 0, "11:00", "12:00", "Sprint planning"),
    ("sales", 0, "13:00", "14:00", "Pipeline review"),
    ("studio", 0, "15:00", "16:00", "Workshop prep: Meeting Room 2"),
    ("company", 1, "09:00", "09:15", "Stand-up"),
    ("engineering", 1, "10:00", "11:30", "Architecture deep dive"),
    ("design", 1, "11:00", "12:00", "Icon set handoff"),
    ("sales", 1, "14:00", "15:00", "Harbor Cafe renewal call"),
    ("engineering", 1, "15:00", "16:00", "Release checklist"),
    ("company", 2, "08:30", "09:00", "Stand-up"),
    ("design", 2, "09:30", "10:30", "Design critique"),
    ("engineering", 2, "10:00", "11:00", "API planning"),
    ("sales", 2, "10:30", "11:30", "Demo for Harbor Cafe"),
    ("company", 2, "11:00", "12:00", "Product sync"),
    ("studio", 2, "12:00", "13:00", "Team lunch"),
    ("design", 2, "14:00", "15:00", "Customer interviews"),
    ("company", 2, "16:00", "17:00", "Weekly metrics"),
    ("company", 3, "09:00", "09:15", "Stand-up"),
    ("design", 3, "10:00", "12:00", "Prototype workshop"),
    ("engineering", 3, "11:00", "11:45", "Incident review"),
    ("sales", 3, "13:00", "14:00", "Partner call"),
    ("company", 3, "15:00", "16:00", "Town hall"),
    ("engineering", 3, "16:00", "16:30", "Retro - Cancelled"),
    ("company", 4, "09:00", "09:15", "Stand-up"),
    ("engineering", 4, "10:00", "11:00", "Demo day"),
    ("design", 4, "13:00", "14:00", "Portfolio review"),
    ("sales", 4, "14:30", "15:30", "Forecast review"),
    ("studio", 4, "16:30", "18:00", "Friday drinks"),
    ("studio", 5, "10:00", "12:00", "Open studio morning"),
    ("company", 3, None, None, "Priya out of office"),
    ("design", 2, None, None, "Design sprint: day 3"),
    ("engineering", 3, None, None, "Release freeze"),
    ("company", (0, 3), None, None, "Winter planning"),
    ("sales", 4, None, None, "Quarter close"),
]

# (meeting title, weekday, start, [(text, assignee, done, due offset in days from today or None)]).
MEETINGS = [
    ("Product sync", 0, "11:00", [
        ("Send revised quote to Harbor Cafe", ME, False, 0),
        ("Update the brand guidelines PDF", ME, False, 1),
        ("Draft launch announcement", "Priya", False, 2),
    ]),
    ("Brand refresh review", 0, "10:00", [
        ("Review the onboarding emails draft", ME, True, 0),
        ("Export logo files for print", "Marcus", False, 1),
    ]),
    ("Sprint planning", 0, "11:00", [
        ("Book the offsite venue", ME, False, -2),
        ("Estimate the settings rework", "Elena", False, 1),
    ]),
    ("Pipeline review", 0, "13:00", [
        ("Order new name badges", ME, False, None),
    ]),
]

lock = threading.Lock()
extra_events = []   # added while the demo runs, so a screen can show an update arriving
sessions = {}       # id -> {"title", "timestamp", "items", "version"}


def week_start():
    today = dt.datetime.now(TZ).date()
    return today - dt.timedelta(days=today.weekday())


def at(day, hhmm):
    hour, minute = map(int, hhmm.split(":"))
    return dt.datetime.combine(day, dt.time(hour, minute), TZ)


def feed_ics(feed):
    monday = week_start()
    cal = icalendar.Calendar()
    cal.add("prodid", "-//Rundown demo//EN")
    cal.add("version", "2.0")
    rows = [e for e in EVENTS if e[0] == feed] + [e for e in extra_events if e[0] == feed]
    for _, weekday, start, end, title in rows:
        ev = icalendar.Event()
        ev.add("uid", f"{uuid.uuid5(uuid.NAMESPACE_URL, feed + title + str(weekday))}@rundown-demo")
        ev.add("summary", title)
        first, last = weekday if isinstance(weekday, tuple) else (weekday, weekday)
        if start is None:
            ev.add("dtstart", monday + dt.timedelta(days=first))
            ev.add("dtend", monday + dt.timedelta(days=last + 1))
        else:
            ev.add("dtstart", at(monday + dt.timedelta(days=first), start))
            ev.add("dtend", at(monday + dt.timedelta(days=first), end))
        cal.add_component(ev)
    return cal.to_ical()


def build_sessions():
    monday = week_start()
    today = dt.datetime.now(TZ).date()
    for title, weekday, start, items in MEETINGS:
        sid = "ses_" + uuid.uuid5(uuid.NAMESPACE_URL, title).hex[:12]
        when = at(monday + dt.timedelta(days=weekday), start)
        sessions[sid] = {"title": title, "timestamp": when.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                         "version": 1, "items": [
            {"id": f"{sid}_{n}", "text": text, "assignee": who, "completed": done,
             "due_date": None if due is None else (today + dt.timedelta(days=due)).isoformat(),
             "created_at": int(when.timestamp() * 1000)}
            for n, (text, who, done, due) in enumerate(items)]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, body=b"", ctype="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def json(self, status, payload):
        self.send(status, json.dumps(payload).encode())

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        path = self.path.split("?")[0]
        with lock:
            if path.startswith("/feeds/") and path.endswith(".ics") and path[7:-4] in FEEDS:
                return self.send(200, feed_ics(path[7:-4]), "text/calendar")
            if path == "/v1/sessions":
                return self.json(200, {"sessions": [{"id": k, "title": v["title"], "timestamp": v["timestamp"]}
                                                     for k, v in sessions.items()], "has_more": False})
            parts = path.strip("/").split("/")
            if len(parts) >= 3 and parts[:2] == ["v1", "sessions"] and parts[2] in sessions:
                s = sessions[parts[2]]
                if len(parts) == 4 and parts[3] == "action-items":
                    return self.json(200, {"action_items": s["items"], "version": s["version"]})
                return self.json(200, {"id": parts[2], "title": s["title"], "timestamp": s["timestamp"]})
        self.json(404, {"error": "not found"})

    def do_PATCH(self):
        parts = self.path.strip("/").split("/")
        with lock:
            s = sessions.get(parts[2]) if len(parts) == 3 and parts[:2] == ["v1", "sessions"] else None
            if not s:
                return self.json(404, {"error": "not found"})
            if self.headers.get("If-Match") != str(s["version"]):
                return self.json(409, {"error": "version conflict"})
            s["items"] = self.body()["action_items"]
            s["version"] += 1
        self.json(200, {})

    def do_POST(self):
        req = self.body()
        with lock:
            if self.path == "/demo/add-event":
                weekday = dt.datetime.now(TZ).date().weekday()
                start = req["start"]
                end = (at(week_start(), start) + dt.timedelta(minutes=int(req.get("minutes", 60)))).strftime("%H:%M")
                extra_events.append((req["feed"], weekday, start, end, req["title"]))
                return self.json(200, {})
            if self.path == "/demo/add-todo":
                s = next(iter(sessions.values()))
                due = {"today": 0, "tomorrow": 1}.get(req.get("due"), 0)
                s["items"].append({"id": f"{uuid.uuid4().hex[:8]}", "text": req["text"], "assignee": ME, "completed": False,
                                   "due_date": (dt.datetime.now(TZ).date() + dt.timedelta(days=due)).isoformat(),
                                   "created_at": int(dt.datetime.now().timestamp() * 1000)})
                s["version"] += 1
                return self.json(200, {})
        self.json(404, {"error": "not found"})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9100
    build_sessions()
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
