# Shared deployment settings. Every project-specific value comes from the environment
# or from infra/deploy.env (copy infra/deploy.env.example; that file is gitignored).
# Override any value by exporting it before running a script, e.g.
#   PROJECT_ID=my-school-project ./infra/setup.sh
HERE_CFG="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
[ -f "$HERE_CFG/deploy.env" ] && . "$HERE_CFG/deploy.env"
: "${PROJECT_ID:?set PROJECT_ID (your Google Cloud project id), e.g. in infra/deploy.env}"
: "${PRODUCT_NAME:=Goalvera}"
: "${PRODUCT_HOMEPAGE:=https://goalvera.app}"

: "${REGION:=us-east1}"                 # bucket, KMS key, Cloud Run, Eventarc
: "${SPEECH_LOCATION:=us}"              # Chirp 3 runs only in the "us"/"eu" multi-regions
: "${GEMINI_LOCATION:=us}"              # Gemini 3.x Flash is served from the "us" multi-region
: "${GEMINI_MODEL:=gemini-3.8-flash}"
: "${KEYRING:=goalvera}"
: "${KEY:=recordings}"
: "${BUCKET:=${PROJECT_ID}-recordings}"
: "${AUDIO_RETENTION_DAYS:=7}"          # checklist row 33
: "${DERIVED_RETENTION_DAYS:=30}"       # transcripts + drafts; placeholder until the school's data agreement sets it
: "${LOG_RETENTION_DAYS:=7}"            # Cloud Logging _Default bucket
: "${UPLOAD_SA_NAME:=upload-api}"
: "${PIPELINE_SA_NAME:=pipeline}"
: "${TRIGGER_SA_NAME:=pipeline-trigger}"
: "${BUILD_SA_NAME:=builder}"
: "${UPLOAD_SERVICE:=upload-api}"
: "${PIPELINE_SERVICE:=pipeline}"

UPLOAD_SA="${UPLOAD_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
PIPELINE_SA="${PIPELINE_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
TRIGGER_SA="${TRIGGER_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
BUILD_SA="${BUILD_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
KMS_KEY="projects/${PROJECT_ID}/locations/${REGION}/keyRings/${KEYRING}/cryptoKeys/${KEY}"

# Never rely on (or change) the machine's default gcloud project.
export CLOUDSDK_CORE_PROJECT="${PROJECT_ID}"

# Recorder OTA (firmware 0.8.0). These scripts do not create the bucket or the
# signing secret. The private key is Secret Manager secret $OTA_SIGNING_SECRET
# in $PROJECT_ID. The public half is firmware/recorder-idf/main/ota_pubkey.c.
# See firmware/recorder-idf/docs/ota.md. The bucket must not be publicly writable.
# OTA_BUCKET defaults to ${PROJECT_ID}-firmware.
: "${OTA_BUCKET:=${PROJECT_ID}-firmware}"
: "${OTA_SIGNING_SECRET:=recorder-ota-signing-key}"

# School shown on the review site. everyday-heroes is the fictional demo school
# (Everyday Heroes Academy, roster app/samples/demo_roster.json). demo-school is
# the placeholder profile (badge DS; roster app/samples/profiles/demo-school/).
: "${SCHOOL_PROFILE:=everyday-heroes}"
# A real school sets SCHOOL_PROFILE to its own short id (e.g. myschool). The two fictional demo
# profiles keep the demo's defaults below (staff.example mail domains, materials models in
# "global", the custom-domain mapping for staff.example, deploys only from main). Any other
# profile gets the school defaults: no demo domains, US-region materials models, and the deploy
# checks in deploy_review.sh (require_school_settings) that stop on a missing setting.
case "$SCHOOL_PROFILE" in
  everyday-heroes|demo-school) GOALVERA_DEMO_PROFILE=1 ;;
  *) GOALVERA_DEMO_PROFILE=0 ;;
esac

# Hosted review screen (Cloud Run + Identity Platform)
: "${REVIEW_SERVICE:=review}"
: "${REVIEW_SA_NAME:=review-web}"
: "${REVIEW_DOMAIN:?set REVIEW_DOMAIN (hostname of your review site)}"
: "${REVIEW_API_KEY_NAME:=review-web}"
# The browser API key's value lives in Secret Manager (created once by setup_review.sh as a
# project owner). Cloud Run injects it as IDP_API_KEY, so deploys never list or read API keys.
: "${REVIEW_API_KEY_SECRET:=review-web-api-key}"
# Bug markers: the review service files teachers' Bug reports as issues here, with a
# fine-grained GitHub token kept in this Secret Manager secret (read at run time by review-web;
# infra/setup_bug_reports.sh). Never a personal gh login.
: "${GITHUB_ISSUES_SECRET:=github-issues-token}"
: "${GITHUB_ISSUES_REPO:=}"                     # owner/repo; empty = bug reports off
REVIEW_SA="${REVIEW_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
# Weekly lesson planner AI drafts: live = Vertex Gemini in this project, same model and
# location as the pipeline (GEMINI_MODEL / GEMINI_LOCATION above); off = no AI buttons (offline =
# the local stand-in). live needs review-web to hold Vertex AI access: deploy_review.sh checks it
# and stops if it is missing; it never grants it.
: "${PLANNER_AI:=live}"

