"""Retention controls: one delete command per student, legal hold (move to trash/ instead of delete),
new school year (planner data goes when the year starts), journal expiry (student ids blanked, rows kept),
and every roster name masked before Gemini. Local folders and a fake BigQuery: nothing reaches the cloud."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
INFRA = ROOT / "infra"
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(INFRA))

import retention_lib as R  # noqa: E402
from common.rostermask import build_masks, mask_text  # noqa: E402
from gemini_analyzer import analyzer  # noqa: E402
from gemini_analyzer.prompt import build_user_prompt  # noqa: E402


def load(name):
    spec = importlib.util.spec_from_file_location(name, INFRA / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


delete_student, legal_hold, new_school_year, journal_expire = (load(n) for n in (
    "delete_student", "legal_hold", "new_school_year", "journal_expire"))


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("PROJECT_ID", "school-proj")
    monkeypatch.setenv("GOALVERA_DEPLOY_ENV", str(tmp_path / "none.env"))


def put(root: Path, name: str, data="x"):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data) if not isinstance(data, str) else data)


def bucket(tmp_path) -> Path:
    """stu_1: two own sessions + planner + parent email; stu_2: one session; rec_shared links both."""
    r = tmp_path / "bucket"
    for rid, sid, dev in (("rec_dev1_20260901_101010_RM1", "stu_1", "dev1"), ("rec_dev1_20260902_101010_RM1", "stu_1", "dev1"),
                          ("rec_dev1_20260903_101010_RM2", "stu_2", "dev1")):
        stem = rid.split("_", 2)[2]
        put(r, f"rec/{dev}/{stem}.wav", "audio")
        put(r, f"rec/{dev}/{stem}.json", {"x": 1})
        put(r, f"work/{rid}/manifest.json", {"source_object": f"rec/{dev}/{stem}.wav"})
        put(r, f"work/{rid}/chunk0.json", {})
        put(r, f"transcripts/{rid}.json", {"student_id": sid})
        put(r, f"drafts/{rid}.json", {"session": {"student_id": sid}})
        put(r, f"approvals/{rid}.json", {})
        put(r, f"audit/{rid}/20261001T1_approved_a.json", {})
    shared = "rec_dev1_20260904_101010_RM3"
    put(r, "rec/dev1/20260904_101010_RM3.wav", "audio")
    put(r, f"work/{shared}/manifest.json", {"source_object": "rec/dev1/20260904_101010_RM3.wav"})
    put(r, f"transcripts/{shared}.json", {})
    put(r, f"audit/{shared}/20260904T1_{R.STUDENTS_EVENT}_a.json", {"student_ids": ["stu_1", "stu_2"]})
    put(r, "planner/students/stu_1/2026-09-07/summary/v1.json", {})
    put(r, "planner/students/stu_2/2026-09-07/summary/v1.json", {})
    put(r, "planner/plans/rm1/2026-09-07/v1.json", {})
    put(r, "parent_email/sends/stu_1/2026-09-07/a.json", {})
    put(r, "config/demo_roster.json", {"students": {}})
    return r


def names(root: Path, prefix=""):
    return sorted(str(p.relative_to(root)) for p in (root / prefix).rglob("*") if p.is_file())


class FakeBq:
    def __init__(self, pending=0, buffer=None, fail_streaming=False):
        self.calls, self.pending, self.buffer, self.fail = [], pending, buffer, fail_streaming

    def streaming_cutoff(self, table):
        return self.buffer

    def query(self, sql, params=None):
        self.calls.append((sql, params))
        if sql.startswith("UPDATE"):
            if self.fail:
                raise RuntimeError("UPDATE over table would affect rows in the streaming buffer")
            return [], 7
        return [{"n": self.pending}], 0


# ------------------------------------------------------------------------------ delete_student

def test_dry_run_changes_nothing_and_lists_the_student(tmp_path, capsys):
    r = bucket(tmp_path)
    before = names(r)
    assert delete_student.main(["stu_1", "--local-dir", str(r)]) == 0
    out = capsys.readouterr().out
    assert names(r) == before and "dry run" in out and "2 session(s)" in out
    assert "rec_dev1_20260904_101010_RM3" in out and "KEPT" in out      # the shared session


def test_delete_student_removes_only_that_student(tmp_path):
    r = bucket(tmp_path)
    assert delete_student.main(["stu_1", "--yes", "--local-dir", str(r)]) == 0
    left = names(r)
    assert not [n for n in left if "stu_1" in n]
    assert not [n for n in left if "20260901" in n or "20260902" in n]
    assert "transcripts/rec_dev1_20260903_101010_RM2.json" in left                  # the other student
    assert "planner/students/stu_2/2026-09-07/summary/v1.json" in left
    assert "planner/plans/rm1/2026-09-07/v1.json" in left and "config/demo_roster.json" in left
    assert "transcripts/rec_dev1_20260904_101010_RM3.json" in left                  # shared: kept
    assert not [n for n in left if n.startswith("trash/")]
    assert delete_student.main(["stu_1", "--yes", "--local-dir", str(r)]) == 0      # re-run: nothing more
    assert names(r) == left


def test_include_shared_deletes_the_shared_session(tmp_path):
    r = bucket(tmp_path)
    delete_student.main(["stu_1", "--yes", "--include-shared", "--local-dir", str(r)])
    assert "transcripts/rec_dev1_20260904_101010_RM3.json" not in names(r)


def test_only_internal_ids_are_accepted(tmp_path):
    with pytest.raises(SystemExit):
        delete_student.main(["Marcus Smith", "--local-dir", str(tmp_path)])


def test_legal_hold_moves_to_trash_and_keeps_journal_ids(tmp_path, capsys):
    r = bucket(tmp_path)
    assert legal_hold.main(["set", "--student", "stu_1", "--ref", "CASE-12", "--yes", "--local-dir", str(r)]) == 0
    bq = FakeBq()
    assert delete_student.main(["stu_1", "--yes", "--local-dir", str(r)], bq=bq) == 0
    left = names(r)
    assert not [n for n in left if "stu_1" in n and not n.startswith("trash/")]
    assert "trash/transcripts/rec_dev1_20260901_101010_RM1.json" in left
    assert "trash/rec/dev1/20260901_101010_RM1.wav" in left
    assert "trash/planner/students/stu_1/2026-09-07/summary/v1.json" in left
    assert not bq.calls                                                              # journal ids kept
    assert "legal hold" in capsys.readouterr().out
    assert not [n for n in left if n.startswith("trash/") and "stu_2" in n]


def test_trash_is_never_deleted_by_the_tools(tmp_path):
    r = bucket(tmp_path)
    put(r, "trash/transcripts/x.json")
    with pytest.raises(SystemExit):
        R.discard(R.LocalStore(r), ["trash/transcripts/x.json"], held=False, apply=True)


# ------------------------------------------------------------------------------ journal

def test_journal_is_blanked_and_pending_rows_are_reported_and_rerunnable(tmp_path, capsys):
    r = bucket(tmp_path)
    buf = dt.datetime(2026, 12, 5, 16, 0, tzinfo=dt.timezone.utc)
    bq = FakeBq(pending=3, buffer=buf)
    assert delete_student.main(["stu_1", "--yes", "--local-dir", str(r)], bq=bq) == 3
    out = capsys.readouterr().out
    assert "3 row(s) still name this student" in out and "Re-run" in out
    upd = [c for c in bq.calls if c[0].startswith("UPDATE")][0]
    assert upd[1]["sid"] == "stu_1" and upd[1]["before"] == buf - dt.timedelta(minutes=5)
    assert "occurred_at >= TIMESTAMP('2000-01-01')" in upd[0] and "occurred_at < @before" in upd[0]
    bq2 = FakeBq(pending=0)                                                          # later: buffer flushed
    assert delete_student.main(["stu_1", "--yes", "--local-dir", str(r)], bq=bq2) == 0
    assert "nothing left" in capsys.readouterr().out


def test_streaming_buffer_refusal_is_a_pending_count_not_a_crash(tmp_path):
    r = bucket(tmp_path)
    assert delete_student.main(["stu_1", "--yes", "--local-dir", str(r)], bq=FakeBq(pending=5, fail_streaming=True)) == 3


def test_blank_sql_covers_the_three_places_a_student_id_lives():
    sql = R.blank_student_sql("p.d.activity")
    assert "student_id = @sid" in sql and "record_type = 'student' AND record_id = @sid" in sql
    assert "JSON_REMOVE(details, '$.filter_student_id')" in sql and "DELETE" not in sql.upper().replace("DELETED", "")


def test_expiry_blanks_old_rows_and_skips_held_students(tmp_path, capsys):
    r = bucket(tmp_path)
    legal_hold.main(["set", "--student", "stu_9", "--yes", "--local-dir", str(r)])
    bq = FakeBq()
    assert journal_expire.main(["--yes", "--local-dir", str(r)], bq=bq) == 0
    sql, params = bq.calls[0]
    assert params == {"days": 1095, "held": ["stu_9"]} and "NOT IN UNNEST(@held)" in sql
    assert "SET student_id = NULL" in sql and "INTERVAL @days DAY" in sql and "DELETE FROM" not in sql
    assert "blanked the student id in 7 row(s)" in capsys.readouterr().out


def test_school_hold_stops_expiry_and_a_typo_cannot_blank_recent_history(tmp_path):
    r = bucket(tmp_path)
    legal_hold.main(["set", "--school", "--yes", "--local-dir", str(r)])
    bq = FakeBq()
    assert journal_expire.main(["--yes", "--local-dir", str(r)], bq=bq) == 0 and not bq.calls
    with pytest.raises(SystemExit):
        journal_expire.main(["--days", "30", "--local-dir", str(r)], bq=bq)


def test_scheduled_query_waits_for_a_school_hold_and_reads_the_hold_table():
    sql = R.scheduled_expire_sql("p.d.activity", "p.d.legal_hold", 1095)
    assert sql.startswith("IF NOT EXISTS (SELECT 1 FROM `p.d.legal_hold` WHERE student_id = '*') THEN")
    assert "NOT IN (SELECT student_id FROM `p.d.legal_hold`)" in sql and "INTERVAL 1095 DAY" in sql and sql.rstrip().endswith("END IF;")


def test_expiry_setup_script_is_a_dry_run_by_default(tmp_path):
    env = {**os.environ, "PROJECT_ID": "school-proj", "REVIEW_DOMAIN": "r.example", "GOALVERA_DEPLOY_ENV": str(tmp_path / "n.env")}
    env.pop("APPLY", None)
    p = subprocess.run(["bash", str(INFRA / "setup_journal_expiry.sh")], env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert "Dry run: nothing created" in p.stdout and "UPDATE `school-proj.goalvera_journal.activity`" in p.stdout


# ------------------------------------------------------------------------------ new school year

def test_new_school_year_deletes_planner_data_only(tmp_path, capsys):
    r = bucket(tmp_path)
    before = names(r)
    assert new_school_year.main(["--school-year", "2027-28", "--local-dir", str(r)]) == 0
    assert names(r) == before                                                         # dry run
    assert new_school_year.main(["--school-year", "2027-28", "--yes", "--local-dir", str(r)]) == 0
    left = names(r)
    assert not [n for n in left if n.startswith("planner/")]
    assert [n for n in left if n.startswith(("rec/", "transcripts/", "parent_email/"))]
    assert json.loads((r / "config/school_year.json").read_text())["school_year"] == "2027-28"
    assert new_school_year.main(["--school-year", "2027-28", "--yes", "--local-dir", str(r)]) == 0
    assert "already started" in capsys.readouterr().out


def test_new_school_year_keeps_held_students_in_trash(tmp_path):
    r = bucket(tmp_path)
    legal_hold.main(["set", "--student", "stu_2", "--yes", "--local-dir", str(r)])
    new_school_year.main(["--school-year", "2027-28", "--yes", "--local-dir", str(r)])
    left = names(r)
    assert "trash/planner/students/stu_2/2026-09-07/summary/v1.json" in left
    assert not [n for n in left if n.startswith("planner/")] and not [n for n in left if n.startswith("trash/") and "stu_1" in n]
    r2 = bucket(tmp_path / "b")
    legal_hold.main(["set", "--school", "--yes", "--local-dir", str(r2)])
    new_school_year.main(["--school-year", "2027-28", "--yes", "--local-dir", str(r2)])
    assert len([n for n in names(r2, "trash/planner")]) == 3 and not names(r2, "planner")


# ------------------------------------------------------------------------------ legal hold sweep

def test_sweep_copies_what_lifecycle_would_delete_and_is_repeatable(tmp_path):
    r = bucket(tmp_path)
    legal_hold.main(["set", "--student", "stu_2", "--yes", "--local-dir", str(r)])    # set sweeps right away
    t = names(r, "trash")
    assert "trash/rec/dev1/20260903_101010_RM2.wav" in t and "trash/transcripts/rec_dev1_20260903_101010_RM2.json" in t
    assert "trash/audit/rec_dev1_20260904_101010_RM3/20260904T1_session_students_set_a.json" in t   # linked to stu_2 too
    assert not [n for n in t if "stu_1" in n or "20260901" in n]
    assert "rec/dev1/20260903_101010_RM2.wav" in names(r)                              # originals stay: lifecycle removes them
    assert legal_hold.main(["sweep", "--yes", "--local-dir", str(r)]) == 0 and names(r, "trash") == t
    legal_hold.main(["set", "--school", "--yes", "--local-dir", str(r)])
    t2 = names(r, "trash")
    assert "trash/rec/dev1/20260901_101010_RM1.wav" in t2 and "trash/parent_email/sends/stu_1/2026-09-07/a.json" in t2
    assert not [n for n in t2 if n.startswith("trash/work/") or n.startswith("trash/config/")]


def test_release_lifts_the_pause_but_leaves_trash(tmp_path):
    r = bucket(tmp_path)
    legal_hold.main(["set", "--student", "stu_1", "--yes", "--local-dir", str(r)])
    legal_hold.main(["release", "--student", "stu_1", "--yes", "--local-dir", str(r)])
    assert not R.load_holds(R.LocalStore(r)).any() and names(r, "trash")
    delete_student.main(["stu_1", "--yes", "--local-dir", str(r)])
    assert not [n for n in names(r) if "stu_1" in n and not n.startswith("trash/")]


def test_hold_notes_cannot_carry_a_name(tmp_path):
    with pytest.raises(SystemExit):
        legal_hold.main(["set", "--student", "stu_1", "--ref", "Marcus Smith", "--yes", "--local-dir", str(tmp_path)])
    with pytest.raises(SystemExit):
        legal_hold.main(["set", "--student", "Marcus", "--yes", "--local-dir", str(tmp_path)])


def test_no_lifecycle_rule_can_reach_trash():
    text = (INFRA / "setup.sh").read_text()
    conds = [ln for ln in text.splitlines() if '"condition"' in ln]
    assert conds and all("matchesPrefix" in ln for ln in conds) and "trash" not in "".join(conds)
    assert set(R.LIFECYCLE_PREFIXES) >= {"rec/", "transcripts/", "drafts/", "approvals/", "audit/", "materials/", "parent_email/"}


# ------------------------------------------------------------------------------ masking before Gemini

ROSTER = {
    "teachers": {"stf_1": {"teacher_name": "Alex Jenkins", "device_labels": ["Alex Jenkins", "J. Rivera"]}},
    "staff": {"stf_9": {"name": "Mary Poppins", "role": "bcba"}},
    "class_codes": {"Room 1": {"teacher_id": "stf_1", "teacher_name": "Alex Jenkins"}},
    "students": {
        "stu_1": {"first_name": "Marcus", "last_initial": "T.", "last_name": "Thompson", "iep_goals": [{"description": "x"}]},
        "stu_2": {"first_name": "Lupita", "last_name": "Alvarez-Ruiz"},
        "stu_3": {"first_name": "Li", "last_name": "Wen"},
    },
}
TX = {"student_first_name": "Marcus", "iep_goals": [{"goal_id": "g1", "description": "Marcus reads with Lupita"}],
      "speaker_turns": [
          {"speaker": "Speaker 1", "start_seconds": 0, "text": "Ms. Jenkins asked Marcus and lupita Alvarez to sit. li, Li and Wen, too."},
          {"speaker": "Speaker 2", "start_seconds": 5, "text": "Thompson. Dr Poppins said Ruiz-Alvarez, Alvarez-Ruiz and Mary went home; Jenkins, Rivera."}],
      "incident_flags": []}
ALL_NAMES = ["Marcus", "Lupita", "Alvarez", "Ruiz", "Wen", "Jenkins", "Poppins", "Mary", "Thompson", "Rivera", "Alex"]


def test_every_roster_name_is_masked_before_gemini():
    p = build_user_prompt(TX, None, ROSTER)
    for n in ALL_NAMES:
        assert not re.search(rf"\b{n}\b", p, re.I), n
    assert "Ms. a staff member" not in p and "Dr a staff member" not in p
    assert "a staff member asked the student and another student" in p
    assert " li," in p                       # short names: only capitalized whole words are masked ("li" stays)


def test_without_a_roster_only_the_session_student_is_masked():
    p = build_user_prompt(TX)
    assert "Marcus" not in p and "Jenkins" in p       # what the pipeline must prevent by passing the roster


def test_masks_skip_the_session_student_so_the_name_can_be_put_back():
    labels = {lab for _, lab in build_masks(ROSTER, "Marcus")}
    assert labels == {"another student", "a staff member"}
    assert mask_text("Marcus Thompson", build_masks(ROSTER, "Marcus")).startswith("Marcus ")


class _Models:
    def __init__(self, sent):
        self.sent = sent

    def generate_content(self, **kw):
        self.sent.append(kw)

        class R:
            text = json.dumps({"goal_evaluations": [], "incident_analysis": [], "general_session_summary": "The student read."})
        return R()


class _Client:
    def __init__(self, sent):
        self.models = _Models(sent)


def test_analyzer_passes_the_roster_to_the_prompt(monkeypatch):
    sent = []
    monkeypatch.setattr(analyzer, "_client", lambda: _Client(sent))
    analyzer.analyze_transcript(TX, mode="live", roster=ROSTER)
    blob = json.dumps(sent, default=str).casefold()
    for n in ALL_NAMES:
        assert not re.search(rf"\b{n}\b", blob, re.I), n


def test_the_real_demo_roster_masks_cleanly():
    roster = json.loads((ROOT / "app/samples/demo_roster.json").read_text())
    names = R_names = __import__("common.rostermask", fromlist=["x"]).roster_names(roster)
    assert len(names["students"]) > 50 and len(names["staff"]) > 20
    st = next(iter(roster["students"].values()))
    text = f"{st['first_name']} {st['last_name']} read."
    assert st["last_name"] not in build_user_prompt({"speaker_turns": [{"speaker": "S", "start_seconds": 0, "text": text}],
                                                      "incident_flags": []}, None, roster)
