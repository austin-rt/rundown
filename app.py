"""Wall-display calendar: reads calendars server-side when Google pushes a change and streams them to open pages over SSE."""
import datetime as dt
import collections
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events
from flask import Flask, Response, jsonify, request, send_from_directory
from waitress import serve

FEEDS_FILE = os.environ.get("FEEDS_FILE", "/config/feeds.json")
PORT = int(os.environ.get("PORT", "8080"))
LOCAL_TZ = ZoneInfo(os.environ.get("TZ", "UTC"))
WINDOW = (dt.timedelta(days=-7), dt.timedelta(days=35))
GOOGLE_API = "https://www.googleapis.com/calendar/v3"
# Google's event palette as the Calendar UI renders it; the colors API still reports the older hex values.
GOOGLE_EVENT_COLORS = {
    "1": "#7986cb", "2": "#33b679", "3": "#8e24aa", "4": "#e67c73", "5": "#f6bf26", "6": "#f4511e",
    "7": "#039be5", "8": "#616161", "9": "#3f51b5", "10": "#0b8043", "11": "#d50000",
}
DEFAULT_COLOR = "#3b82f6"
WAVE_API = os.environ.get("WAVE_API", "https://api.wave.co")
WAVE_TOKEN_FILE = os.environ.get("WAVE_TOKEN_FILE", "/config/wave-token")
# Registered webhook as {"id": ..., "secret": ...}; Wave pushes action-item changes to /wave-hook.
WAVE_HOOK_FILE = os.environ.get("WAVE_HOOK_FILE", "/config/wave-webhook.json")
# The page is public through the tunnel, so ticking a to-do off needs this key; the TV is handed it once (tv/app/README.md).
WRITE_KEY_FILE = os.environ.get("WRITE_KEY_FILE", "/config/write-key")
RESYNC_COOLDOWN_SECONDS = 30
WAVE_LOOKBACK = dt.timedelta(days=int(os.environ.get("WAVE_LOOKBACK_DAYS", "14")))
# Wave allows 60 requests a minute and 10,000 a day per token: one call per session in a full read stays under both.
WAVE_MAX_SESSIONS = 50
# Wave's assignee is a free-text name, so "mine" means an assignee containing one of these words.
WAVE_ME = {name.strip().lower() for name in os.environ.get("WAVE_ME", "").split(",") if name.strip()}
WAVE_CALL_GAP_SECONDS = 1.1
# Wave sends no webhook for edits made in its own apps, so while a page is open the meetings it shows are re-read this often.
WAVE_RECHECK_SECONDS = int(os.environ.get("WAVE_RECHECK_SECONDS", "60"))
# Google posts here when a watched calendar changes; it is the only thing that triggers a re-read.
PUSH_URL = os.environ.get("PUSH_URL")
PUSH_TOKEN = secrets.token_urlsafe(24)
WATCH_TTL_SECONDS = 86400
WATCH_RENEW_SECONDS = 20 * 3600
WATCH_RETRY_SECONDS = 300
# Cloudflare drops a tunneled response idle for 100 s, so the stream sends a comment well inside that.
STREAM_PING_SECONDS = 25

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("rundown")

app = Flask(__name__, static_folder="static", static_url_path="/static")
# Open pages reload when this changes, so a deploy reaches the TV without touching it.
BUILD = hashlib.sha256(open(os.path.join(app.static_folder, "index.html"), "rb").read()).hexdigest()[:12]
lock = threading.Lock()
state = {"names": [], "events": {}, "fetched_at": {}, "errors": {}}
tasks_state = {"items": [], "fetched_at": None, "error": None}
wake = threading.Event()
wave_wake = threading.Event()
resync_requested = threading.Event()
wave_sessions = {}
seen_wave_events = collections.deque(maxlen=500)
readonly_wave_tokens = set()
viewers = 0
last_resync = 0.0
changed = threading.Condition()
version = {"n": 0, "calendar": "", "tasks": ""}


def publish(kind, payload, force=False):
    """Bumps the version streamed to open pages when this kind of data really changed, or always when forced."""
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
    with changed:
        if version[kind] == digest and not force:
            return
        version[kind] = digest
        version["n"] += 1
        changed.notify_all()


def load_feeds():
    with open(FEEDS_FILE) as f:
        feeds = json.load(f)
    if not isinstance(feeds, list) or not feeds:
        raise ValueError(f"{FEEDS_FILE} must be a non-empty JSON list")
    for feed in feeds:
        if "name" not in feed or feed.get("type", "ics") not in FETCHERS:
            raise ValueError("each feed needs a name and a type of google or ics")
    return feeds


