#!/usr/bin/env bash
# End-to-end verification of Phase 1 against the running local lab:
#   make lab-up   # first (builds + starts postgres, control plane, chatbot)
#   bash scripts/verify-phase1.sh
set -euo pipefail

BASE_URL="${1:-https://localhost:8443}"
CA="infra/certs/out/ca.crt"
CERT="infra/certs/out/node-rag-chatbot.crt"
KEY="infra/certs/out/node-rag-chatbot.key"

command -v curl >/dev/null || { echo "missing curl" >&2; exit 1; }
command -v docker >/dev/null || { echo "missing docker" >&2; exit 1; }
command -v python3 >/dev/null || { echo "missing python3" >&2; exit 1; }

log() { echo "==> $*"; }
die() { echo "FAIL: $*" >&2; exit 1; }

with_client() { curl -sS --cacert "$CA" --cert "$CERT" --key "$KEY" "$@"; }
no_client()   { curl -sS --cacert "$CA" "$@"; }

# ---------------------------------------------------------------- 1. inventory
log "1. chatbot node online in GET /v1/inventory"
JSON=$(with_client "$BASE_URL/v1/inventory")
echo "$JSON" | python3 -c '
import json, sys
inv = json.load(sys.stdin)
hosts = {n["host_id"]: n["status"] for n in inv["nodes"]}
print("nodes:", hosts)
assert hosts.get("node-rag-chatbot") == "online", f"chatbot node not online: {hosts}"
wl = [n["workloads"] for n in inv["nodes"] if n["host_id"] == "node-rag-chatbot"][0]
assert wl and wl[0]["sbom_digest"], "workload has no sbom digest"
print("ok: chatbot node online, workload digest present")
' || die "inventory check failed"

# ---------------------------------------------------------------- 2. mTLS rejects
log "2. mTLS rejects unauthenticated requests"
{ no_client "$BASE_URL/v1/inventory" >/dev/null && die "no-cert curl succeeded"; } || true
{ curl -sS --cacert "$CA" "$BASE_URL/v1/inventory" >/dev/null && die "CA-only curl succeeded"; } || true
echo "ok: unauthenticated requests rejected"

# ---------------------------------------------------------------- 3. mTLS accepts valid node cert
log "3. valid node certificate accepted"
with_client "$BASE_URL/v1/inventory" >/dev/null && echo ok

# ---------------------------------------------------------------- 4. digest flip
log "4. dependency change flips sbom_digest within one heartbeat window"
BASE_DIGEST=$(echo "$JSON" | python3 -c "
import json, sys
inv = json.load(sys.stdin)
wl = [n['workloads'] for n in inv['nodes'] if n['host_id'] == 'node-rag-chatbot'][0]
print(wl[0]['sbom_digest'])
")

log "installing six into the running chatbot container (dependency change)"
docker compose exec -T rag-chatbot pip install --quiet --no-cache-dir six==1.16.0

log "restarting chatbot so the SDK re-enumerates at startup"
docker compose restart rag-chatbot
log "waiting for heartbeat (window is 90 s)"
sleep 40

NEW_JSON=$(with_client "$BASE_URL/v1/inventory")
NEW_DIGEST=$(echo "$NEW_JSON" | python3 -c "
import json, sys
inv = json.load(sys.stdin)
wl = [n['workloads'] for n in inv['nodes'] if n['host_id'] == 'node-rag-chatbot'][0]
print(wl[0]['sbom_digest'])
")

[ "$BASE_DIGEST" != "$NEW_DIGEST" ] || die "sbom_digest unchanged ($BASE_DIGEST)"
echo "ok: digest flipped $BASE_DIGEST -> $NEW_DIGEST"
echo "PHASE 1 VERIFIED"