# Classroom materials from Teacher Notes.
# Email: Gmail API, single-mailbox OAuth consent (gmail.send only) from the sender mailbox below;
# From is MAILER_FROM (defaults to the sender mailbox). The OAuth client
# and the refresh token live in two Secret Manager secrets that only review-web can read
# (infra/setup_materials.sh creates them, infra/mailer_consent.py fills them). No domain-wide delegation.
: "${PROFILE_SELF_EDIT_ACCESS:=off}"           # My profile: on = people may change their own role / email
: "${MATERIALS_EMAIL_DEFAULT:=on}"             # demo school: on until an admin turns it off (logged)
# Recipients must be in these domains (comma-separated). Demo profiles: staff.example.
# A school must set its own staff domain in infra/deploy.env (deploy_review.sh stops if unset).
if [[ "$GOALVERA_DEMO_PROFILE" == 1 ]]; then : "${MATERIALS_MAIL_DOMAINS:=staff.example}"; else : "${MATERIALS_MAIL_DOMAINS:=}"; fi
# Weekly parent email: demo redirect on by default (every parent
# email goes to the teacher's own inbox); an admin can change it in Settings (logged).
: "${PARENT_EMAIL_REDIRECT_DEFAULT:=on}"
# Parent email records (send log + redirect setting under parent_email/) are deleted after 12 months
# (bucket lifecycle rule, merged into the existing rules by infra/setup_demo_gaps.sh;.
: "${PARENT_EMAIL_RETENTION_DAYS:=365}"
# Sign-in providers for the review site: password + Google.
# Enable the Google provider in Identity Platform first (./infra/setup_google_signin.sh --check).
# The server refuses tokens from any provider not listed, so the button and the server always agree;
# set "password" to switch Google sign-in off again (redeploy).
: "${IDP_PROVIDERS:=password,google.com}"
: "${MAILER_SENDER_MAILBOX:=}"                 # e.g. notifications@your-domain
# From address (an alias of the sender mailbox) and the only domain the parent-email redirect may
# send to. Demo profiles: staff.example. Schools: MAILER_FROM defaults to the sender mailbox and the
# redirect domain to the first MATERIALS_MAIL_DOMAINS entry.
if [[ "$GOALVERA_DEMO_PROFILE" == 1 ]]; then
  : "${MAILER_FROM:=notifications@staff.example}"
  : "${PARENT_EMAIL_REDIRECT_DOMAIN:=staff.example}"
else
  : "${MAILER_FROM:=${MAILER_SENDER_MAILBOX}}"
  : "${PARENT_EMAIL_REDIRECT_DOMAIN:=${MATERIALS_MAIL_DOMAINS%%,*}}"
fi
: "${MAILER_CLIENT_SECRET:=mailer-oauth-client}"
: "${MAILER_TOKEN_SECRET:=mailer-refresh-token}"
: "${MATERIALS_SVG_MODEL:=gemini-3.8-flash}"       # SVG drafts (text model; verified in this project Oct 10)
# Where the materials models run. Demo profiles keep "global" (verified Oct 10). Schools default
# to a US region so classroom materials prompts stay in the US; override if the model isn't
# offered there (check Vertex AI model availability for your region).
if [[ "$GOALVERA_DEMO_PROFILE" == 1 ]]; then : "${MATERIALS_SVG_LOCATION:=global}"; else : "${MATERIALS_SVG_LOCATION:=us-central1}"; fi
: "${MATERIALS_IMAGE_MODEL:=gemini-3.1-flash-lite-image}"   # photo-style flashcards (image model, ~2/min quota; paced)
if [[ "$GOALVERA_DEMO_PROFILE" == 1 ]]; then : "${MATERIALS_IMAGE_LOCATION:=global}"; else : "${MATERIALS_IMAGE_LOCATION:=us-central1}"; fi

