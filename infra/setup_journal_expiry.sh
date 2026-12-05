#!/usr/bin/env bash
# OPTIONAL: run the activity-journal expiry every month as a BigQuery scheduled query.
# After JOURNAL_RETENTION_DAYS (default 1095 = 3 years) the student id is blanked in old journal rows; the rows
# stay (infra/journal_expire.py has the same logic for a manual run and for a look: --print-sql).
#
# Needs: ./infra/setup_journal.sh done. A dry run unless APPLY=1:
#   ./infra/setup_journal_expiry.sh            # prints what it would do
#   APPLY=1 ./infra/setup_journal_expiry.sh    # creates the legal_hold table and the scheduled query
#
# - legal_hold table ($JOURNAL_DATASET.$JOURNAL_HOLD_TABLE): ids of students on legal hold, one row '*' for a
#   whole-school hold. infra/legal_hold.py keeps it in step with the bucket's hold list. The scheduled query reads
#   it, skips held students, and does nothing at all while a whole-school hold is on.
# - The query runs with the credentials of whoever creates it, unless you set EXPIRY_SERVICE_ACCOUNT=<sa email>
#   (it needs roles/bigquery.dataEditor on the journal dataset and roles/bigquery.jobUser on the project). A
#   person's credentials stop working if the account is removed: use a service account for a long-lived school.
# - Safe to re-run: an existing table or schedule is left alone.
set -euo pipefail
cd -- "$(dirname -- "$0")"
. ./config.sh
APPLY="${APPLY:-0}"
HOLD_TABLE="${JOURNAL_HOLD_TABLE:-legal_hold}"
NAME="goalvera-journal-expiry"
say() { printf '\n== %s\n' "$*"; }

SQL="$(python3 ./journal_expire.py --print-sql)"
say "Scheduled query (monthly, 1st of the month 03:00 UTC), as written by journal_expire.py"
echo "$SQL"

if [[ "$APPLY" != 1 ]]; then
  say "Dry run: nothing created. Run  APPLY=1 ./infra/setup_journal_expiry.sh  to create the table and schedule."
  exit 0
fi

say "Enabling BigQuery Data Transfer (scheduled queries)"
gcloud services enable bigquerydatatransfer.googleapis.com

say "Hold table $JOURNAL_DATASET.$HOLD_TABLE"
if bq show --format=none "$PROJECT_ID:$JOURNAL_DATASET.$HOLD_TABLE" >/dev/null 2>&1; then echo "  exists"
else bq mk --table "$PROJECT_ID:$JOURNAL_DATASET.$HOLD_TABLE" student_id:STRING:REQUIRED,held_at:TIMESTAMP; fi
python3 ./legal_hold.py mirror        # fills it from the bucket's hold list (empty if no hold)

say "Scheduled query $NAME"
if bq ls --transfer_config --transfer_location="$REGION" --project_id="$PROJECT_ID" --format=json 2>/dev/null \
     | python3 -c "import json,sys; sys.exit(0 if any(t.get('displayName')=='$NAME' for t in json.load(sys.stdin) or []) else 1)"; then
  echo "  already exists: left as it is (delete it in the BigQuery console to change the schedule or retention)"
else
  PARAMS="$(python3 -c "import json,sys; print(json.dumps({'query': sys.argv[1]}))" "$SQL")"
  EXTRA=(); [[ -n "${EXPIRY_SERVICE_ACCOUNT:-}" ]] && EXTRA=(--service_account_name="$EXPIRY_SERVICE_ACCOUNT")
  bq mk --transfer_config --project_id="$PROJECT_ID" --location="$REGION" --data_source=scheduled_query \
    --display_name="$NAME" --schedule="1 of month 03:00" --params="$PARAMS" ${EXTRA[@]+"${EXTRA[@]}"}
fi
say "Done. Check it in BigQuery -> Scheduled queries. A manual run: ./infra/journal_expire.py"
