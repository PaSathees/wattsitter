#!/usr/bin/env bash
# Start the whole stack the way a newcomer does (example config, no .env) and check that
# every service comes up and stays up. Used by CI; needs Linux (host networking) and free
# ports 8765, 8090, 8095 and 8096. Run from the repo: bash .github/compose-smoke.sh
set -euo pipefail

cp config.example.toml config.toml
mkdir -p data/ntfy  # ntfy's own folder, made by you, so it is yours (docs/setup.md)
export WATTSITTER_UID WATTSITTER_GID
WATTSITTER_UID=$(id -u)
WATTSITTER_GID=$(id -g)
cleanup() {
  status=$?
  [ "$status" -ne 0 ] && docker compose logs --no-color  # the logs, only when it failed
  docker compose down
  exit "$status"
}
trap cleanup EXIT

docker compose up -d --build

has_reading() {  # the logger saved a first row (a failed read: the example plugs do not exist)
  python3 - <<'EOF'
import sqlite3, sys
try:
    n = sqlite3.connect("file:data/energy.db?mode=ro", uri=True).execute(
        "SELECT COUNT(*) FROM readings").fetchone()[0]
except sqlite3.Error:
    n = 0
sys.exit(0 if n else 1)
EOF
}

speaks() {  # the web app gets audio from the hub's voice, the way /voice does (ADR-015)
  docker compose exec -T web python -c \
    "from wattsitter import voice; voice.speak('http://127.0.0.1:8095', 'Hello.')" 2>/dev/null
}

hears() {  # the voice says a line and the ears write it down, the way /hear does (ADR-016)
  docker compose exec -T web python -c "
from wattsitter import hear, voice
clip = voice.speak('http://127.0.0.1:8095', 'Switch the lamp off at nine forty.')
text = hear.listen('http://127.0.0.1:8096', clip, ['Lamp'])
assert 'lamp' in text.lower(), text" 2>/dev/null
}

quiet() {  # after use, neither the voice nor the ears has a connection to the outside
  local s
  for s in voice ears; do
    docker compose exec -T "$s" python - < .github/outside.py || return 1
  done
}

ready=""
for _ in $(seq 1 30); do  # up to 150 s: the logger reads on the next whole minute
  sleep 5
  if curl -fsS localhost:8765/health >/dev/null 2>&1 \
     && curl -fsS localhost:8765/ >/dev/null 2>&1 \
     && curl -fsS localhost:8090/v1/health >/dev/null 2>&1 \
     && [ -s data/secret ] && has_reading && speaks && hears; then
    ready=1
    break
  fi
done

sleep 10  # time for a report to start, if one is sent
talks=""
quiet || talks=yes

echo "--- services: name, state, restarts"
docker inspect -f '{{.Name}} {{.State.Status}} {{.RestartCount}}' $(docker compose ps -aq)
bad=$(docker inspect -f '{{.State.Status}} {{.RestartCount}}' $(docker compose ps -aq) \
      | awk '$1 != "running" || $2 != 0' | wc -l)

if [ -z "$ready" ] || [ "$bad" -ne 0 ] || [ -n "$talks" ]; then
  echo "FAIL: ready=${ready:-no}, services down or restarting: $bad, calls outside: ${talks:-no}"
  exit 1
fi
echo "OK: logger, jobs, inbox, ntfy, the voice and the ears are up; a first reading and the secret are saved"
