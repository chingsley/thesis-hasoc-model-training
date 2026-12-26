#!/usr/bin/env bash
# Switch the study VM on or off by hand, to save Azure credit when it is not in use.
#
#   ~/Downloads/Dalhousie_MCS_courses/thesis/thesis_hasoc/vm.sh off      # deallocate (compute billing stops)
#   ~/Downloads/Dalhousie_MCS_courses/thesis/thesis_hasoc/vm.sh on       # start, wait for the API (no reseed)
#   ~/Downloads/Dalhousie_MCS_courses/thesis/thesis_hasoc/vm.sh status
#
# Before a participant session, run prepare_session.sh instead: it also starts the VM, then reseeds.
# "off" uses deallocate, never "az vm stop" (a stopped but allocated VM is still billed).
# The nightly 05:00 UTC auto-shutdown stays on as a safety net.
set -euo pipefail

HOST=hateguard-d7bcc6.mexicocentral.cloudapp.azure.com
AZ="$HOME/.local/share/azure-cli-venv/bin/az"
RG=hateguard-rg; VMNAME=hateguard-api
HERE="$(cd "$(dirname "$0")" && pwd)"
START_TXT="$HERE/backend_api_server/azure-deployment/start_vm.txt"   # gitignored; holds the subscription id

fail() { printf '\n%s\n' "$*" >&2; exit 1; }
SUB=$(grep -oE -- '--subscription [^ ]+' "$START_TXT" | head -1 | awk '{print $2}')
[[ -n "$SUB" ]] || fail "No subscription id found in $START_TXT"
power() { "$AZ" vm show -d --subscription "$SUB" -g "$RG" -n "$VMNAME" --query powerState -o tsv 2>/dev/null; }
POWER=$(power) || fail "Azure sign-in has expired. Run: $AZ login --tenant 60b81999-0b7f-412d-92a3-e17d8ae9e3e0 --scope https://management.core.windows.net//.default   then run this again."

case "${1:-status}" in
  off)
    if [[ "$POWER" == "VM deallocated" ]]; then echo "Already off (VM deallocated)."; exit 0; fi
    echo "Switching the VM off (about 1 minute)..."
    "$AZ" vm deallocate --subscription "$SUB" -g "$RG" -n "$VMNAME" -o none
    echo "Now: $(power). The dashboard will show no data until you switch it on again."
    ;;
  on)
    if [[ "$POWER" != "VM running" ]]; then
      echo "Switching the VM on (about 2 minutes)..."
      "$AZ" vm start --subscription "$SUB" -g "$RG" -n "$VMNAME" -o none
    else
      echo "Already on (VM running)."
    fi
    printf 'Waiting for the API'
    for _ in $(seq 1 36); do
      if curl -s -m 8 "https://$HOST/health" | grep -q '"status":"ok"'; then
        printf '\nOn: the API answers. Data is as the last seed left it (run prepare_session.sh to reset it).\n'; exit 0
      fi
      printf '.'; sleep 10
    done
    fail "The VM is on but the API did not answer within 6 minutes (see plans/study-session-prep.md, 'If something fails')."
    ;;
  status)
    echo "VM: $POWER"
    if [[ "$POWER" == "VM running" ]]; then
      curl -s -m 8 "https://$HOST/health" | grep -q '"status":"ok"' && echo "API: answers" || echo "API: not answering yet"
    fi
    ;;
  *) fail "Usage: vm.sh on | off | status" ;;
esac
