#!/usr/bin/env bash
# The recording key: an HSM key in Cloud KMS that unwraps each recording's AES key. Recorders hold
# only its PUBLIC half (built into the firmware); only the pipeline service account may decrypt.
#
# When to run it (order matters):
#   1. ./infra/setup.sh       (key ring, pipeline service account)
#   2. ./infra/deploy.sh      (the pipeline Cloud Run service must exist: step 3 below updates it)
#   3. ./infra/setup_rec_key.sh            DRY RUN: checks the order and prints what it would do
#   4. APPLY=1 ./infra/setup_rec_key.sh    really does it (project owner; billable: an HSM key
#                                          is about $2.50/month)
#   5. firmware/recorder-idf/tools/fetch-rec-pubkey.sh   public half for the firmware build
# Safe to re-run: an existing key or binding is left as it is.
set -euo pipefail
cd -- "$(dirname -- "$0")"
. ./config.sh
APPLY="${APPLY:-0}"
say() { printf '\n== %s\n' "$*"; }
run() { if [[ "$APPLY" == 1 ]]; then "$@"; else printf '  would run:'; printf ' %q' "$@"; echo; fi; }

say "Checks (project $PROJECT_ID)"
ok=1
if gcloud kms keyrings describe "$REC_KMS_KEYRING" --location "$REC_KMS_LOCATION" >/dev/null 2>&1; then
  echo "  key ring $REC_KMS_KEYRING ($REC_KMS_LOCATION): found"
else
  echo "  key ring $REC_KMS_KEYRING ($REC_KMS_LOCATION): MISSING - run ./infra/setup.sh first"; ok=0
fi
if gcloud iam service-accounts describe "$PIPELINE_SA" >/dev/null 2>&1; then
  echo "  pipeline service account: found"
else
  echo "  pipeline service account $PIPELINE_SA: MISSING - run ./infra/setup.sh first"; ok=0
fi
if gcloud run services describe "$PIPELINE_SERVICE" --region "$REGION" >/dev/null 2>&1; then
  echo "  pipeline service ($REGION): deployed"
else
  echo "  pipeline service $PIPELINE_SERVICE ($REGION): NOT DEPLOYED - run ./infra/deploy.sh first"; ok=0
fi
KEY_EXISTS=0
if gcloud kms keys describe "$REC_KMS_KEY" --location "$REC_KMS_LOCATION" --keyring "$REC_KMS_KEYRING" >/dev/null 2>&1; then
  KEY_EXISTS=1; echo "  recording key $REC_KMS_KEY: already exists (will not be re-created)"
else
  echo "  recording key $REC_KMS_KEY: not created yet"
fi
if [[ "$ok" != 1 ]]; then
  echo; echo "Stopped: fix the MISSING items above in that order, then run this again. Nothing was changed." >&2
  exit 1
fi

say "$([[ "$APPLY" == 1 ]] && echo "Applying" || echo "Dry run: nothing is changed")"
[[ "$KEY_EXISTS" == 1 ]] || run gcloud kms keys create "$REC_KMS_KEY" --location "$REC_KMS_LOCATION" --keyring "$REC_KMS_KEYRING" \
  --purpose asymmetric-encryption --default-algorithm rsa-decrypt-oaep-3072-sha256 --protection-level hsm
run gcloud kms keys add-iam-policy-binding "$REC_KMS_KEY" --location "$REC_KMS_LOCATION" --keyring "$REC_KMS_KEYRING" \
  --member "serviceAccount:${PIPELINE_SA}" --role roles/cloudkms.cryptoKeyDecrypter
run gcloud run services update "$PIPELINE_SERVICE" --region "$REGION" --update-env-vars "REC_KMS_KEYRING_PATH=${REC_KMS_KEYRING_PATH}"

if [[ "$APPLY" == 1 ]]; then
  echo; echo "Done. Next: firmware/recorder-idf/tools/fetch-rec-pubkey.sh 1 local/recording_pubkey.pem"
else
  echo; echo "Nothing was created. When the checks above all pass and the project owner agrees to the cost"
  echo "(HSM key, about \$2.50/month), run:  APPLY=1 ./infra/setup_rec_key.sh"
fi
