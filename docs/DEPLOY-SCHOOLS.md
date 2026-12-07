# Deploy Goalvera in your school's Google Cloud (a guide for IT managers)

This guide is for the person at a school or district who has been asked to "stand up Goalvera" and has **not** deployed software before. You do not need to be a developer. You need patience, a Google Cloud account, and an AI assistant such as Claude to explain each step as you go.

Everything here comes from the scripts in this repository (`infra/`, `firmware/recorder-idf/`). Where the repository is missing something a school needs, this guide says so plainly in **[Known gaps](#known-gaps-read-this-first)** instead of guessing.

> **The Hosyond ESP32-S3 3.5" board is the only supported classroom recorder.** Other boards in the tree are unsupported.

**Time:** plan on a focused half day for the cloud side, plus another hour or two for the first recorder. Most of that is waiting for builds.

---

## Contents

1. [Known gaps (read this first)](#known-gaps-read-this-first)
2. [What you need before you start](#what-you-need-before-you-start)
3. [What it costs](#what-it-costs)
4. [How to use Claude (or any AI) safely for this](#how-to-use-claude-or-any-ai-safely-for-this)
5. [The starter prompt](#the-starter-prompt)
6. [Phase 1. Get the code](#phase-1-get-the-code)
7. [Phase 2. Create the Google Cloud project, billing and a budget alert](#phase-2-create-the-google-cloud-project-billing-and-a-budget-alert)
8. [Phase 3. Write your settings file](#phase-3-write-your-settings-file)
9. [Phase 4. Enable the APIs and build the foundation](#phase-4-enable-the-apis-and-build-the-foundation)
10. [Phase 5. Set up sign-in and staff accounts](#phase-5-set-up-sign-in-and-staff-accounts)
11. [Phase 6. Deploy the backend and the review site](#phase-6-deploy-the-backend-and-the-review-site)
12. [Phase 7. Secrets and keys](#phase-7-secrets-and-keys)
13. [Phase 8. Verify the cloud side](#phase-8-verify-the-cloud-side)
14. [Phase 9. Build, flash and pair the Hosyond board](#phase-9-build-flash-and-pair-the-hosyond-board)
15. [Before you go live](#before-you-go-live)
16. [Phase 10. Day-2 operations](#phase-10-day-2-operations)
17. [Troubleshooting](#troubleshooting)
18. [License](#license)

---

## Known gaps (read this first)

The repository was written by the team that runs the Goalvera demo, then published. A fresh school will hit these. None is a reason to stop, but tell your AI assistant about them (the [starter prompt](#the-starter-prompt) does).

1. **Your roster is not turn-key.** `infra/deploy.sh` and `infra/deploy_review.sh` copy `app/samples/demo_roster.json` (the **fictional** Everyday Heroes Academy) to `gs://<project>-recordings/config/demo_roster.json` on every deploy. The review site uses that file for teachers, classes and students. There is no documented, supported way to load a real school roster, and nothing keeps a real roster from being overwritten by the next deploy. **Do not put real student names in a public fork.** Until this is fixed, treat your first deployment as a pilot on fictional data.
2. **Fixed: the custom domain comes from your settings.** `infra/deploy_review.sh` maps `REVIEW_DOMAIN` only when you set `REVIEW_VERIFIED_DOMAIN` in `infra/deploy.env` to a domain you verified with Google (`gcloud domains verify <your-domain>`) that `REVIEW_DOMAIN` sits under. Leave it unset at first: the script skips the mapping and prints the plain Cloud Run address (`https://review-<PROJECT_NUMBER>.us-east1.run.app`) to use.
3. **Fixed: you can deploy from a release tag or a ZIP download.** For a school (any `SCHOOL_PROFILE` other than the demo's), `infra/deploy_review.sh` accepts a clean `origin/main`, a clean release tag (for example `git checkout v1.2.0`), or a copy with no git history (a ZIP), and prints a WARNING for the last two. A git checkout with uncommitted edits to `app/` or `infra/` is still refused; commit them or set `ALLOW_NON_MAIN=1` if you know why. The demo profile still deploys only from `main` (`DEPLOY_REQUIRE_MAIN=1`).
4. **Fixed: the Python helpers read `infra/deploy.env`.** `device_token.py`, `review_allowlist.py`, `signin_accounts.py`, `delete_session.py`, `check_logs.py` and the rest take `PROJECT_ID` (and `BUCKET`) from `infra/deploy.env`, and stop with a clear message if it is missing instead of falling back to `example-project`. A value you `export` in the shell still wins.
5. **Partly fixed: no more demo mail defaults.** For a school, `MATERIALS_MAIL_DOMAINS` has no default and is required; `MAILER_FROM` defaults to your `MAILER_SENDER_MAILBOX` and `PARENT_EMAIL_REDIRECT_DOMAIN` to your first mail domain. `deploy_review.sh` refuses to deploy if any of them is empty or still says `staff.example`, `example.org` or `example.com`. **Still open:** the firmware's `RECORDER_UPLOAD_URL` defaults to `https://upload.example.org` and its OTA bucket and manifest URL to `example-project-firmware`. Set your own (Phase 9).
6. **The recorder firmware is built by you, not downloaded.** There is no published release. The build needs ESP-IDF 5.4.x, **your** recording public key from Cloud KMS, and your upload URL. The OTA signing key and bucket in the repo are placeholders, so a school build has no automatic update channel unless you create one (`firmware/recorder-idf/docs/ota.md`).
7. **Teacher Notes photo/QR setup is blocked on `main`.** On `main`, `infra/setup_media.sh` stops unless the project id is the demo's. The fix is in open pull request [#2](https://github.com/Intellisolve-IO/goalvera/pull/2). Skip that step until it is merged.
8. **Fixed: build permissions.** `infra/setup.sh` now gives the builder account every role `docs/PREVIEW.md` lists: `roles/run.builder`, `roles/logging.logWriter`, `roles/artifactregistry.writer` and `roles/storage.objectAdmin`. If you ran an older `setup.sh`, run it again (it is safe to re-run).
9. **Fixed: `infra/setup_rec_key.sh` checks the order.** It first checks that the key ring, the pipeline service account and the deployed pipeline service exist, and stops with the step to run if one is missing. It is still a dry run until you set `APPLY=1` (the HSM key costs about $2.50 a month), and it says so. It is safe to re-run.
10. **No Terraform.** `app/cloud-terraform/` is a stub. Everything is shell scripts.
11. **Fixed: one delete command per student, retention rules, legal hold.** `infra/delete_student.py <student_id> --yes` removes a student's sessions, planner data and parent-email records and blanks their id in the activity journal (rows stay). Planner data is deleted when the next school year starts (`infra/new_school_year.py`), not on a date. Activity-journal rows lose their student id after 3 years (`infra/journal_expire.py`, optionally monthly with `infra/setup_journal_expiry.sh`). A legal hold (`infra/legal_hold.py`) pauses all of this: data that would have been deleted is moved to a `trash/` area instead (kept, hidden from the app). See [Deleting data](#deleting-data-one-student-a-new-year-legal-hold). **Still open:** the roster and IEP entries are school-managed files that you remove by hand (Known gap 1), and there is no roster import yet, so nothing calls `new_school_year.py` automatically.
12. **Partly fixed: audit logs on, MFA by hand.** `infra/setup.sh` now turns on Google **Data Access audit logs** (who read or changed data) for Cloud Storage, Cloud KMS, Vertex AI, Speech-to-Text, BigQuery, Secret Manager and Identity Platform, through `infra/setup_audit_logs.sh` (`--check` only reports). They are kept for `LOG_RETENTION_DAYS` (7) days in the `_Default` log bucket and are billable past Logging's free allotment. **Staff MFA (two-step sign-in) is still yours to turn on**, in Google Workspace (or Identity Platform) for staff and in Google Cloud for project admins. An app-side check is a later item.
13. **Fixed: every roster name is masked before audio notes go to Gemini.** Besides the session student, all other students' names (first, last, every part) become "another student" and all teacher and staff names, with their "Ms./Mr./Dr." title, become "a staff member", one way, before the text is sent (`common/rostermask.py`). Limits: a name spelled differently from the roster, a nickname that is not in it, and anything written on a photo are not caught; a roster name that is also an ordinary word (for example "Will") is masked wherever it appears. The roster must be loaded for this to work (Known gap 1).
14. **Fixed: classroom-materials AI models run in the US.** For a school, `MATERIALS_SVG_LOCATION` and `MATERIALS_IMAGE_LOCATION` default to `us-central1` instead of `global`. Both can be changed in `infra/deploy.env`.

---

## What you need before you start

| You need | Why |
|---|---|
| A **Google Cloud billing account** you may attach to a new project | Everything runs in your own project. No free tier covers it all. |
| A person with **Owner** on a new project | The setup scripts create keys, service accounts and IAM bindings. |
| A **Google Workspace (or Cloud Identity) admin** reachable | To allow a new project, adjust org policies if something is blocked, and approve staff sign-in. |
| A **GitHub account** (optional) | Only if you want your own copy of the code to keep changes. |
| A computer with a web browser | You will work in **Google Cloud Shell**, a terminal inside your browser. No installs. |
| A **Mac, Windows or Linux computer with a USB port** | To flash the recorder. This part cannot be done in Cloud Shell. |
| A **Hosyond ESP32-S3 3.5" board**, a FAT32 microSD card, USB cable, the school Wi-Fi name and password | The recorder. |
| An **AI assistant** (Claude, or any) | To explain commands and read errors with you. |

Region: the scripts default to **us-east1** for storage, Cloud Run and keys, and the **us** multi-region for speech-to-text and Gemini. Goalvera as published targets US schools only.

---

## What it costs

Numbers below come from `infra/README.md` and the script comments. Prices change, so check Google's pricing pages before you rely on them.

- **Idle:** Cloud Run services scale to zero. The bucket's software KMS key is about **$0.06 per month**. The recording-wrap key is an HSM key, about **$2.50 per month** (comment in `infra/setup_rec_key.sh`).
- **Per recorded session:** speech-to-text about **$0.016 per audio minute** (about $0.72 for 45 minutes) plus roughly **one cent** of Gemini.
- **Sign-in:** Identity Platform email sign-in is free up to 50,000 monthly active users.
- **The demo project** that these scripts came from ran with a **$10 budget alert**. Set one for yourself in Phase 2.

---

## How to use Claude (or any AI) safely for this

1. **Use Cloud Shell.** It already has `gcloud`, `git`, `bq` and Python. You install nothing on your laptop.
2. **Give the AI the starter prompt first** (below), in a fresh chat, every time you start a new session.
3. **Ask it to explain every command before you run it.** "What does this do, what could go wrong, can I undo it?"
4. **Paste errors back word for word.** The whole red message, not a summary.
5. **Never paste secrets into the AI chat.** That means passwords, Wi-Fi passwords, device tokens, API keys, `.pem` files, OAuth client secrets and the contents of `infra/deploy.env` if it ever holds one. Project ids, bucket names and error text are fine.
6. **Before anything that deletes or overwrites, read the project id out loud.** Run `gcloud config get-value project` and `echo $PROJECT_ID`. Confirm it is **your school's project**, not a test one.
7. **Do one phase at a time** and stop when a check fails. Don't ask the AI to "just run everything".
8. **Commit nothing secret.** Device tokens (`*.token`), `infra/deploy.env`, `*.pem` and `infra/review_allowlist.json` are already in `.gitignore`. Keep them out of every repo, public or private.

---

## The starter prompt

Paste this into a new chat before you start. Fill in the two blanks.

```prompt
You are helping me, a school IT manager with no software-deployment experience, deploy the open-source Goalvera project (Apache 2.0) into my school's own Google Cloud project.

Repo: https://github.com/Intellisolve-IO/goalvera
The deployment guide is docs/DEPLOY-SCHOOLS.md in that repo. Read it first, then read infra/README.md and infra/config.sh. Only use steps that the repo's scripts and docs actually support. If something is missing, say so; do not invent commands.

My context: Google Cloud project id: ______ . Billing is set up: yes/no. I work in Google Cloud Shell. The only supported recorder is the Hosyond ESP32-S3 3.5" board. I am in the US.

Known problems in the repo (from the guide): the sample roster is fictional and overwritten on every deploy; deploy_review.sh maps a custom domain only if REVIEW_VERIFIED_DOMAIN is set; a ZIP or release-tag deploy works with a warning; the Python helpers read PROJECT_ID from infra/deploy.env; MATERIALS_MAIL_DOMAINS is required; the firmware needs my own upload URL and recording public key.

Rules for this chat:
1. Explain each command in plain English before I run it: what it does, what it changes, and whether I can undo it.
2. Before any command that deletes, overwrites or changes permissions, make me confirm the project id with `gcloud config get-value project` and `echo $PROJECT_ID`.
3. Never ask me for passwords, API keys, tokens or key files. If a step needs one, tell me where to type it myself (Secret Manager, Cloud Shell, the board's screen) without pasting it here.
4. One phase at a time. Stop after each phase and ask me what I saw.
5. If I paste an error, find the cause and give me the smallest fix. Do not suggest "owner on everything" or disabling security features unless you explain the risk.
6. Do not write real student names or data anywhere in the repo.

Confirm you understand, then ask me which phase I am on.
```

---

## Phase 1. Get the code

**Goal:** have a copy of the Goalvera repository inside Cloud Shell.

1. Go to <https://console.cloud.google.com> and sign in with the Google account that will administer this.
2. Click the **Activate Cloud Shell** icon (`>_`) at the top right. A terminal opens at the bottom of the page.
3. Get the code. The simplest way is to clone it directly:

   ```bash
   git clone https://github.com/Intellisolve-IO/goalvera.git
   cd goalvera
   git log -1 --oneline
   ```

   The last line should show a commit message. That proves you have a real git checkout, which the deploy scripts need. **Do not download the ZIP**: it has no git history, and `deploy_review.sh` will refuse to run.

   *Optional:* if you want to keep your own changes, create a **private** repository in your own GitHub account and push there. A fork of a public repo is public, so do not put your roster, settings or anything about students in a public fork.

4. Check the one rule from the repository's README: no recordings or secrets in git.

   ```bash
   git ls-files | grep -i -E '\.(wav|pcm|raw|mp3|m4a|flac|ogg|pem)$' || echo "clean"
   ```

   It should print `clean`.

**Prompt for Claude:**

```prompt
I am in Google Cloud Shell. I want to get the Goalvera code from https://github.com/Intellisolve-IO/goalvera (public repo, Apache 2.0). Walk me through cloning it, and explain why I should clone with git instead of downloading a ZIP (the repo's infra/deploy_review.sh checks that the checkout is a clean origin/main). Then tell me how to confirm the clone is good and what I should NOT commit if I later push it to my own GitHub repo (infra/deploy.env, device tokens, .pem files, infra/review_allowlist.json). Explain each command before I run it.
```

---

## Phase 2. Create the Google Cloud project, billing and a budget alert

**Goal:** a brand-new Google Cloud project, used only for Goalvera, with billing attached and an alert if spending surprises you.

Use a **new, dedicated project**. `gcloud projects delete` is how you shut it all down later (Phase 10), and that is only safe if nothing else lives there.

1. Pick a project id. It must be globally unique, lowercase, 6 to 30 characters, for example `myschool-goalvera`. Write it down.
2. In Cloud Shell:

   ```bash
   export PROJECT_ID=myschool-goalvera          # <- your id
   gcloud projects create "$PROJECT_ID" --name="Goalvera"
   gcloud billing accounts list
   ```

   If your school uses an organization, your admin may tell you to add `--organization=ORG_ID` or `--folder=FOLDER_ID` to the first command.
3. Attach billing (use the account id from the list, like `0X0X0X-0X0X0X-0X0X0X`):

   ```bash
   gcloud billing projects link "$PROJECT_ID" --billing-account=BILLING_ACCOUNT_ID
   gcloud billing projects describe "$PROJECT_ID"
   ```

   The second command should show `billingEnabled: true`.
4. Confirm you are Owner of the project: in the console go to **IAM & Admin → IAM** and check your account has the **Owner** role. The setup scripts create service accounts, keys and IAM bindings, which need it.
5. Create a **budget alert**: console → **Billing → Budgets & alerts → Create budget**. Choose this project, set an amount you are comfortable with (the demo used $10), and add email alerts at 50%, 90% and 100%.
6. Throughout the rest of the guide, every new Cloud Shell tab needs `export PROJECT_ID=...` again.

**Prompt for Claude:**

```prompt
I need to create a new, dedicated Google Cloud project for Goalvera, link billing, and add a budget alert. My proposed project id is ______. I work in Cloud Shell and I am a school IT manager. Explain what each gcloud command does before I run it. Cover: gcloud projects create, gcloud billing accounts list, gcloud billing projects link, and how to check billing is on. Tell me what organization or folder flags I might need and what to ask my Google Workspace admin if project creation is blocked. Then walk me through setting a budget alert in the console. Remind me to confirm the project id before each later step.
```

---

## Phase 3. Write your settings file

**Goal:** one small file, `infra/deploy.env`, that tells every script about your school. It is listed in `.gitignore`, so it will not be committed by accident. It is **not** a place for passwords.

```bash
cd ~/goalvera
cp infra/deploy.env.example infra/deploy.env
nano infra/deploy.env
```

The scripts read these settings (`infra/config.sh` has the full list and the defaults):

| Setting | What to put |
|---|---|
| `PROJECT_ID` | Your project id. **Required.** |
| `REGION` | Leave `us-east1` unless you have a reason. |
| `REVIEW_DOMAIN` | **Required.** The hostname you want for the teacher review site, for example `review.myschool.org`. Set `REVIEW_VERIFIED_DOMAIN` only once you have verified your domain (Known gap 2); until then the plain Cloud Run address is used. |
| `SCHOOL_PROFILE` | **Required for a school.** Your own short id, for example `myschool`. Leaving the default (`everyday-heroes`) keeps the fictional demo school's name, the "do not record real students" reminder and the demo's defaults (staff.example mail, global materials region, deploys only from `main`). |
| `MATERIALS_MAIL_DOMAINS` | **Required.** Your staff email domain(s), comma-separated, for example `myschool.org`. The review deploy refuses to run without it (Known gap 5). |
| `MAILER_FROM`, `PARENT_EMAIL_REDIRECT_DOMAIN` | Optional: they default to your sender mailbox and your first mail domain (Known gap 5). Parent emails are never sent automatically; the redirect default sends drafts to the teacher's own inbox. |
| `MAILER_SENDER_MAILBOX` | A mailbox used only if you turn on emailing class materials. You can leave it empty at first. |
| `REVIEW_VERIFIED_DOMAIN` | Optional. The domain you verified with Google that `REVIEW_DOMAIN` sits under, for example `myschool.org`. Leave empty to skip the custom-domain mapping (Known gap 2). |
| `MATERIALS_SVG_LOCATION`, `MATERIALS_IMAGE_LOCATION` | Optional. Default `us-central1` (Known gap 14). |
| `GITHUB_ISSUES_REPO` | Leave empty to turn off teacher bug reports. |

Save in `nano` with **Ctrl+O**, Enter, then **Ctrl+X**.

The Python helpers (`device_token.py` and others) read `PROJECT_ID` from this file too (Known gap 4). It is still handy to export it in your Cloud Shell tab for the `gcloud` commands in this guide:

```bash
export PROJECT_ID=myschool-goalvera
gcloud config get-value project
echo "$PROJECT_ID"
```

The scripts set their own project for each command (`CLOUDSDK_CORE_PROJECT` in `config.sh`) and never change your default, so `gcloud config get-value project` may print something else. That is fine as long as `echo "$PROJECT_ID"` is yours.

**Prompt for Claude:**

```prompt
I am about to create infra/deploy.env from infra/deploy.env.example in the Goalvera repo. Read infra/config.sh and infra/deploy.env.example and tell me, setting by setting, what each one does and what to put for a US school with the project id ______ and email domain ______. Point out every default that still refers to the demo (staff.example, example.org, example-project). Confirm that the Python helpers like infra/device_token.py pick up PROJECT_ID from deploy.env. Do not ask me for any password or key; deploy.env must never contain one.
```

---

## Phase 4. Enable the APIs and build the foundation

**Goal:** turn on the Google services Goalvera uses and build the encrypted bucket and the locked-down service accounts.

Run the foundation script. It is safe to re-run.

```bash
cd ~/goalvera
./infra/setup.sh
```

What it does (from `infra/setup.sh`):

- Enables these APIs: Cloud Storage, Cloud KMS, Speech-to-Text, Vertex AI, Cloud Run, Eventarc, Pub/Sub, IAM Credentials, IAM, Cloud Build, Artifact Registry, Cloud Logging.
- Creates an encryption key (`goalvera/recordings`, us-east1, rotated every 90 days) and a bucket `<project>-recordings` that uses it. The bucket blocks public access, has **soft delete off** (a deleted file is gone), and auto-deletes: audio after 7 days, transcripts and drafts after 30 days, temporary files after 1 day.
- Creates four service accounts (`upload-api`, `pipeline`, `pipeline-trigger`, `builder`), each limited to the folders in the bucket it needs.
- Sets Cloud Logging retention to 7 days and **turns Gemini data caching off** for your project, then checks it.
- It does **not** create any key files. The scripts never download service-account keys.

The first run can take several minutes. API-enable and IAM changes sometimes need a retry; the script waits where it knows to.

**Prompt for Claude:**

```prompt
I am running ./infra/setup.sh from the Goalvera repo in Cloud Shell, for project ______. Read infra/setup.sh and explain in plain English each thing it creates (APIs, KMS key, bucket and its auto-delete rules, service accounts, IAM bindings, log retention, Gemini cache setting). Tell me which of those I cannot easily undo. Before I run it, have me confirm my project id with `echo $PROJECT_ID`. If it fails, I will paste the exact error and you should find the cause.
```

---

## Phase 5. Set up sign-in and staff accounts

**Goal:** teachers and admins sign in to the review site with Google Identity Platform. Self sign-up is **off**: nobody can create an account on their own. An admin lists each person, and only listed, email-verified people get in.

### 5a. Who is allowed in

1. Copy the example list and edit it:

   ```bash
   cp infra/review_allowlist.example.json infra/review_allowlist.json
   nano infra/review_allowlist.json
   ```

   Put **yourself** (or the principal) as an `admin`, delete the `TODO-...` line, and save. Roles: `admin` approves any session; `reviewer`/`teacher` handles their own classrooms; `rbt` is read-only. `infra/review_allowlist.json` is gitignored. It is only the **first** list. You manage everyone after that with `infra/review_allowlist.py`.

### 5b. Turn on sign-in, create the app's account, build the activity log

```bash
./infra/setup_review.sh
./infra/setup_journal.sh
```

- `setup_review.sh` turns on Identity Platform (email and password, sign-ups off, 10-character minimum password), creates a browser API key restricted to sign-in, saves that key's value straight into Secret Manager as `review-web-api-key` (it is never printed), creates the `review-web` service account, and seeds the allowlist.
- `setup_journal.sh` creates a BigQuery dataset `goalvera_journal` (encrypted with your key) for the Activity Log. **The review deploy refuses to run without it.**

### 5c. Let the review site call Gemini

`deploy_review.sh` stops if `review-web` cannot call Vertex AI and `PLANNER_AI=live` (the default). Grant that one role:

```bash
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:review-web@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role=roles/aiplatform.user --condition=None
```

Or skip AI drafts by running the review deploy later as `PLANNER_AI=off ./infra/deploy_review.sh`.

### 5d. Staff accounts (after the review site is deployed, Phase 6)

```bash
export PROJECT_ID=myschool-goalvera
./infra/review_allowlist.py add teacher@myschool.org           # teacher
./infra/review_allowlist.py add principal@myschool.org --admin # admin
./infra/review_allowlist.py add aide@myschool.org --rbt        # read-only
./infra/review_allowlist.py list
```

`add` also creates the person's sign-in account with the email only (no password). They then either use **Sign in with Google** (needs the Google provider switched on: see `./infra/setup_google_signin.sh --check`; the two console clicks it describes are done by a project owner in the Firebase console), or you send them a password-reset link (Firebase console → Authentication → Users → Reset password). Changes apply within about 30 seconds.

**Prompt for Claude:**

```prompt
I am setting up sign-in for Goalvera in project ______. Read infra/setup_review.sh, infra/setup_journal.sh, infra/review_allowlist.py, infra/signin_accounts.py and infra/setup_google_signin.sh. Explain: (1) why self sign-up is off and how staff get access, (2) what the allowlist roles admin, reviewer/teacher and rbt can do, (3) why deploy_review.sh needs the journal table and the aiplatform.user grant for the review-web service account, (4) the difference between "Sign in with Google" and a password reset link for a teacher at my school (domain ______), and which one I should pick. Walk me through adding my first teacher. Do not ask me for anyone's password.
```

---

## Phase 6. Deploy the backend and the review site

**Goal:** put the three Cloud Run services online: `upload-api` (receives recordings from the board), `pipeline` (transcribes and drafts notes, private), and `review` (the teacher website).

### 6a. Upload service + pipeline

```bash
cd ~/goalvera
./infra/deploy.sh
```

It builds from source in Cloud Build (this takes a while), deploys `upload-api` and `pipeline`, links them with an Eventarc trigger so a new file in the bucket starts the pipeline, and prints:

```
Upload service URL: https://upload-api-....run.app
```

**Write that URL down.** The board needs it in Phase 9. If it stops with "this deploy would change live settings", that is a safety check on a second deploy; read the diff it prints, then use `ALLOW_ENV_CHANGE=1` only if the change is what you intend.

### 6b. The review site

First do a read-only rehearsal:

```bash
./infra/deploy_review.sh --dry-run
```

Then deploy:

```bash
./infra/deploy_review.sh
```

It builds the web app, deploys the `review` service, and prints a service URL. If it says "not a clean origin/main or release tag", see Known gap 3 and [Troubleshooting](#troubleshooting). If it says "no custom domain mapping", that is expected until you set `REVIEW_VERIFIED_DOMAIN` (Known gap 2): use the service URL it prints (or the same name with the project number: `https://review-<PROJECT_NUMBER>.us-east1.run.app`, which the setup already authorized for sign-in). To find the project number: `gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)'`.

### 6c. Optional features (run after both deploys)

Each of these is a one-time, repeatable script, and each has `--check` to see what is missing without changing anything. Without them, the matching feature shows but "saving fails":

```bash
./infra/setup_branding.sh        # school name + logo in Settings
./infra/setup_school_setup.sh    # Domains and Classes tabs
./infra/setup_people.sh          # My profile + admin role/email changes
./infra/setup_demo_gaps.sh       # Recordings "processing" rows + parent-email log
./infra/setup_incident_names.sh  # AI-written incident names
```

Not covered here: `setup_materials.sh` (emailing class materials; needs a Gmail OAuth sign-in by a sender mailbox), `setup_bug_reports.sh` (files bug reports to a GitHub repo; needs a GitHub token), `setup_web_recorder.sh` (iPhone Record page, see `docs/iphone-web-recorder.md`), and `setup_media.sh` (Teacher Notes photos; see Known gap 7). Add those later, one at a time.

**Prompt for Claude:**

```prompt
I am deploying Goalvera to project ______ with ./infra/deploy.sh and then ./infra/deploy_review.sh from Cloud Shell. Read both scripts. Explain what each Cloud Run service is for (upload-api, pipeline, review), who can reach each one from the internet, and what the Eventarc trigger does. Tell me what "--dry-run" checks. Walk me through reading the output, finding the "Upload service URL" and the review service URL, and what to do if deploy_review.sh says "refusing to deploy: this checkout is not a clean origin/main" or complains about the journal table or Vertex AI access. Ask me to confirm my project id before each deploy. When I paste an error, find the cause.
```

---

## Phase 7. Secrets and keys

**Goal:** know exactly which secrets exist, where they live, and that **none of them go into git or into your AI chat**.

| Secret | Where it lives | How it is made |
|---|---|---|
| Browser API key for sign-in | Secret Manager `review-web-api-key` | `setup_review.sh` stores it directly; only `review-web` may read it. It is a public-by-design browser key restricted to sign-in APIs and your sites. |
| **Recording key** (decrypts classroom audio) | Cloud KMS **HSM** key `recording-wrap`, never leaves Google | `infra/setup_rec_key.sh` (below). Only the pipeline service account may decrypt. |
| **Device token** (one per recorder) | Printed once; Google only keeps a hash in the bucket. You put the file on that recorder's SD card. | `infra/device_token.py create` |
| Recorder Wi-Fi password | Compiled into the firmware image you build, or typed on the board's screen | Never in git; do not share that firmware file |
| Optional: GitHub token, Gmail OAuth | Secret Manager | Only if you turn those features on |

### Create the recording key

Run the pipeline deploy first (Phase 6a); the script checks that and stops if it is missing. It is a **dry run** until you set `APPLY=1` (Known gap 9):

```bash
./infra/setup_rec_key.sh             # dry run: prints what it would do
APPLY=1 ./infra/setup_rec_key.sh     # really creates the HSM key (about $2.50 a month)
```

It creates the key, lets only the pipeline service account decrypt with it, and points the pipeline at it.

### Create a device token for each recorder

Pick a short device id: lowercase letters, digits and hyphens, up to 32 characters (for example `room-104`).

```bash
export PROJECT_ID=myschool-goalvera
pip install --user google-cloud-storage     # first time only
gcloud auth application-default login       # first time only; follow the prompts
./infra/device_token.py create room-104 --out ~/room-104.token
./infra/device_token.py list
```

`--out` writes the token to a file (mode 600) instead of the screen. **Do not paste it anywhere.** A lost recorder is revoked with `./infra/device_token.py revoke room-104`; its uploads stop within about 30 seconds.

**Prompt for Claude:**

```prompt
I need to understand and create Goalvera's keys and secrets safely. Read infra/setup_rec_key.sh, infra/device_token.py, infra/setup_review.sh and firmware/recorder-idf/docs/sd-encryption.md. Explain in plain English: what the recording key is and why only the pipeline may decrypt, what a device token is and why only its hash is stored, what is in Secret Manager, and what must never be committed to git or pasted into this chat. Then guide me through APPLY=1 ./infra/setup_rec_key.sh (I will confirm the project id first) and creating a token for a recorder named ______ written to a file. Never ask me to show you the token.
```

---

## Phase 8. Verify the cloud side

**Goal:** prove it works before you buy more hardware or involve teachers. Use only synthetic audio. **Do not test with real students.**

1. **Open the review site** at the service URL from Phase 6b. Sign in as the admin you added. You should see the review site, not a "waiting for access" page.
2. **Check what is configured** (all read-only):

   ```bash
   ./infra/deploy_review.sh --dry-run
   ./infra/setup_branding.sh --check
   ./infra/setup_school_setup.sh --check
   ./infra/setup_people.sh --check
   ```
3. **Send a test file through the upload service.** `app/tools/smoke_test_upload.py` makes a throwaway device token, sends tiny fake sidecar files (not audio, so nothing is transcribed), checks that bad requests are refused, and revokes its token:

   ```bash
   export GOALVERA_UPLOAD_URL=https://upload-api-....run.app   # your URL
   python3 app/tools/smoke_test_upload.py
   ```

   Every line should say `PASS`.
4. **Optional full test with synthetic speech:** `app/tools/make_sample_audio.py` makes a fictional classroom clip with Google text-to-speech. `app/tools/upload_recording.py` uploads it the way the board does. After a few minutes a draft should appear on the review site. It costs a few cents. The sample-audio script needs the Text-to-Speech API turned on and your `gcloud auth application-default login` (see the header of the file).
5. **Check the logs hold no names:**

   ```bash
   ./infra/check_logs.py --hours 3
   ```

   Exit code 0 means clean. It looks for the demo roster's names, so on a school roster it is only a partial check.

**Prompt for Claude:**

```prompt
My Goalvera cloud deploy in project ______ is finished. Help me verify it using only fictional test data. Read app/tools/smoke_test_upload.py, app/tools/upload_recording.py, app/tools/make_sample_audio.py, infra/check_logs.py and the --check options of the infra/setup_*.sh scripts. Give me a short checklist in order, tell me what a PASS and a FAIL mean, and what each test costs. Remind me not to test with real student audio. If something fails I will paste the exact output and you should work out which phase to revisit.
```

---

## Phase 9. Build, flash and pair the Hosyond board

**Goal:** a recorder that encrypts audio on its SD card, joins your Wi-Fi, and uploads to **your** Goalvera.

Plan for this phase to be the hardest. The firmware is built from source (Known gap 6), so each school gets its own build with its own recording public key and upload address. Full detail is in `firmware/recorder-idf/README.md`.

### 9a. Get the three inputs

1. **Your recording public key** (public half only, safe to handle; kept out of git). This needs the recording key from Phase 7. Run it in Cloud Shell:

   ```bash
   cd ~/goalvera
   export PROJECT_ID=myschool-goalvera
   firmware/recorder-idf/tools/fetch-rec-pubkey.sh 1 local/recording_pubkey.pem
   ```

   The file lands in `firmware/recorder-idf/local/recording_pubkey.pem`. Download it from Cloud Shell (three-dot menu → **Download**) to the computer that will build the firmware.
2. **Your upload URL** from Phase 6a (`https://upload-api-....run.app`).
3. **Your Wi-Fi name and password** (typed only on the machine that builds the firmware; never into an AI chat).

### 9b. Build the firmware

You need ESP-IDF **5.4.x** (the repository's CI uses the Docker image `espressif/idf:v5.4.2`). Install it on a computer by following Espressif's own instructions, or have your AI assistant guide you through the Docker image. That computer also needs a copy of this repository (`git clone`, as in Phase 1) and the public key file from 9a. Then, in `firmware/recorder-idf`:

```bash
cp sdkconfig.defaults.local.example sdkconfig.defaults.local
```

Edit `sdkconfig.defaults.local` (gitignored) and set your school's values. Besides the Wi-Fi lines it needs the upload address:

```
CONFIG_RECORDER_UPLOAD_URL="https://upload-api-....run.app"
CONFIG_RECORDER_WIFI_SSID="school-ssid"
CONFIG_RECORDER_WIFI_PASSWORD="school-password"
```

(The password is compiled into the image: do not share or commit the resulting `.bin` files. Alternatively leave Wi-Fi out and join from the board's screen.) Then build:

```bash
export RECORDING_PUBKEY_PEM=$PWD/local/recording_pubkey.pem
rm -f sdkconfig sdkconfig.old
tools/build-hosyond35.sh ~/goalvera-flash          # makes a flash bundle and a .zip
```

### 9c. Flash it

1. Rear DIP switch **S1=1, S0=1** ("MIC & TF Card").
2. Plug the board into your computer with a USB cable. Find the port (often `/dev/ttyACM0` on Linux, `/dev/cu.usbmodem*` on a Mac).
3. Install the flasher once with `pip install esptool`. From inside the bundle folder run `./flash.sh <port>`. (It uses `python3 -m esptool`.)
4. If the screen stays black, unplug USB for about 10 seconds and plug it back in. The Hosyond's screen reset is tied to its EN pin.

### 9d. Prepare the SD card and pair it

1. Format a microSD as **FAT32** on your computer. The recorder never formats the card.
2. Make a folder `config` on the card and copy the device token there as **`upload_token.txt`**:

   ```bash
   # on the computer holding the file from Phase 7
   cp ~/room-104.token /path/to/sdcard/config/upload_token.txt
   ```
3. Optional but recommended: add `config/device.json` with your school's name, classroom codes and teacher names (staff names and class codes only, **never student names**):

   ```json
   {
     "schema": 1,
     "school_name": "My School",
     "badge_text": "MS",
     "classrooms": [{"code": "room-104", "label": "Room 104"}],
     "teachers": ["J. Rivera"],
     "classes": ["Reading 3A"]
   }
   ```

   The class code the recorder writes must match a class in the roster on the cloud side (Known gap 1), or the session is flagged `needs_class_assignment` and cannot be approved until someone assigns a class.
4. Put the card in the board and power it on. At first boot the firmware moves the token into its own memory, overwrites and deletes the file, and the screen log shows `Upload token installed from SD card`.
5. Tap the Wi-Fi icon on the screen to pick or add a network if you did not compile one in.

### 9e. Check the first recording

Record 10 seconds of **yourself** reading something fictional, end the session, wait for the upload (the Recent activity list shows progress and `SD copy deleted` only after Google confirms the file arrived), then look for the session on the review site a few minutes later.

**Prompt for Claude:**

```prompt
I need to build, flash and pair a Hosyond ESP32-S3 3.5" board for Goalvera. Read firmware/recorder-idf/README.md, docs/sd-encryption.md, docs/ota.md, tools/build-hosyond35.sh, tools/fetch-rec-pubkey.sh, sdkconfig.defaults.local.example and infra/device_token.py. My upload URL is ______ and my project id is ______. Walk me through, one step at a time: fetching the recording public key, installing ESP-IDF 5.4.x (I have never done this: suggest the easiest supported route and say what I can and cannot do in Cloud Shell), setting CONFIG_RECORDER_UPLOAD_URL in sdkconfig.defaults.local, building, flashing over USB (DIP switches S1=1 S0=1), preparing a FAT32 card with config/upload_token.txt and config/device.json, and checking the first upload. Do not ask me to paste my Wi-Fi password or the token; tell me which file to put them in myself. Explain the OTA update setting and what happens if I leave it at the placeholder.
```

---

## Before you go live

This is for your IT lead and privacy officer, **before any real classroom is recorded**. It is not legal advice. Have district counsel or the privacy officer sign off. Everything below matches what this repository actually does today; where the software cannot do something, it says so.

### Who is responsible

Your school or district runs Goalvera in **your own Google Cloud project** and **owns the data**. Intellisolve has no access to that project, does not operate the system for you, and is not your vendor or data processor for this deployment. Do not grant project access to anyone outside the district. The software is provided as-is under the [Apache License 2.0](../LICENSE), with no warranty. You are also Google's customer for the cloud services (storage, speech-to-text, Vertex AI).

### Student-privacy and recording rules

- **FERPA.** Classroom audio, transcripts, teacher notes, IEPs and the roster are education records. Keep them under district control. Give access only to named school officials who need them for school use (the allowlist in Phase 5).
- **COPPA.** Many students will be under 13. The school authorizes this use for education only. Do not use the data for advertising, selling or any other commercial purpose.
- **Your state's student-data-privacy law.** Check it and follow it; every state is a little different.
- **Recording classrooms.** Before any recorder is turned on, check district policy and your state's recording-consent law. Notify parents and staff, and collect whatever consent the district requires.

### Gemini and Google Cloud settings

The deploy scripts already send speech and note-drafting through **Vertex AI and Speech-to-Text in your project**, under Google Cloud terms — not a consumer Gemini or AI Studio account. Do not add a `GOOGLE_API_KEY` or `GEMINI_API_KEY` to the live services.

What the setup already does:

- Stores data in **us-east1** (bucket, keys, Cloud Run, the activity journal) and runs speech-to-text and Gemini in Google's **us** multi-region. Leave those defaults if you are a US school.
- Turns **Gemini prompt caching off** and checks that it stuck (`infra/setup.sh`).
- Leaves **Gemini request/response logging off**. It stays off unless someone later turns it on. Do not turn it on.
- Replaces the session student's first name with **"the student"** in Gemini prompts (and in the IEP goal text sent with them). Other names spoken in the room can still appear in the transcript that is sent. Recorders separate speakers as "Speaker 1, Speaker 2" and do **not** create voiceprints. Photos, if you later enable Teacher Notes, cannot be name-stripped before they are sent.

What you still need to confirm:

- In your Google Cloud terms, that **Google does not use your prompts or audio to train models**. That is the usual Vertex / Google Cloud position; the repo does not set a separate "no training" switch.
- Leave Speech-to-Text data-logging programs off (the scripts do not opt in).
- If you later turn on Teacher Notes materials (`setup_materials.sh`), the image and SVG models default to a **global** location, not the US. Do not enable that until your privacy officer agrees, or until you can set a US location.

### Security basics

`infra/setup.sh` already uses least-privilege service accounts, encrypts the bucket with your Cloud KMS key (and classroom audio with a separate HSM wrap key), turns on **public access prevention**, and keeps secrets in Secret Manager. Device tokens are one per recorder; the cloud stores only a hash. Keep each recorder physically safe: the board stores the school Wi-Fi password.

You still need to:

- Keep the staff allowlist to **named people only**, and remove accounts when staff leave (Phase 10).
- Turn on **2-step verification (MFA)** for every person who can sign in or administer the project. The setup scripts do not do this.
- Turn on **data-access audit logs** in Google Cloud for Cloud Storage and BigQuery. The app's Activity Log is required and is already on; those Google audit logs are not turned on by the scripts.
- Never make the recordings or firmware bucket public.

### Retention and deletion

Default auto-delete rules (`infra/config.sh`, applied by `setup.sh`):

| What | Default |
|---|---|
| Raw classroom audio (`rec/`) | **7 days** |
| Transcripts, drafts, approvals, session audit files, class materials | **30 days** |
| Temporary pipeline files and phone-recording pieces (`work/`, `web/`) | **1 day** |
| Parent-email send log (`parent_email/`) | **365 days** |
| App logs (Cloud Logging) | **7 days** |

If your district needs different windows, set `AUDIO_RETENTION_DAYS` or `DERIVED_RETENTION_DAYS` in `infra/deploy.env` **before** you run `setup.sh`, or update the bucket's lifecycle later.

The software does **not** auto-delete everything:

- Weekly **planner** records (plans, per-student summaries and notes) stay until you delete them.
- The **roster** (names, IEPs) under `config/` stays until you replace or delete it.
- The **Activity Log** in BigQuery has no expiration (internal IDs only; staff emails are stored when an access change is logged).
- Teacher Notes **photos** get a 7-day rule only if you later run `setup_media.sh` (see Known gap 7).

**A parent's deletion request:** there is no one-click "delete this student." For each of their sessions run `./infra/delete_session.py <recording_id>` (dry run first, then `--yes`). Then `./infra/delete_planner.py --student <student_id> --yes`. Remove them from the roster (see Known gap 1). Ask teachers to delete any downloaded PDFs, and check the recorder's SD card if an upload never finished. Activity Log rows (IDs) remain. See Phase 10 and `docs/deletion-runbook.md`.

**Legal holds:** the repo has no hold button, and **soft delete is off**, so a deletion or the 7/30-day timer is permanent. If records must be kept, copy them out or raise/pause the lifecycle **before** the window runs out.

### If data is exposed

Name a person (and a backup) who is called if recordings, notes or the roster leak. Follow your district's breach procedure and your state's notice rules — this software does not send those notices for you. For a bug in the software itself, use the private reporting path in [`SECURITY.md`](../SECURITY.md). Never put student data in a public GitHub issue.

### Using Claude safely with real data nearby

The rules in [How to use Claude](#how-to-use-claude-or-any-ai-safely-for-this) still apply, plus these:

- **Never paste real student data, rosters, recordings, transcripts, notes, IEPs, or keys and secrets** into Claude or any other chat AI.
- When you need help, use the fictional Everyday Heroes Academy demo roster, or redact names, IDs and emails from any `gcloud` or log output first. `./infra/check_logs.py` can scan logs for first names from the roster.

**Prompt for Claude:**

```prompt
I am the IT manager for a US school that self-hosts open-source Goalvera (https://github.com/Intellisolve-IO/goalvera) in our own Google Cloud project ______. Read docs/DEPLOY-SCHOOLS.md (the "Before you go live" section), infra/setup.sh and infra/config.sh.

I will paste redacted command output only: no student names, rosters, transcripts, recordings, tokens, keys or secrets. Help me check: (1) the recordings bucket is not public and has public-access prevention, (2) IAM members are least-privilege — flag Owner, Editor, allUsers, allAuthenticatedUsers, or project-wide storage roles on people who should not have them, (3) Cloud Logging retention, whether Gemini prompt caching is off, and whether request/response logging was left off, (4) bucket lifecycle rules against the defaults (audio 7 days, transcripts and drafts 30 days) and anything with no auto-delete (planner/, config/, the BigQuery journal).

Ask me to run specific read-only gcloud commands, one at a time, and tell me how to redact the output. Then give me a short findings list I can take to our privacy officer. Do not tell me to loosen security to "fix" a problem.
```

**Prompt for Claude:**

```prompt
Draft a one-page, plain-language notice that our school can send to parents and staff before we turn on classroom recorders for Goalvera, an open-source tool we will run in our own Google Cloud project. We own the data; the software maker does not have access. Recorders capture classroom audio; we transcribe it and draft teacher notes (including IEP-goal progress) with Vertex AI Gemini in our project, in the US. The student's first name is replaced with "the student" in AI prompts; other names spoken in class may still be in the transcript. Defaults: raw audio is deleted after 7 days, transcripts and notes after 30 days, unless we set something else. Staff access is by named allowlist. This is for educational use only.

Do not invent features. Leave blanks for: school name, who to contact, the consent we will ask for, and our retention if it differs. Label the draft "for district review — not legal advice." We will have counsel review it before it goes out. I will not paste any real student data.
```

### Go-live checklist

Have the privacy officer (or counsel) initial each item before the first real recording.

- [ ] We understand that we, not Intellisolve, operate this system and own the data, and that the software is provided as-is under Apache 2.0.
- [ ] Counsel or the privacy officer has signed off under FERPA, COPPA, our state student-data-privacy law, and our recording-consent rules.
- [ ] Parents and staff have been notified, and required consent is on file, before any recorder is turned on.
- [ ] The project uses Vertex AI in our Google Cloud account (no consumer AI key); the region is the US; Gemini caching is off; request/response logging is off; we have confirmed Google will not train on this data under our cloud terms.
- [ ] Only named staff are on the allowlist; MFA is on for those accounts and for project admins; data-access audit logs are on; the bucket is not public; secrets are in Secret Manager.
- [ ] We have set retention for audio and notes (defaults: 7 and 30 days, unless we changed them), we know planner records and the roster are not auto-deleted, and we have a written way to honor a parent's deletion request and to preserve records for a legal hold.
- [ ] We have named who to call if data is exposed, and we know our breach-notice duties.
- [ ] Staff know not to paste student data, recordings, transcripts or secrets into Claude or any chat AI.
- [ ] We are not putting a real student roster into the system until Known gap 1 is resolved (deploys overwrite the roster with the demo file).

---

## Phase 10. Day-2 operations

### Updating Goalvera

```bash
cd ~/goalvera
git pull --ff-only origin main
git log -5 --oneline          # read what changed, with Claude if you like
./infra/deploy.sh             # backend (add "pipeline" or "upload-api" to do only one)
./infra/deploy_review.sh --dry-run
./infra/deploy_review.sh
```

Read the "live settings" diff each script prints before you accept a change. Updating the firmware means rebuilding it (Phase 9) and re-flashing, or publishing a signed update if you set up OTA.

### Backups and what is stored

There is **no backup** of recordings by design: audio is deleted after 7 days, transcripts and drafts after 30, and the bucket has soft delete off. Approved notes and PDFs belong to the teacher. The Activity Log in BigQuery (`goalvera_journal`) has no expiration while you run Goalvera; export it from BigQuery if you need a copy. Ask Claude to read `docs/deletion-runbook.md` with you.

### Logs and spend

- Console → **Logging → Logs Explorer**, filter on Cloud Run service `review`, `upload-api` or `pipeline`. Logs hold ids and error codes only; keep it that way and do not paste log lines containing names into an AI chat.
- Console → **Billing → Reports** for what you are spending. Your budget alert from Phase 2 emails you.

### Removing access

```bash
export PROJECT_ID=myschool-goalvera
./infra/review_allowlist.py remove teacher@myschool.org        # person leaves
./infra/device_token.py revoke room-104                        # recorder lost or retired
```

Then also remove or disable the person in your Workspace and in the Firebase console (Authentication → Users), and take away any IAM roles you gave them on the project.

### Deleting a session's data

```bash
./infra/delete_session.py <recording_id>          # dry run: lists everything it would delete
./infra/delete_session.py <recording_id> --yes    # really deletes
```

Check the project id first. Deletes are final.

### Deleting data: one student, a new year, legal hold

Run these from Cloud Shell in the repository folder. Every command is a **dry run** until you add `--yes`, and every one reads `infra/deploy.env`. Student ids are the internal ones (for example `stu_101`), never names.

**One student (a parent's request, a student leaves):**

```bash
./infra/delete_student.py stu_101            # dry run: lists everything
./infra/delete_student.py stu_101 --yes
```

It removes that student's sessions (audio, transcript, notes, approval, audit records, photos), their planner summaries and notes, and their parent-email draft records, and **blanks their id in the activity journal** (the rows stay, with no student on them). Two things to know:

- A session that several students were linked to is **not** deleted (it holds the other children's record too). The command lists it. Decide: `delete_session.py <id>` for that recording, or run again with `--include-shared`.
- Journal rows written in the last ~90 minutes are still in BigQuery's "streaming buffer" and cannot be changed yet. The command prints how many rows still name the student and exits with code 3. **Run the same command again after about 90 minutes**; it is safe to repeat and does only what is left. The last line says `nothing left` when it is finished.
- It does not remove the student from your roster file. Do that yourself.

**A new school year:** planner data is not deleted on a date. It is deleted when the next year's setup starts:

```bash
./infra/new_school_year.py --school-year 2027-28 --yes
```

Run it first, before you load the new year's roster. It deletes everything under `planner/` (plans, student summaries, teacher notes, lesson-plan materials) and records the year in `config/school_year.json`. There is no roster import in Goalvera yet, so nothing runs this for you.

**The activity journal:** after 3 years (`JOURNAL_RETENTION_DAYS=1095`) the student id is blanked in old rows and the rows stay: who did what, and when, is kept. Run `./infra/journal_expire.py` (dry run, then `--yes`) now and then, or turn on the monthly schedule:

```bash
APPLY=1 ./infra/setup_journal_expiry.sh      # optional; a BigQuery scheduled query
```

**Legal hold:** if a lawyer or the district says records must be kept, pause deletion:

```bash
./infra/legal_hold.py set --student stu_101 --ref CASE-12 --yes   # or --school for everyone
./infra/legal_hold.py status
./infra/legal_hold.py release --student stu_101 --yes
```

While a hold is on, `delete_student.py` and `new_school_year.py` **move** the data to the `trash/` area of the recordings bucket instead of deleting it (kept, and invisible to the app, because no service account can read `trash/` and no automatic rule touches it), and the held student's journal ids are not blanked. The bucket's automatic rules (audio after 7 days, transcripts, drafts, approvals and audit records after 30 days) would still delete held data on their own, so the hold also **copies** it to `trash/`: `legal_hold.py set` does that once, and **`./infra/legal_hold.py sweep --yes` must be run again at least every 3 days (daily is better) for as long as a hold lasts.** A missed run can lose data that expired in between. Releasing a hold does **not** empty or restore `trash/`: a person decides what to do with it (a project owner can list it with `gcloud storage ls -r gs://<bucket>/trash/` and remove it with `gcloud storage rm -r`). Ask your lawyer before you delete anything held.

### Shutting down or cutting cost

- **Pause everything but keep the data:** Cloud Run already scales to zero. To stop uploads, revoke device tokens.
- **Stop all cost and delete all data:** this deletes **everything** in the project, including the KMS keys (they are scheduled for destruction):

  ```bash
  gcloud projects delete "$PROJECT_ID"
  ```

  Run `echo $PROJECT_ID` and check it first. Remember to unplug recorders and wipe their SD cards.

**Prompt for Claude:**

```prompt
Goalvera is running in my project ______ and I need a short maintenance routine. Read infra/README.md, docs/deletion-runbook.md, infra/review_allowlist.py, infra/device_token.py and infra/delete_session.py. Write me a plain-English checklist for: updating to a newer version (git pull then deploy), reading logs without exposing student names, removing a teacher who left, retiring a lost recorder, deleting one session, checking spend, and shutting the whole thing down. For every command that deletes anything, make me confirm the project id first and explain whether it can be undone.
```

---

## Troubleshooting

Paste the **exact** error into your AI chat. These are the ones this repository's scripts are most likely to show.

| What you see | What it usually means | What to try |
|---|---|---|
| `PROJECT_ID: set PROJECT_ID (your Google Cloud project id)...` | `infra/deploy.env` is missing or has no `PROJECT_ID` | Phase 3. Check the file is in `infra/` and spelled `deploy.env`. |
| `REVIEW_DOMAIN: set REVIEW_DOMAIN...` | Same, for the review hostname | Add `REVIEW_DOMAIN=` to `deploy.env`. |
| `PROJECT_ID is not set`, or `403`/`404` on the wrong bucket | `infra/deploy.env` is missing or has another project | Fix `PROJECT_ID` in `infra/deploy.env` (or `export PROJECT_ID=your-id`), then try again (Known gap 4). |
| `Billing must be enabled` / `BILLING_DISABLED` | The project has no billing | Phase 2, step 3. |
| `PERMISSION_DENIED` on `setup.sh` | Your account is not Owner of the project | Check IAM; use the account that created the project. |
| `Constraint constraints/... violated` (an org policy) | Your Workspace organization blocks it (for example, who may be granted access, or public Cloud Run) | Show your Workspace admin the exact message. Do not turn policies off without them. |
| Deploy fails with a permission error from Cloud Build, Artifact Registry or Logging | The project was set up with an older `setup.sh` (Known gap 8) | Run `./infra/setup.sh` again; it grants the builder `logging.logWriter`, `artifactregistry.writer` and `storage.objectAdmin`. |
| `refusing to deploy: this checkout is not a clean origin/main or release tag` | You edited files under `app/` or `infra/`, or are on another branch | Commit or undo your edits (`git status`, `git diff`), or check out `main` or a release tag. Only if you know why, `ALLOW_NON_MAIN=1 ./infra/deploy_review.sh`. A ZIP download is accepted with a warning (Known gap 3). |
| `refusing to deploy: set these in infra/deploy.env` | A required school setting is empty or still a demo value | Set the settings it names in `infra/deploy.env` (Known gap 5). |
| `refusing to deploy: the journal table ... could not be confirmed` | `setup_journal.sh` was not run, or you cannot see the table | Run `./infra/setup_journal.sh`. |
| `refusing to deploy with PLANNER_AI=live: review-web has no Vertex AI access` | The grant from Phase 5c is missing | Run it, or deploy with `PLANNER_AI=off`. |
| `this deploy would change live settings` | A safety check on a re-deploy | Read the diff. If it is what you meant, add `ALLOW_ENV_CHANGE=1` (for `deploy.sh`). |
| `no custom domain mapping` or `<domain> is not verified` | `REVIEW_VERIFIED_DOMAIN` is unset, or Google has not verified it for the account deploying (Known gap 2) | Use the Cloud Run URL it prints, or verify the domain (`gcloud domains verify <domain>`) and deploy again. |
| Sign-in page says you are "waiting for access" | You are not on the allowlist, or your email is not verified | `./infra/review_allowlist.py list`, then `add`. |
| `auth/admin-restricted-operation` when signing in with Google | No sign-in account exists yet (sign-ups are off) | `./infra/review_allowlist.py add <email>` (it creates the account). |
| Review site loads but sign-in fails or the API key is rejected | The page address is not one the key allows | Use `https://review-<PROJECT_NUMBER>.us-east1.run.app` or re-run `./infra/setup_review.sh` after your domain changes. |
| Session shows `needs_class_assignment` and Approve is blocked | The recorder's class code is not in the roster (Known gap 1) | An admin assigns a class in the app. See `infra/README.md`, "Class codes and the roster". |
| Recorder screen: `Upload failed: device not authorized. Check upload token.` | Wrong, revoked or missing token | Create a new token for that device id, copy it to `config/upload_token.txt` on the card, reboot. |
| Recorder uploads never start | Wrong upload URL in the build, or no Wi-Fi | Check `CONFIG_RECORDER_UPLOAD_URL` (default is `https://upload.example.org`), and tap the Wi-Fi icon. |
| Recording public key missing at build time | `RECORDING_PUBKEY_PEM` is not set | Phase 9a and 9b. |
| Recorder screen stays black after flashing | The Hosyond's screen reset is tied to EN | Unplug USB for about 10 seconds and plug it in again. |
| SD card: "missing or not FAT32" | The card is unformatted, exFAT or not seated | Format as FAT32. The recorder never formats a card. |
| `setup_media.sh` says it is for the demo project only | Known gap 7 | Wait for PR #2, or skip Teacher Notes photos. |

If you are stuck, search the repository's [issues](https://github.com/Intellisolve-IO/goalvera/issues) first. When you open one, **never include student names, recordings, tokens or keys.** For a security problem do not open a public issue: use the private vulnerability reporting described in [`SECURITY.md`](../SECURITY.md).

**Prompt for Claude when something breaks:**

```prompt
I am deploying Goalvera (https://github.com/Intellisolve-IO/goalvera) in my school's Google Cloud project ______ and I am on phase ______. The command I ran was:
______
The exact output was (I removed any secrets, tokens and student names):
______
Find the cause using the repo's scripts and docs, give me the smallest safe fix, tell me whether it changes or deletes anything, and tell me what to run to confirm it worked. If the fix needs a permission change, explain the risk first and use the narrowest role.
```

---

## License

Goalvera is released under the **Apache License 2.0**. See [`LICENSE`](../LICENSE) and [`NOTICE`](../NOTICE). The license lets you run, change and share the software, including in a school, with no warranty. Contributions are welcome: [`CONTRIBUTING.md`](../CONTRIBUTING.md). Running Goalvera in your own project makes you the operator of that deployment, as [`SECURITY.md`](../SECURITY.md) says: you own your keys, retention settings, access lists and legal compliance.
