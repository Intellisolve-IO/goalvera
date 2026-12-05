"""School self-hosting (docs/DEPLOY-SCHOOLS.md, "Known gaps"): settings come from infra/deploy.env,
demo-only defaults stay with the demo profiles, deploys from a release tag or a ZIP copy work with a
warning, the custom domain comes from config, and the setup scripts cover build roles, audit logs and
the recording-key order. Stubbed gcloud / bq / curl: nothing reaches the cloud."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
INFRA = ROOT / "infra"

_spec = importlib.util.spec_from_file_location("deploy_env", INFRA / "deploy_env.py")
deploy_env = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(deploy_env)

GCLOUD = r"""#!/usr/bin/env bash
echo "gcloud $*" >> "$CALLS"
case "$*" in
  "projects describe"*) echo 123456789 ;;
  "run services describe"*"--format=json"*) echo '{}' ;;
  "run services describe"*) [[ -n "${NO_PIPELINE:-}" && "$*" == *pipeline* ]] && exit 1; echo https://review-x-ue.a.run.app ;;
  "projects get-iam-policy"*) cat "$IAM_JSON" ;;
  "storage objects describe"*) echo none ;;
  "auth print-access-token"*) echo tok ;;
  "config get-value account"*) echo someone@example.org ;;
  "domains list-user-verified"*) echo "${VERIFIED:-}" ;;
  "kms keys describe"*) [[ -n "${KEY_EXISTS:-}" ]] || exit 1 ;;