def iso(value):
    if isinstance(value, dt.datetime) and value.tzinfo is None:
        value = value.replace(tzinfo=LOCAL_TZ)
    return value.isoformat()


def text_color(background):
    r, g, b = (int(background[i:i + 2], 16) for i in (1, 3, 5))
    return "#111111" if 0.299 * r + 0.587 * g + 0.114 * b > 150 else "#ffffff"


def event(feed, title, start, end, all_day, color, location=None):
    ev = {
        "title": title or "(no title)", "start": start, "end": end, "allDay": all_day,
        "feed": feed["name"], "color": color, "textColor": text_color(color),
    }
    if location:
        ev["location"] = location
    return ev


def fetch_google(feed, window):
    with open(feed["tokenFile"]) as f:
        token = f.read().strip()
    base = f"{GOOGLE_API}/calendars/{urllib.parse.quote(feed['calendarId'])}/events"
    params = {
        "singleEvents": "true", "orderBy": "startTime", "maxResults": "2500",
        "timeMin": window[0].isoformat(), "timeMax": window[1].isoformat(),
        "fields": "items(summary,start,end,colorId,status,location),nextPageToken",
    }
    events = []
    while True:
        req = urllib.request.Request(f"{base}?{urllib.parse.urlencode(params)}", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.load(resp)
        for item in data.get("items", []):
            if item.get("status") == "cancelled":
                continue
            all_day = "date" in item["start"]
            start = item["start"].get("date") or item["start"]["dateTime"]
            end = item["end"].get("date") or item["end"]["dateTime"]
            color = GOOGLE_EVENT_COLORS.get(item.get("colorId"), feed.get("color", DEFAULT_COLOR))
            events.append(event(feed, item.get("summary"), start, end, all_day, color, item.get("location")))
        if not data.get("nextPageToken"):
            return events
        params["pageToken"] = data["nextPageToken"]


def fetch_ics(feed, window):
    req = urllib.request.Request(feed["url"], headers={"User-Agent": "rundown/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        calendar = icalendar.Calendar.from_ical(resp.read())
    color = feed.get("color", DEFAULT_COLOR)
    events = []
    for component in recurring_ical_events.of(calendar).between(*window):
        if str(component.get("STATUS", "")).upper() == "CANCELLED":
            continue
        start = component.decoded("DTSTART")
        all_day = not isinstance(start, dt.datetime)
        if "DTEND" in component:
            end = component.decoded("DTEND")
        elif "DURATION" in component:
            end = start + component.decoded("DURATION")
        else:
            end = start + (dt.timedelta(days=1) if all_day else dt.timedelta(hours=1))
        location = str(component["LOCATION"]) if component.get("LOCATION") else None
        events.append(event(feed, str(component.get("SUMMARY", "")), iso(start), iso(end), all_day, color, location))
    return events


FETCHERS = {"google": fetch_google, "ics": fetch_ics}


def refresh_loop():
    while True:
        try:
            feeds = load_feeds()
        except Exception as exc:
            feeds = []
            with lock:
                state["errors"]["config"] = str(exc)
            log.warning("config: %s", exc)
        now = dt.datetime.now(LOCAL_TZ)
        window = (now + WINDOW[0], now + WINDOW[1])
        for feed in feeds:
            try:
                events = FETCHERS[feed.get("type", "ics")](feed, window)
                with lock:
                    state["events"][feed["name"]] = events
                    state["fetched_at"][feed["name"]] = dt.datetime.now(dt.timezone.utc)
                    state["errors"].pop(feed["name"], None)
                log.info("%s: %d events", feed["name"], len(events))
            except Exception as exc:  # keep serving the last good copy of this feed
                with lock:
                    state["errors"][feed["name"]] = str(exc)
                log.warning("%s: %s", feed["name"], exc)
        with lock:
            state["names"] = [feed["name"] for feed in feeds]
            snapshot = dict(state["events"])
            errors = dict(state["errors"])
        # A forced resync answers the page even when nothing changed, so it can confirm the board is current.
        publish("calendar", {"events": snapshot, "errors": errors}, force=resync_requested.is_set())
        resync_requested.clear()
        wake.wait()
        wake.clear()


def google_call(method, path, token, body=None):
    req = urllib.request.Request(f"{GOOGLE_API}{path}", method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else {}


def watch_loop():
    """Keeps a Google push channel open on each google feed, renewing before it expires."""
    channels = {}
    while True:
        wait = WATCH_RENEW_SECONDS
        for feed in [f for f in load_feeds() if f.get("type") == "google"]:
            try:
                with open(feed["tokenFile"]) as f:
                    token = f.read().strip()
                path = f"/calendars/{urllib.parse.quote(feed['calendarId'])}/events/watch"
                ch = google_call("POST", path, token, {
                    "id": str(uuid.uuid4()), "type": "web_hook", "address": PUSH_URL, "token": PUSH_TOKEN,
                    "params": {"ttl": str(WATCH_TTL_SECONDS)},
                })
                old = channels.pop(feed["name"], None)
                channels[feed["name"]] = ch
                log.info("%s: push channel open until %s", feed["name"], ch.get("expiration"))
                wake.set()  # changes made while no channel was open never get pushed, so read once now
                if old:
                    try:
                        google_call("POST", "/channels/stop", token, {"id": old["id"], "resourceId": old["resourceId"]})
                    except Exception as exc:  # it expires on its own anyway
                        log.warning("%s: stopping old channel: %s", feed["name"], getattr(exc, "code", exc))
            except Exception as exc:
                log.warning("%s: push channel: %s", feed["name"], getattr(exc, "code", exc))
                wait = WATCH_RETRY_SECONDS
        time.sleep(wait)


@app.post("/google-push")
def google_push():
    if request.headers.get("X-Goog-Channel-Token") != PUSH_TOKEN:
        return "", 403
    if request.headers.get("X-Goog-Resource-State") != "sync":
        wake.set()
    return "", 204


def snapshot():
    """Everything a page shows: every cached event, the open tasks and any feed error."""
    with lock:
        events = [ev for evs in state["events"].values() for ev in evs]
        loaded = bool(state["names"]) and all(name in state["fetched_at"] for name in state["names"])
        return {"build": BUILD, "events": events, "tasks": dict(tasks_state), "loaded": loaded,
                "error": next(iter(state["errors"].values()), None)}


@app.get("/stream")
def stream():
    """Server-sent events: the full snapshot on connect and again each time any of it changes."""
    def events():
        global viewers
        with lock:
            viewers += 1
        try:
            with changed:
                seen = version["n"]
            yield f"retry: 5000\ndata: {json.dumps(snapshot())}\n\n"
            while True:
                with changed:
                    changed.wait_for(lambda: version["n"] != seen, timeout=STREAM_PING_SECONDS)
                    now = version["n"]
                if now != seen:
                    seen = now
                    yield f"data: {json.dumps(snapshot())}\n\n"
                else:
                    yield ": ping\n\n"
        finally:
            with lock:
                viewers -= 1
    return Response(events(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def wave_get(path, token, params=None):
    url = f"{WAVE_API}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "User-Agent": "rundown/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def is_mine(assignee):
    return not WAVE_ME or bool(WAVE_ME & set(re.findall(r"[a-z]+", (assignee or "").lower())))


def wave_token():
    with open(WAVE_TOKEN_FILE) as f:
        return f.read().strip()


def wave_patch(path, token, body, version):
    req = urllib.request.Request(f"{WAVE_API}{path}", method="PATCH", data=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {token}", "User-Agent": "rundown/1.0", "Content-Type": "application/json",
        "If-Match": str(version)})
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()


def default_due(created_ms):
    """A to-do made before noon is due that day, one made from noon on the next day."""
    made = dt.datetime.fromtimestamp(created_ms / 1000, LOCAL_TZ)
    return (made.date() + dt.timedelta(days=1 if made.hour >= 12 else 0)).isoformat()


def fill_due(items):
    """Gives every item without a deadline its default one; says whether any changed."""
    missing = [i for i in items if not i.get("due_date")]
    for i in missing:
        i["due_date"] = default_due(i["created_at"])
    return bool(missing)


def wave_body(items):
    # Wave replaces the whole list, so every item goes back; an unchanged due_date leaves the item marked as not hand-edited.
    return {"action_items": [{"id": i["id"], "text": i["text"], "assignee": i.get("assignee"), "completed": i["completed"],
                              "due_date": i["due_date"]} for i in items]}


def wave_items(session_id, token):
    """Reads a session's action items, giving any without a deadline the default one, in Wave too when the token may write."""
    path = f"/v1/sessions/{urllib.parse.quote(session_id, safe='')}"
    current = wave_get(f"{path}/action-items", token)
    items = current["action_items"]
    if fill_due(items) and token not in readonly_wave_tokens:
        try:
            wave_patch(path, token, wave_body(items), current["version"])
            log.info("wave: default deadlines set in %s", session_id)
        except urllib.error.HTTPError as exc:   # the list still shows the defaults; a 409 is retried on the next read
            if exc.code == 403:
                readonly_wave_tokens.add(token)
            log.warning("wave: default deadlines in %s: %s", session_id, exc.code)
    return items


def session_day(session):
    stamp = (session.get("timestamp") or "").replace("Z", "+00:00")
    return dt.datetime.fromisoformat(stamp).astimezone(LOCAL_TZ).date() if stamp else None


def wave_recheck_loop():
    """While a page is open, re-reads today's meetings and any meeting still holding an open to-do of mine."""
    while True:
        time.sleep(WAVE_RECHECK_SECONDS)
        today = dt.datetime.now(LOCAL_TZ).date()
        with lock:
            if not viewers:
                continue
            sids = [sid for sid, s in wave_sessions.items() if session_day(s) == today
                    or any(is_mine(i.get("assignee")) and not i.get("completed") for i in s["items"])]
        try:
            token = wave_token()
            for sid in sids:
                items = wave_items(sid, token)
                with lock:
                    if sid in wave_sessions:
                        wave_sessions[sid]["items"] = items
                time.sleep(WAVE_CALL_GAP_SECONDS)
        except Exception as exc:
            log.warning("wave: recheck: %s", getattr(exc, "code", type(exc).__name__))
        publish_tasks()


def publish_tasks():
    """Rebuilds the to-do list from the cached sessions: open items before done ones, each soonest due first, then newest meeting first."""
    with lock:
        items = [
            {"id": item["id"], "session": sid, "text": item["text"], "done": bool(item.get("completed")),
             "due": item.get("due_date"), "assignee": item.get("assignee"),
             "meeting": s.get("title"), "meeting_at": s.get("timestamp")}
            for sid, s in wave_sessions.items() for item in s["items"]
            if is_mine(item.get("assignee"))
        ]
        items.sort(key=lambda i: i["meeting_at"] or "", reverse=True)
        items.sort(key=lambda i: i["due"] or "9999-12-31")
        items.sort(key=lambda i: i["done"])
        tasks_state["items"] = items
        payload = dict(tasks_state)
    publish("tasks", payload)


def wave_full_sync():
    """Reads every session in the lookback window; runs at start-up and on a forced resync."""
    token = wave_token()
    since = (dt.datetime.now(dt.timezone.utc) - WAVE_LOOKBACK).isoformat()
    sessions, params = [], {"limit": "100", "since": since}
    while len(sessions) < WAVE_MAX_SESSIONS:
        page = wave_get("/v1/sessions", token, params)
        sessions += page["sessions"]
        if not page.get("has_more") or not page.get("next_cursor"):
            break
        params["cursor"] = page["next_cursor"]
    fresh = {}
    for session in sessions[:WAVE_MAX_SESSIONS]:
        time.sleep(WAVE_CALL_GAP_SECONDS)
        fresh[session["id"]] = {"title": session.get("title"), "timestamp": session.get("timestamp"),
                                "items": wave_items(session["id"], token)}
    with lock:
        wave_sessions.clear()
        wave_sessions.update(fresh)
    return len(fresh)


def wave_loop():
    while True:
        try:
            count = wave_full_sync()
            with lock:
                tasks_state.update(fetched_at=dt.datetime.now(dt.timezone.utc).isoformat(), error=None)
            log.info("wave: read %d sessions", count)
        except FileNotFoundError:
            with lock:
                tasks_state["error"] = "Wave not connected"
            log.warning("wave: no token at %s", WAVE_TOKEN_FILE)
        except Exception as exc:  # keep serving the last good list
            with lock:
                tasks_state["error"] = f"Wave: {getattr(exc, 'code', type(exc).__name__)}"
            log.warning("wave: %s", getattr(exc, "code", type(exc).__name__))
        publish_tasks()
        wave_wake.wait()
        wave_wake.clear()


def wave_session_changed(event, session):
    """Applies one Wave webhook to the cached sessions, re-reading only the session it names."""
    sid = session.get("id")
    if not sid:
        return
    try:
        if event == "session.deleted":
            with lock:
                wave_sessions.pop(sid, None)
        else:
            token = wave_token()
            meta = session if session.get("timestamp") else wave_get(f"/v1/sessions/{urllib.parse.quote(sid)}", token)
            items = wave_items(sid, token)
            with lock:
                wave_sessions[sid] = {"title": meta.get("title"), "timestamp": meta.get("timestamp"), "items": items}
        log.info("wave: %s %s", event, sid)
    except Exception as exc:
        log.warning("wave: %s %s: %s", event, sid, getattr(exc, "code", type(exc).__name__))
        return
    publish_tasks()


@app.post("/wave-hook")
def wave_hook():
    try:
        with open(WAVE_HOOK_FILE) as f:
            hook = json.load(f)
    except (OSError, ValueError):
        return "", 503
    body = request.get_data()
    stamp = request.headers.get("X-Wave-Webhook-Timestamp", "")
    # Wave signs "<webhook endpoint id>.<timestamp>.<body>" with the secret it returned when the webhook was registered.
    expected = hmac.new(hook["secret"].encode(), f"{hook['id']}.{stamp}.".encode() + body, hashlib.sha256).hexdigest()
    if not stamp.isdigit() or abs(time.time() - int(stamp)) > 600 \
            or not hmac.compare_digest(expected, request.headers.get("X-Wave-Webhook-Signature", "")):
        return "", 401
    event_id = request.headers.get("X-Wave-Webhook-Id")
    with lock:
        if event_id in seen_wave_events:
            return "", 204
        seen_wave_events.append(event_id)
    msg = json.loads(body)
    threading.Thread(target=wave_session_changed, args=(msg.get("event"), msg.get("data", {}).get("session", {})), daemon=True).start()
    return "", 204


@app.post("/tasks/<session_id>/<item_id>")
def set_task(session_id, item_id):
    """Ticks one Wave action item on or off, then streams the new list."""
    try:
        with open(WRITE_KEY_FILE) as f:
            key = f.read().strip()
    except OSError:
        key = ""
    if not key or not hmac.compare_digest(key, request.headers.get("X-Rundown-Key", "")):
        return jsonify(error="this screen can't edit to-dos"), 403
    done = (request.get_json(silent=True) or {}).get("done")
    if not isinstance(done, bool):
        return jsonify(error="done must be true or false"), 400
    path = f"/v1/sessions/{urllib.parse.quote(session_id, safe='')}"
    try:
        token = wave_token()
        for attempt in range(2):
            current = wave_get(f"{path}/action-items", token)
            items = current["action_items"]
            item = next((i for i in items if i["id"] == item_id), None)
            if not item:
                return jsonify(error="no such to-do"), 404
            item["completed"] = done
            fill_due(items)
            try:
                wave_patch(path, token, wave_body(items), current["version"])
                break
            except urllib.error.HTTPError as exc:
                if exc.code != 409 or attempt:   # 409: edited elsewhere since the read, so read it again once
                    raise
    except Exception as exc:
        log.warning("wave: setting %s in %s: %s", item_id, session_id, getattr(exc, "code", type(exc).__name__))
        return jsonify(error=f"Wave: {getattr(exc, 'code', type(exc).__name__)}"), 502
    with lock:
        if session_id in wave_sessions:
            wave_sessions[session_id]["items"] = items
    log.info("wave: %s %s", "ticked" if done else "unticked", item_id)
    publish_tasks()
    return "", 204


@app.post("/resync")
def resync():
    """Forces a full re-read of every calendar and of Wave; repeat requests inside the cooldown are ignored."""
    global last_resync
    with lock:
        if time.time() - last_resync < RESYNC_COOLDOWN_SECONDS:
            return "", 429
        last_resync = time.time()
    resync_requested.set()
    wake.set()
    wave_wake.set()
    log.info("resync requested")
    return "", 202


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/health")
def health():
    snap = snapshot()
    resp = jsonify({"loaded": snap["loaded"], "error": snap["error"]})
    resp.headers["Cache-Control"] = "no-store"
    return resp


if __name__ == "__main__":
    threading.Thread(target=refresh_loop, daemon=True).start()
    threading.Thread(target=wave_loop, daemon=True).start()
    threading.Thread(target=wave_recheck_loop, daemon=True).start()
    if PUSH_URL:
        threading.Thread(target=watch_loop, daemon=True).start()
    # Each open page holds one thread on /stream.
    serve(app, host="0.0.0.0", port=PORT, threads=16)
