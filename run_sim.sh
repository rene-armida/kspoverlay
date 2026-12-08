#/bin/bash

set -e
set -x

PLAYBACK_LOG="$1"

usage () {
	>&2 echo "$0: playback-log"
	exit 2
}

if [ -z "${PAUSE}" ] && [ ! -s "${PLAYBACK_LOG}" ]; then
	>&2 echo "ERROR: playback log file required"
	usage
fi

TMPDB="$(mktemp -t db)"
REQLOG="$(mktemp -t reqlog)"
APPLOG="$(mktemp -t applog)"
CONF="$(mktemp -t conf)"
APP_SECRET_KEY="$(uuidgen)"

cat << EOF > "${CONF}"
SECRET_KEY="${APP_SECRET_KEY}"
db_file="${TMPDB}"
request_log="${REQLOG}"
app_log="${APPLOG}"
EOF

cat << EOF | ./run_shell.sh "${CONF}"
create_tables()
m = Mission({"start": 443137, "name": "Kerbin Test 1"})
m.steps = [
  "Launch",
  "Ejection Burn",
  "Return Correction",
]
m.cur_step = 1
m.save()
ma = Matcher({"mission_uuid": m.id_field_value(), "soi_name": "Kerbin"})
ma.save()
EOF

# launch dev server
PORT=8000
LOCAL_IP="$(ipconfig getifaddr en0)"
SERVER="http://$LOCAL_IP:$PORT"
open "${SERVER}/overlay/flight?scale=.7&bg=flight-dark.png"
KSPOVERLAY_CONF="${CONF}" \
    flask --app kspoverlay run  --debug --host "$LOCAL_IP" -p "$PORT" &
BACKEND_PID="$!"

if [ ! -z "${PAUSE}" ]; then
	>&2 echo "pausing after server start"
	exit 1
fi

python playback/playback.py -e "${SERVER}/update" "${PLAYBACK_LOG}"

kill "$BACKEND_PID"
rm "$TMPDB" "$REQLOG" "$APPLOG" "$CONF"

echo "sim complete"
