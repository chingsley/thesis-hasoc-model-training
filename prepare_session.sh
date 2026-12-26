#!/usr/bin/env bash
# Get the study deployment ready for the next participant. Run it before every session:
#
#   ~/Downloads/Dalhousie_MCS_courses/thesis/thesis_hasoc/prepare_session.sh
#
# It starts the Azure VM (if it is off), checks the API, backs up the database (on the VM and
# in ~/hateguard-backups), reseeds it with scripts/seed.py, checks every expected seed line,
# and prints READY with the two T3 dates for the task card. It stops at the first failure.
# Steps and expected values: plans/study-session-prep.md. Secrets stay in the .env files;
# nothing here prints them.
set -euo pipefail

HOST=hateguard-d7bcc6.mexicocentral.cloudapp.azure.com
KEY="$HOME/.ssh/hateguard_azure"
AZ="$HOME/.local/share/azure-cli-venv/bin/az"
RG=hateguard-rg; VMNAME=hateguard-api
HERE="$(cd "$(dirname "$0")" && pwd)"
START_TXT="$HERE/backend_api_server/azure-deployment/start_vm.txt"   # gitignored; holds the subscription id
BACKUPS="$HOME/hateguard-backups"

step() { printf '\n== %s\n' "$*"; }
fail() { printf '\nNOT READY: %s\n' "$*" >&2; exit 1; }
vm() { ssh -i "$KEY" -o IdentitiesOnly=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 azureuser@"$HOST" "$@"; }

# Seeding is meant for 10:00-19:00 Halifax time (post ages and day boundaries; the VM switches off at 05:00 UTC).
H=$(TZ=America/Halifax date +%H)
if (( 10#$H < 10 || 10#$H >= 19 )); then
  read -r -p "It is $(TZ=America/Halifax date +%H:%M) in Halifax, outside 10:00-19:00. Continue anyway? [y/N] " a
  [[ "$a" == [yY] ]] || fail "stopped by you (outside the session hours)."
fi

step "1/5 Azure VM"
SUB=$(grep -oE -- '--subscription [^ ]+' "$START_TXT" | head -1 | awk '{print $2}')
[[ -n "$SUB" ]] || fail "no subscription id found in $START_TXT"
POWER=$("$AZ" vm show -d --subscription "$SUB" -g "$RG" -n "$VMNAME" --query powerState -o tsv 2>/dev/null) \
  || fail "Azure sign-in has expired. Run: $AZ login --tenant 60b81999-0b7f-412d-92a3-e17d8ae9e3e0 --scope https://management.core.windows.net//.default   then run this script again."
echo "power state: $POWER"
if [[ "$POWER" != "VM running" ]]; then
  echo "starting the VM (about 2 minutes)..."
  "$AZ" vm start --subscription "$SUB" -g "$RG" -n "$VMNAME" -o none
fi

step "2/5 API health"
HEALTH=""
for _ in $(seq 1 36); do
  HEALTH=$(curl -s -m 8 "https://$HOST/health" || true)
  [[ "$HEALTH" == *'"status":"ok"'* ]] && break
  sleep 10
done
[[ "$HEALTH" == *'"status":"ok"'* ]] || fail "the API did not answer within 6 minutes. Try: ssh ... 'sudo systemctl restart hateguard-api' (plans/study-session-prep.md, 'If something fails')."
python3 - "$HEALTH" <<'PY' || fail "the API health check failed (see above)."
import json, sys
h = json.loads(sys.argv[1]); t = h.get("temperatures", {}); bad = []
if h.get("model_set") != "original": bad.append(f"model_set is {h.get('model_set')}, must be original")
if h.get("use_openai_moderation") is not False: bad.append("OpenAI moderation is not off")
if abs(t.get("igbo", 0) - 1.6416) > 0.001: bad.append(f"igbo temperature {t.get('igbo')}, expected 1.6416")
if abs(t.get("yoruba", 0) - 2.2699) > 0.001: bad.append(f"yoruba temperature {t.get('yoruba')}, expected 2.2699")
for b in bad: print("  " + b)
print("  model set original, moderation off, temperatures igbo %.4f, yoruba %.4f" % (t.get("igbo", 0), t.get("yoruba", 0)) if not bad else "")
sys.exit(1 if bad else 0)
PY

step "3/5 Back up the database"
mkdir -p "$BACKUPS"
NAME=backup-$(date -u +%Y%m%d-%H%M).db
vm "cd / && sudo -u hateguard /opt/hateguard/venv/bin/python -c 'import sqlite3; sqlite3.connect(\"/opt/hateguard/data/dashboard.db\").backup(sqlite3.connect(\"/opt/hateguard/backups/$NAME\"))'"
vm "sudo cat /opt/hateguard/backups/$NAME" > "$BACKUPS/$NAME"
CHECK=$(python3 -c "import sqlite3, sys; print(sqlite3.connect(sys.argv[1]).execute('pragma integrity_check').fetchone()[0])" "$BACKUPS/$NAME")
[[ "$CHECK" == "ok" ]] || fail "the backup copy failed its integrity check ($BACKUPS/$NAME)."
echo "  $BACKUPS/$NAME (integrity ok)"

step "4/5 Reseed (about 1 minute; 10-20 minutes if explanations must be computed)"
LOG="$BACKUPS/seed-$(date -u +%Y%m%d-%H%M).log"
set +e
vm "cd / && sudo -u hateguard -H bash -c 'cd /opt/hateguard/app/backend_api_server && /opt/hateguard/venv/bin/python scripts/seed.py'" 2>&1 | tee "$LOG"
RC=${PIPESTATUS[0]}
set -e
(( RC == 0 )) || fail "the seed exited with code $RC (log: $LOG). See 'If something fails' in plans/study-session-prep.md."
MISSING=0
for want in \
  "Environment: test; database: SQLite /opt/hateguard/data/dashboard.db" \
  "igbo: revision 21390bab, temperature 1.6416" \
  "yoruba: revision bd3f382f, temperature 2.2699" \
  "All 12 study posts match their labels and P(Hate) bounds." \
  "org 1: HateGuard Study Forum, user1@test.com, 12 posts" \
  "org 2: Lagos Community Media, the platform admin, 20 posts" \
  "All explanations are cached. Seed complete."; do
  grep -qF -- "$want" "$LOG" || { echo "  missing: $want"; MISSING=1; }
done
(( MISSING == 0 )) || fail "the seed output is missing expected lines (log: $LOG)."

step "5/5 Dashboard"
CODE=$(curl -s -o /dev/null -w '%{http_code}' -m 15 https://hateguard.vercel.app/ || true)
[[ "$CODE" == 200 ]] || fail "https://hateguard.vercel.app answered $CODE."
echo "  https://hateguard.vercel.app answers 200"

D1=$(date -v-14d '+%d %B %Y'); D2=$(date -v-2d '+%d %B %Y')
cat <<EOF

READY for the next participant.
  - T3 dates for the task card: between $D1 and $D2
  - Open the dashboard in a fresh private (incognito) window; sign in as user1@test.com (password: SEED_PASSWORD in .env).
  - The VM switches itself off at 05:00 UTC (01:00 Halifax time in winter, 02:00 in summer).
EOF
