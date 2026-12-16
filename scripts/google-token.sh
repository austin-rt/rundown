#!/bin/sh
# Writes a fresh Google Calendar access token to the file a "google" feed names as tokenFile.
# Access tokens last an hour, so run this from cron or a systemd timer every 30 minutes.
#
#   GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN  an OAuth client and a refresh token with the
#                                                                 https://www.googleapis.com/auth/calendar.readonly scope
#   OUT        where to write it (default config/google-token)
#   TOKEN_URL  the token endpoint (default Google's)
set -eu
umask 077
: "${GOOGLE_CLIENT_ID:?}" "${GOOGLE_CLIENT_SECRET:?}" "${GOOGLE_REFRESH_TOKEN:?}"
OUT=${OUT:-config/google-token}
TOKEN_URL=${TOKEN_URL:-https://oauth2.googleapis.com/token}
token=$(curl -fsS "$TOKEN_URL" \
  --data-urlencode "client_id=$GOOGLE_CLIENT_ID" --data-urlencode "client_secret=$GOOGLE_CLIENT_SECRET" \
  --data-urlencode "refresh_token=$GOOGLE_REFRESH_TOKEN" --data-urlencode "grant_type=refresh_token" \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])')
[ -n "$token" ] || exit 1
printf %s "$token" > "$OUT.tmp"
mv "$OUT.tmp" "$OUT"