esac
exit 0
"""
VERTEX = {"bindings": [{"role": "roles/aiplatform.user",
                        "members": ["serviceAccount:review-web@school-proj.iam.gserviceaccount.com"]}]}
SCHOOL = {"PROJECT_ID": "school-proj", "SCHOOL_PROFILE": "lincoln-elementary",
          "REVIEW_DOMAIN": "review.lincoln-k12.org", "MATERIALS_MAIL_DOMAINS": "lincoln-k12.org"}


def _env(tmp_path, extra):
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    for name, body in {"gcloud": GCLOUD,
                       "bq": '#!/usr/bin/env bash\necho "bq $*" >> "$CALLS"\nexit 0\n',
                       "curl": '#!/usr/bin/env bash\necho "curl $*" >> "$CALLS"\n[[ "$*" == *domainmappings/* ]] && exit 22\necho "{}"\n'}.items():
        (bin_ / name).write_text(body)
        (bin_ / name).chmod(0o755)
    (tmp_path / "iam.json").write_text(json.dumps(VERTEX))
    calls = tmp_path / "calls.log"
    calls.write_text("")
    env = {k: v for k, v in os.environ.items()
           if k not in ("PLANNER_AI", "BUCKET", "ALLOW_NON_MAIN", "DEPLOY_MAIN_REF", "SCHOOL_PROFILE", "PROJECT_ID",
                        "MATERIALS_MAIL_DOMAINS", "REVIEW_DOMAIN", "MAILER_FROM", "MAILER_SENDER_MAILBOX",
                        "PARENT_EMAIL_REDIRECT_DOMAIN", "REVIEW_VERIFIED_DOMAIN", "DEPLOY_REQUIRE_MAIN")}
    env.update({"PATH": f"{bin_}:{os.environ['PATH']}", "CALLS": str(calls), "IAM_JSON": str(tmp_path / "iam.json"),
                "GOALVERA_DEPLOY_ENV": str(tmp_path / "no-deploy.env")})
    env.update(extra)
    return env, calls


def deploy(tmp_path, extra, root=ROOT):
    env, calls = _env(tmp_path, extra)
    p = subprocess.run(["bash", str(root / "infra/deploy_review.sh")], env=env, capture_output=True, text=True, timeout=120)
    return p, calls.read_text()


def _deploy_env(calls):
    line = next(ln for ln in calls.splitlines() if ln.startswith("gcloud run deploy"))
    return line.split("--set-env-vars=", 1)[1].split(" ", 1)[0] + "|"


def config(extra):
    env = {k: v for k, v in os.environ.items() if k not in ("SCHOOL_PROFILE", "MATERIALS_MAIL_DOMAINS", "MAILER_FROM",
           "PARENT_EMAIL_REDIRECT_DOMAIN", "MATERIALS_SVG_LOCATION", "MATERIALS_IMAGE_LOCATION",
           "REVIEW_VERIFIED_DOMAIN", "DEPLOY_REQUIRE_MAIN", "AUDIT_LOGS", "MAILER_SENDER_MAILBOX")}
    env.update({"PROJECT_ID": "p", "REVIEW_DOMAIN": "review.lincoln-k12.org", **extra})
    out = subprocess.run(["bash", "-c", f'source "{INFRA}/config.sh"; for v in MATERIALS_MAIL_DOMAINS MAILER_FROM '
                          'PARENT_EMAIL_REDIRECT_DOMAIN MATERIALS_SVG_LOCATION MATERIALS_IMAGE_LOCATION '
                          'REVIEW_VERIFIED_DOMAIN DEPLOY_REQUIRE_MAIN AUDIT_LOGS; do echo "$v=${!v}"; done'],
                         env=env, capture_output=True, text=True, check=True).stdout
    return dict(line.split("=", 1) for line in out.splitlines())


# ---------------------------------------------------------------- deploy.env for the Python helpers

def test_deploy_env_is_read_and_the_environment_wins(tmp_path, monkeypatch):
    f = tmp_path / "deploy.env"
    f.write_text('# comment\nPROJECT_ID=from-file\nexport REGION="us-east1"  \nBUCKET=${PROJECT_ID}-rec # note\n'
                 "SCHOOL_PROFILE='lincoln'\nnot a setting\n")
    monkeypatch.setattr(os, "environ", {k: v for k, v in os.environ.items() if k not in ("PROJECT_ID", "BUCKET")})
    monkeypatch.setenv("REGION", "us-west1")
    vals = deploy_env.load_into_environ(f)
    assert vals["BUCKET"] == "from-file-rec" and vals["SCHOOL_PROFILE"] == "lincoln"
    assert os.environ["PROJECT_ID"] == "from-file" and os.environ["BUCKET"] == "from-file-rec"
    assert os.environ["REGION"] == "us-west1"                      # already exported: kept


def test_no_helper_defaults_to_someone_elses_project():
    for f in INFRA.glob("*.py"):
        assert 'PROJECT_ID", "example-project"' not in f.read_text(), f.name
    with pytest.raises(SystemExit) as e:
        deploy_env.require_project("")
    assert "infra/deploy.env" in str(e.value)


@pytest.mark.parametrize("script,args", [("device_token.py", ["list"]), ("delete_session.py", ["x"]),
                                         ("check_logs.py", []), ("signin_accounts.py", ["check", "a@b.org"])])
def test_helpers_stop_without_a_project(tmp_path, script, args):
    env = {k: v for k, v in os.environ.items() if k not in ("PROJECT_ID", "BUCKET")}
    env["GOALVERA_DEPLOY_ENV"] = str(tmp_path / "missing.env")
    p = subprocess.run(["python3", str(INFRA / script), *args], env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode != 0 and "PROJECT_ID is not set" in p.stderr


def test_helpers_take_the_project_from_deploy_env(tmp_path):
    (tmp_path / "deploy.env").write_text("PROJECT_ID=lincoln-goalvera\n")
    env = {k: v for k, v in os.environ.items() if k not in ("PROJECT_ID", "BUCKET")}
    env["GOALVERA_DEPLOY_ENV"] = str(tmp_path / "deploy.env")
    out = subprocess.run(["python3", "-c", "import sys; sys.argv=['x']; sys.path.insert(0, sys.argv[0] or '.');"
                          f"import importlib.util as u; s=u.spec_from_file_location('m', r'{INFRA / 'delete_session.py'}');"
                          "m=u.module_from_spec(s); s.loader.exec_module(m); print(m.PROJECT, m.BUCKET)"],
                         env=env, capture_output=True, text=True, timeout=60)
    assert out.stdout.split() == ["lincoln-goalvera", "lincoln-goalvera-recordings"], out.stderr


# ---------------------------------------------------------------- demo defaults vs school defaults

def test_demo_profile_keeps_the_demo_defaults():
    c = config({})                                                       # SCHOOL_PROFILE default: everyday-heroes
    assert c["MATERIALS_MAIL_DOMAINS"] == "staff.example" and c["MAILER_FROM"] == "notifications@staff.example"
    assert c["PARENT_EMAIL_REDIRECT_DOMAIN"] == "staff.example" and c["REVIEW_VERIFIED_DOMAIN"] == "staff.example"
    assert c["MATERIALS_SVG_LOCATION"] == "global" and c["MATERIALS_IMAGE_LOCATION"] == "global"
    assert c["DEPLOY_REQUIRE_MAIN"] == "1" and c["AUDIT_LOGS"] == "0"


def test_school_profile_gets_no_demo_domains_and_us_materials():
    c = config({"SCHOOL_PROFILE": "lincoln", "MATERIALS_MAIL_DOMAINS": "lincoln-k12.org,district.org",
                "MAILER_SENDER_MAILBOX": "notify@lincoln-k12.org"})
    assert c["MAILER_FROM"] == "notify@lincoln-k12.org" and c["PARENT_EMAIL_REDIRECT_DOMAIN"] == "lincoln-k12.org"
    assert c["MATERIALS_SVG_LOCATION"] == "us-central1" and c["MATERIALS_IMAGE_LOCATION"] == "us-central1"
    assert c["REVIEW_VERIFIED_DOMAIN"] == "" and c["DEPLOY_REQUIRE_MAIN"] == "0" and c["AUDIT_LOGS"] == "1"
    assert "staff.example" not in "".join(c.values())
    assert config({"SCHOOL_PROFILE": "lincoln", "MATERIALS_SVG_LOCATION": "global"})["MATERIALS_SVG_LOCATION"] == "global"


def test_school_deploy_stops_on_missing_or_demo_settings(tmp_path):
    p, calls = deploy(tmp_path, {**SCHOOL, "MATERIALS_MAIL_DOMAINS": "", "DEPLOY_MAIN_REF": "HEAD"})
    assert p.returncode == 1 and "MATERIALS_MAIL_DOMAINS" in p.stderr and "Nothing was deployed" in p.stderr
    assert "run deploy" not in calls
    p, calls = deploy(tmp_path, {**SCHOOL, "MAILER_FROM": "notifications@staff.example", "DEPLOY_MAIN_REF": "HEAD"})
    assert p.returncode == 1 and "MAILER_FROM" in p.stderr and "run deploy" not in calls


def test_school_deploy_sends_school_settings(tmp_path):
    p, calls = deploy(tmp_path, {**SCHOOL, "DEPLOY_MAIN_REF": "HEAD"})
    assert p.returncode == 0, p.stderr
    env = _deploy_env(calls)
    for kv in ("MATERIALS_MAIL_DOMAINS=lincoln-k12.org", "PARENT_EMAIL_REDIRECT_DOMAIN=lincoln-k12.org",
               "MATERIALS_SVG_LOCATION=us-central1", "MATERIALS_IMAGE_LOCATION=us-central1",
               "SCHOOL_PROFILE=lincoln-elementary"):
        assert f"|{kv}|" in env, kv
    assert "staff.example" not in env


# ---------------------------------------------------------------- custom domain from config

def test_no_verified_domain_skips_the_mapping(tmp_path):
    p, calls = deploy(tmp_path, {**SCHOOL, "DEPLOY_MAIN_REF": "HEAD"})
    assert p.returncode == 0, p.stderr
    assert "no custom domain mapping" in p.stdout and "domainmappings" not in calls
    assert "staff.example" not in p.stdout


def test_verified_domain_from_config_is_mapped(tmp_path):
    p, calls = deploy(tmp_path, {**SCHOOL, "DEPLOY_MAIN_REF": "HEAD", "REVIEW_VERIFIED_DOMAIN": "lincoln-k12.org",
                                 "VERIFIED": "lincoln-k12.org"})
    assert p.returncode == 0, p.stderr
    assert "mapping created" in p.stdout
    assert any("-X POST" in ln and "domainmappings" in ln for ln in calls.splitlines())


def test_verified_domain_must_cover_the_review_domain(tmp_path):
    p, calls = deploy(tmp_path, {**SCHOOL, "DEPLOY_MAIN_REF": "HEAD", "REVIEW_VERIFIED_DOMAIN": "other.org"})
    assert p.returncode == 1 and "REVIEW_VERIFIED_DOMAIN" in p.stderr and "run deploy" not in calls


# ---------------------------------------------------------------- where a deploy may come from

def _copy_tree(dst: Path) -> Path:
    ign = shutil.ignore_patterns("node_modules", "dist", "__pycache__", ".pytest_cache", ".venv", "*.wav")
    for d in ("infra", "app"):
        shutil.copytree(ROOT / d, dst / d, ignore=ign)
    shutil.copy(ROOT / "product.json", dst / "product.json")
    return dst


def test_zip_copy_deploys_with_a_warning_for_a_school(tmp_path):
    tree = _copy_tree(tmp_path / "zip")
    p, calls = deploy(tmp_path, SCHOOL, root=tree)
    assert p.returncode == 0, p.stderr
    assert "not a git checkout" in p.stderr and "APP_COMMIT=unknown|" in _deploy_env(calls)


def test_zip_copy_is_refused_for_the_demo(tmp_path):
    tree = _copy_tree(tmp_path / "zip")
    p, calls = deploy(tmp_path, {"PROJECT_ID": "example-project", "REVIEW_DOMAIN": "review.example.org"}, root=tree)
    assert p.returncode == 1 and "Deploys only from main" in p.stderr and "run deploy" not in calls


def _git(tree, *args):
    subprocess.run(["git", "-C", str(tree), "-c", "user.email=t@example.org", "-c", "user.name=t", *args],
                   check=True, capture_output=True)


def test_release_tag_deploys_with_a_warning_and_a_branch_does_not(tmp_path):
    tree = _copy_tree(tmp_path / "tag")
    _git(tree, "init", "-q")
    _git(tree, "add", "-A")
    _git(tree, "commit", "-qm", "release")
    _git(tree, "tag", "v1.0.0")
    p, calls = deploy(tmp_path, SCHOOL, root=tree)
    assert p.returncode == 0, p.stderr
    assert "release tag v1.0.0" in p.stderr
    (tree / "infra" / "config.sh").write_text((tree / "infra" / "config.sh").read_text() + "\n# local edit\n")
    p, calls = deploy(tmp_path, SCHOOL, root=tree)
    assert p.returncode == 1 and "not a clean origin/main or release tag" in p.stderr and "run deploy" not in calls


# ---------------------------------------------------------------- setup.sh, audit logs, recording key

def test_setup_grants_the_builder_the_build_roles():
    text = (INFRA / "setup.sh").read_text()
    for role in ("roles/run.builder", "roles/logging.logWriter", "roles/artifactregistry.writer", "roles/storage.objectAdmin"):
        assert f'"serviceAccount:$BUILD_SA"    {role}' in text, role
    assert "setup_audit_logs.sh" in text


def test_audit_logs_merge_without_dropping_anything(tmp_path):
    policy = {"etag": "BwX", "version": 1, "bindings": [{"role": "roles/owner", "members": ["user:a@b.org"]}],
              "auditConfigs": [{"service": "storage.googleapis.com", "auditLogConfigs": [
                  {"logType": "DATA_READ", "exemptedMembers": ["user:x@b.org"]}]}]}
    (tmp_path / "pol.json").write_text(json.dumps(policy))
    env, calls = _env(tmp_path, {**SCHOOL, "IAM_JSON": str(tmp_path / "pol.json")})
    p = subprocess.run(["bash", str(INFRA / "setup_audit_logs.sh"), "--check"], env=env, capture_output=True, text=True)
    assert p.returncode == 1 and "set-iam-policy" not in calls.read_text()
    p = subprocess.run(["bash", str(INFRA / "setup_audit_logs.sh")], env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "gcloud projects set-iam-policy school-proj" in calls.read_text()


def test_audit_logs_already_on_change_nothing(tmp_path):
    svcs = config({"SCHOOL_PROFILE": "x"}) and subprocess.run(
        ["bash", "-c", f'PROJECT_ID=p REVIEW_DOMAIN=r source "{INFRA}/config.sh"; echo $AUDIT_LOG_SERVICES'],
        capture_output=True, text=True, check=True).stdout.split()
    all_on = [{"service": s, "auditLogConfigs": [{"logType": t} for t in ("ADMIN_READ", "DATA_READ", "DATA_WRITE")]}
              for s in svcs]
    (tmp_path / "pol.json").write_text(json.dumps({"etag": "e", "auditConfigs": all_on}))
    env, calls = _env(tmp_path, {**SCHOOL, "IAM_JSON": str(tmp_path / "pol.json")})
    p = subprocess.run(["bash", str(INFRA / "setup_audit_logs.sh")], env=env, capture_output=True, text=True)
    assert p.returncode == 0 and "nothing to change" in p.stdout and "set-iam-policy" not in calls.read_text()


def test_rec_key_dry_run_checks_the_order_first(tmp_path):
    env, calls = _env(tmp_path, {**SCHOOL, "NO_PIPELINE": "1"})
    p = subprocess.run(["bash", str(INFRA / "setup_rec_key.sh")], env=env, capture_output=True, text=True)
    assert p.returncode == 1 and "NOT DEPLOYED - run ./infra/deploy.sh first" in p.stdout
    assert "kms keys create" not in calls.read_text()
    env, calls = _env(tmp_path, SCHOOL)
    p = subprocess.run(["bash", str(INFRA / "setup_rec_key.sh")], env=env, capture_output=True, text=True)
    assert p.returncode == 0 and "would run: gcloud kms keys create" in p.stdout and "APPLY=1" in p.stdout
    assert "kms keys create" not in calls.read_text()
    env, calls = _env(tmp_path, {**SCHOOL, "APPLY": "1", "KEY_EXISTS": "1"})
    p = subprocess.run(["bash", str(INFRA / "setup_rec_key.sh")], env=env, capture_output=True, text=True)
    assert p.returncode == 0 and "kms keys create" not in calls.read_text()
    assert "run services update pipeline" in calls.read_text()
