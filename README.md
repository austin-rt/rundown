# Rundown

All your calendars, synced into one view on any screen.

Merges calendars from every service you use into one live schedule beside your to-dos, ready for any screen in your home or office.

Rundown is a small server and web page, plus an Android TV app that shows the page full screen and is driven with the remote.

- **One schedule from many calendars.** Google Calendar through its API, with push updates. Anything else that publishes an iCal (`.ics`) link, such as Outlook, iCloud or Fastmail.
- **Live.** The server streams changes to every open screen over server-sent events. Nothing polls.
- **Day and week views.** The day view is a continuous timeline with now in the middle, overlapping events side by side and an all-day strip. The week view shows Monday to Sunday at a glance.
- **To-dos beside the schedule.** Action items from Wave meeting notes, with deadlines, an overdue flag, and a tick-off from the remote.
- **Built for a remote.** Arrow keys move focus, a double press moves a day, a long press of OK opens a speed dial, Back returns to now.
- **Self-hosted.** One Docker container. It runs on a Raspberry Pi.

## Try it with made-up data

No accounts, tokens or Docker needed. This runs the real server against five made-up calendars and a stand-in for the to-do service.

```sh
pip install -r requirements.txt
demo/run.sh            # http://localhost:8080
```

`demo/serve.py` documents two commands that add an event or a to-do while the page is open, to watch an update arrive.

## Server

Requirements: Docker, and a way to reach the server from the screen (the same network is enough).

```sh
cp .env.example .env                    # edit
mkdir config && cp feeds.example.json config/feeds.json   # edit
docker compose up -d --build            # http://<host>:8080
```

`config/` is mounted read-only at `/config` and is git-ignored. It holds the feed list and every secret.

### Calendars

`config/feeds.json` is a list of feeds. Edits are picked up on the next refresh.

| Field | Applies to | Meaning |
|---|---|---|
| `name` | all | Shown in the speed dial's Calendars page, where each calendar can be hidden. Must be unique. |
| `type` | all | `ics` (default) or `google`. |
| `color` | all | Event colour as `#rrggbb`. Google events that have their own colour keep it. |
| `url` | `ics` | The calendar's iCal link. |
| `calendarId` | `google` | The Google calendar's ID. |
| `tokenFile` | `google` | Path inside the container to a file holding a current OAuth access token. |

**Google Calendar.** Create an OAuth client in Google Cloud, authorise it once with the `https://www.googleapis.com/auth/calendar.readonly` scope to get a refresh token, then keep the token file fresh. Access tokens last an hour, so run `scripts/google-token.sh` every 30 minutes from cron:

```sh
GOOGLE_CLIENT_ID=... GOOGLE_CLIENT_SECRET=... GOOGLE_REFRESH_TOKEN=... scripts/google-token.sh
```

To have a Google calendar update the screen within seconds, set `PUSH_URL` in `.env` to the public https address of `/google-push` on your server (a tunnel such as Cloudflare Tunnel works). Without it, the server reads calendars at start-up and on a resync.

### To-dos

Set `WAVE_ME` in `.env` and put your Wave API token in `config/wave-token`. The column shows action items assigned to a name containing one of the `WAVE_ME` words, and every item when it is empty. Without a token the column says Wave is not connected.

For changes made in Wave to arrive within seconds, register a webhook that points at `/wave-hook` and save the `id` and `secret` Wave returns as JSON in `config/wave-webhook.json`. Otherwise, while a screen is open, today's meetings are re-read every `WAVE_RECHECK_SECONDS`.

Ticking a to-do from a screen needs a write key, because the page is usually reachable from the internet:

```sh
openssl rand -hex 24 > config/write-key
```

The screen gets the key once, at its address: open `https://<your server>/#key=<contents of write-key>`. The page keeps it and removes it from the address bar. The Android TV app has a command that does this (see its README).

### Configuration

Environment variables, set in `.env`. File locations are paths inside the container.

| Variable | Default | Meaning |
|---|---|---|
| `HOST_PORT` | `8080` | Port published on the host (compose only). |
| `TZ` | `UTC` | Time zone of the screen, an IANA name. |
| `PUSH_URL` | empty | Public address of `/google-push`. Enables Google push channels. |
| `WAVE_ME` | empty | Comma-separated lowercase words that identify you in an assignee name. |
| `WAVE_LOOKBACK_DAYS` | `14` | Days of meetings read at start-up. |
| `WAVE_RECHECK_SECONDS` | `60` | Re-read interval for today's meetings while a screen is open. |
| `WAVE_API` | `https://api.wave.co` | Wave API base address. |
| `FEEDS_FILE` | `/config/feeds.json` | Feed list. |
| `WAVE_TOKEN_FILE` | `/config/wave-token` | Wave API token. |
| `WAVE_HOOK_FILE` | `/config/wave-webhook.json` | Webhook id and secret. |
| `WRITE_KEY_FILE` | `/config/write-key` | Key that allows ticking to-dos. |
| `PORT` | `8080` | Port inside the container. |

The page also takes `?hours=N` (2 to 24, default 10) for how many hours of the day view show at once.

## Android TV app

`tv/app` is a small Android app (no Gradle) for Google TV and other Android TV devices. It shows the server full screen, brings it to the front at boot and whenever the screen comes on, keeps Wi-Fi out of power save, and switches the screen on and off on weekdays. See [tv/app/README.md](tv/app/README.md) for building, installing and its settings.

Any browser also works: open the server's address full screen.

## Remote controls

| Press | Does |
|---|---|
| Up / Down | Scroll the timeline. Holding speeds up. |
| Left / Right | Move focus. A double press moves a day. |
| OK | Back to now. A double press also resyncs. On a to-do, ticks it. |
| Long OK | Opens the speed dial: To-dos, Week view or Day view, Now, Calendars, Resync. |
| Back | Closes the dial, returns focus to the timeline, then to now. |

After five idle minutes the view returns to now.

## Development

Python 3.10 or newer.

```sh
pip install -r requirements.txt
demo/run.sh
```

The server is `app.py` and the page is `static/index.html`, with Bootstrap's stylesheet vendored in `static/` (MIT). Open pages reload themselves when the page's content changes, so a deploy reaches a screen without touching it.