# Admin activity journal: this school's own BigQuery dataset, add-only for the app
: "${JOURNAL_DATASET:=goalvera_journal}"
: "${JOURNAL_TABLE:=activity}"
: "${JOURNAL_REPORTS_DATASET:=goalvera_journal_reports}"   # authorized view only; reports read here
: "${JOURNAL_READER_SA_NAME:=journal-reader}"
: "${JOURNAL_RETENTION_DAYS:=1095}"          # activity journal: after 3 years the student id is blanked, rows kept
: "${JOURNAL_HOLD_TABLE:=legal_hold}"       # students on legal hold (infra/legal_hold.py, setup_journal_expiry.sh)
: "${JOURNAL_APPEND_ROLE:=journalAppender}"
: "${JOURNAL_MAX_BYTES:=1073741824}"     # per report query (1 GiB)
JOURNAL_READER_SA="${JOURNAL_READER_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

#. Recorders hold
# only the public half; the pipeline SA may decrypt. See infra/setup_rec_key.sh.
: "${REC_KMS_LOCATION:=${REGION}}"
: "${REC_KMS_KEYRING:=${KEYRING}}"
: "${REC_KMS_KEY:=recording-wrap}"   # "recordings" is the bucket CMEK key
REC_KMS_KEYRING_PATH="projects/${PROJECT_ID}/locations/${REC_KMS_LOCATION}/keyRings/${REC_KMS_KEYRING}"

# Custom domain for the review site (deploy_review.sh). REVIEW_VERIFIED_DOMAIN is the domain you
# verified in Google Search Console (gcloud domains verify <domain>) that REVIEW_DOMAIN sits under,
# e.g. REVIEW_DOMAIN=review.myschool.org + REVIEW_VERIFIED_DOMAIN=myschool.org. Empty = no mapping
# is created and the review site stays on its https://review-<project number>.<region>.run.app address.
if [[ "$GOALVERA_DEMO_PROFILE" == 1 ]]; then : "${REVIEW_VERIFIED_DOMAIN:=staff.example}"; else : "${REVIEW_VERIFIED_DOMAIN:=}"; fi

# Where deploy_review.sh may deploy from. 1 = only a clean checkout of origin/main (the demo's
# rule since Oct 9; ALLOW_NON_MAIN=1 is the emergency override). 0 = also a release tag, or a copy
# with no git history (ZIP download), with a warning; other branches and local edits still stop.
if [[ "$GOALVERA_DEMO_PROFILE" == 1 ]]; then : "${DEPLOY_REQUIRE_MAIN:=1}"; else : "${DEPLOY_REQUIRE_MAIN:=0}"; fi

# Data Access audit logs (setup_audit_logs.sh): the services that read or write school data.
# On by default for a real school, off for the demo profiles (setup.sh runs setup_audit_logs.sh).
if [[ "$GOALVERA_DEMO_PROFILE" == 1 ]]; then : "${AUDIT_LOGS:=0}"; else : "${AUDIT_LOGS:=1}"; fi
: "${AUDIT_LOG_SERVICES:=storage.googleapis.com cloudkms.googleapis.com aiplatform.googleapis.com speech.googleapis.com bigquery.googleapis.com secretmanager.googleapis.com identitytoolkit.googleapis.com}"

# Settings a real school must set before the review deploy. Demo profiles skip this.
require_school_settings() {
  [[ "$GOALVERA_DEMO_PROFILE" == 1 ]] && return 0
  local missing=() v
  [[ -n "$MATERIALS_MAIL_DOMAINS" ]] || missing+=("MATERIALS_MAIL_DOMAINS (your staff email domain, e.g. myschool.org)")
  for v in MATERIALS_MAIL_DOMAINS MAILER_FROM PARENT_EMAIL_REDIRECT_DOMAIN REVIEW_DOMAIN REVIEW_VERIFIED_DOMAIN MAILER_SENDER_MAILBOX; do
    case "${!v:-}" in
      *staff.example*|*example.org*|*example.com*) missing+=("$v (still a demo/example value: ${!v})") ;;
    esac
  done
  if [[ -n "$REVIEW_VERIFIED_DOMAIN" && "$REVIEW_DOMAIN" != "$REVIEW_VERIFIED_DOMAIN" && "$REVIEW_DOMAIN" != *".$REVIEW_VERIFIED_DOMAIN" ]]; then
    missing+=("REVIEW_VERIFIED_DOMAIN ($REVIEW_VERIFIED_DOMAIN) must be REVIEW_DOMAIN ($REVIEW_DOMAIN) or a parent of it")
  fi
  if (( ${#missing[@]} )); then
    printf 'refusing to deploy: set these in infra/deploy.env (see infra/deploy.env.example):\n' >&2
    printf '  - %s\n' "${missing[@]}" >&2
    echo "Nothing was deployed." >&2
    return 1
  fi
}
