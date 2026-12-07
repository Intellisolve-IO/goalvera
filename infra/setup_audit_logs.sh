#!/usr/bin/env bash
# Data Access audit logs for the Google services that hold or process school data.
# Idempotent; safe to re-run. Project-level IAM audit config only (nothing else changes):
# ADMIN_READ, DATA_READ and DATA_WRITE for each service in $AUDIT_LOG_SERVICES (infra/config.sh):
#   Cloud Storage (recordings bucket), Cloud KMS (keys), Vertex AI (Gemini), Speech-to-Text,
#   BigQuery (activity journal), Secret Manager, Identity Platform (sign-in).
# Admin Activity audit logs are always on in Google Cloud; these add who READ or CHANGED data.
#
# Where they go: Cloud Logging, _Default bucket, kept $LOG_RETENTION_DAYS days (setup.sh). If your
# district must keep access records longer, route them to a longer-retention log bucket (a project
# owner: Logging -> Log router). Data Access logs are billable past the free Logging allotment;
# Cloud Storage reads make the most entries. Logs carry ids, object paths and caller emails, not
# audio or transcript text.
#
#   ./infra/setup_audit_logs.sh           turn them on (project owner / securityAdmin)
#   ./infra/setup_audit_logs.sh --check   read-only: which services are on
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/config.sh"
CHECK=0
case "${1:-}" in --check) CHECK=1 ;; "") ;; *) echo "usage: $0 [--check]" >&2; exit 2 ;; esac

POLICY="$(mktemp)"; NEW="$(mktemp)"; trap 'rm -f "$POLICY" "$NEW"' EXIT
gcloud projects get-iam-policy "$PROJECT_ID" --format=json >"$POLICY"
rc=0
SERVICES="$AUDIT_LOG_SERVICES" CHECK="$CHECK" python3 - "$POLICY" "$NEW" <<'PY' || rc=$?
import json, os, sys
src, dst = sys.argv[1], sys.argv[2]
policy = json.load(open(src))
want = ["ADMIN_READ", "DATA_READ", "DATA_WRITE"]
configs = policy.setdefault("auditConfigs", [])
by_service = {c.get("service"): c for c in configs}
missing = []
for svc in os.environ["SERVICES"].split():
    c = by_service.get(svc)
    if c is None:
        c = {"service": svc, "auditLogConfigs": []}
        configs.append(c); by_service[svc] = c
    have = {x.get("logType"): x for x in c.setdefault("auditLogConfigs", [])}
    gaps = [t for t in want if t not in have]
    for t in gaps:
        c["auditLogConfigs"].append({"logType": t})
    print(f"  {svc}: {'on' if not gaps else 'missing ' + ', '.join(gaps)}")
    missing += gaps
policy["version"] = max(int(policy.get("version", 1)), 3)  # keep conditional bindings intact
json.dump(policy, open(dst, "w"))
if os.environ["CHECK"] == "1":
    sys.exit(1 if missing else 0)
sys.exit(3 if missing else 0)  # 3 = changes to write
PY
if [[ "$rc" == 0 ]]; then
  echo "Data Access audit logs: on for every listed service (nothing to change)"
  exit 0
fi
if [[ "$CHECK" == 1 ]]; then
  echo "Data Access audit logs: some are off (run ./infra/setup_audit_logs.sh to turn them on)"
  exit 1
fi
[[ "$rc" == 3 ]] || exit "$rc"
# set-iam-policy carries the etag from get-iam-policy, so a concurrent edit makes this fail
# instead of overwriting someone else's change; just re-run.
gcloud projects set-iam-policy "$PROJECT_ID" "$NEW" --format=none
echo "Data Access audit logs turned on (ADMIN_READ, DATA_READ, DATA_WRITE)."
