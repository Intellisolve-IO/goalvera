#!/usr/bin/env python3
"""Delete everything about ONE student, with one command.

  ./infra/delete_student.py stu_101            # dry run: lists everything, changes nothing
  ./infra/delete_student.py stu_101 --yes      # do it
  ./infra/delete_student.py stu_101 --yes --include-shared    # also sessions shared with other students

What it removes:
  * every session of that student: audio, transcript, draft notes, approval, audit records, Teacher Notes
    photos (the same set as delete_session.py), found from the session's own student and from the teacher's
    student links
  * planner/students/<id>/  weekly summaries and teacher notes (every version)
  * parent_email/sends/<id>/  records of parent-email drafts for that student
  * the student's id in the activity journal: BLANKED in every row (the rows stay, with no student on them)

What it does not do:
  * A session shared by several linked students is NOT deleted (it also holds the other children's record);
    it is listed. Use --include-shared once you have decided, or delete_session.py for one recording.
  * The roster / IEP entry is school data you manage: remove the student from your roster file yourself.
  * Downloaded PDFs, the recorder's SD card, other people's copies: see docs/deletion-runbook.md.

Legal hold: if the student (or the whole school) is on hold (legal_hold.py), nothing is deleted. The objects are
MOVED to trash/ (kept, hidden from the app) and the journal ids are left alone.

Journal rows written in about the last 90 minutes are still in BigQuery's streaming buffer and cannot be
changed yet. The command says how many rows still name the student and exits with code 3. It is safe to
re-run: it finds the rest of the work and does only that. Re-run it after about 90 minutes (and check that the
last line says "nothing left").
  add --local-dir DIR to use a local folder instead of the bucket (tests); the journal is skipped there.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import retention_lib as R  # noqa: E402


def main(argv=None, *, bq=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("student", help="internal student id like stu_101")
    ap.add_argument("--yes", action="store_true", help="really delete (default is a dry run)")
    ap.add_argument("--include-shared", action="store_true", help="also delete sessions that other students are linked to")
    ap.add_argument("--skip-journal", action="store_true", help="do not touch the activity journal")
    ap.add_argument("--local-dir", help="a local folder with the bucket layout instead of the bucket")
    a = ap.parse_args(argv)
    sid = R.check_student_id(a.student)
    cfg = R.settings()
    store = R.make_store(a.local_dir, cfg)
    holds = R.load_holds(store)
    held = holds.covers(sid)
    plan = R.student_plan(store, sid, include_shared=a.include_shared)

    print(f"Student {sid}: {len(plan['sessions'])} session(s), {len(plan['objects'])} object(s)"
          + ("   ** ON LEGAL HOLD: objects are moved to trash/, journal ids are kept **" if held else ""))
    if plan["shared_sessions"] and not plan["shared_deleted"]:
        print(f"Shared with other students, KEPT ({len(plan['shared_sessions'])}): " + ", ".join(plan["shared_sessions"]))
        print("  Decide per session: delete_session.py <id>, or re-run with --include-shared.")
    done = R.discard(store, plan["objects"], held=held, apply=a.yes)

    pending = 0
    if a.skip_journal or a.local_dir and bq is None:
        print("Journal: skipped" + (" (local folder)" if a.local_dir else ""))
    elif held:
        print("Journal: ids kept (legal hold)")
    elif not a.yes:
        print("Journal: dry run (would blank this student's id in every row; rows stay)")
    else:
        bq = bq or R.Bigquery(cfg["project"])
        res = R.blank_journal_student(bq, R.journal_table(cfg), sid)
        pending = res["pending"]
        if pending:
            print(f"Journal: {pending} row(s) still name this student: they are in BigQuery's streaming buffer "
                  f"(oldest buffered entry: {res['buffer_oldest'] or 'unknown'}). Re-run this same command in about 90 minutes.")
        else:
            print("Journal: student id blanked in every row (rows kept)")

    if not a.yes:
        print("dry run - add --yes to do it")
        return 0
    print(f"{'moved to trash' if held else 'deleted'}: {done['trashed'] + done['deleted']} object(s); already gone: {done['missing']}")
    print("roster/IEP entry: not touched (remove the student from your roster file yourself)")
    if pending:
        return 3
    print("nothing left (re-running does nothing more)" if not held else "held: nothing deleted; trash/ keeps the data")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
