#!/usr/bin/env python3
"""Legal hold: pause deletion for one student or the whole school.

While a hold is on:
  * delete_student.py / new_school_year.py MOVE what they would delete to trash/ (kept, hidden from the app)
  * journal_expire.py and delete_student.py do not blank the held students' ids in the activity journal
  * `sweep` COPIES to trash/ what the bucket's lifecycle rules would delete (audio after 7 days, transcripts,
    drafts, approvals after 30 days, ...). Run it when you set the hold (done for you) and then at least
    every 3 days (daily is better) for as long as the hold lasts: it is a copy, so a missed run can lose
    data that aged out in between.

  ./infra/legal_hold.py status
  ./infra/legal_hold.py set --student stu_101 [--ref CASE-12] [--yes]     # dry run without --yes
  ./infra/legal_hold.py set --school --yes
  ./infra/legal_hold.py release --student stu_101 --yes     # lifts the pause; trash/ is NOT emptied
  ./infra/legal_hold.py sweep --yes
  ./infra/legal_hold.py mirror              # re-copy the hold list to the journal's legal_hold table
  add --local-dir DIR to use a local folder instead of the bucket (tests)

--ref is an optional case number (letters, digits, - and _), never a name. The hold list is stored in the
bucket (config/legal_hold.json, ids only) and mirrored to the journal dataset's legal_hold table when that
table exists (infra/setup_journal_expiry.sh creates it), so the monthly scheduled expiry sees it too.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import retention_lib as R  # noqa: E402


def mirror(cfg: dict, holds: R.Holds, apply: bool) -> str:
    if not apply or not cfg["project"]:
        return "journal hold table: not updated (dry run or no project)"
    bq = R.Bigquery(cfg["project"])
    table = R.journal_table(cfg, cfg["hold_table"])
    try:
        bq.bq.get_table(table)
    except Exception:
        return f"journal hold table {table}: does not exist (scheduled expiry not set up: nothing to mirror)"
    ids = ([R.SCHOOL_KEY] if holds.school else []) + sorted(holds.students)
    bq.replace_hold_table(table, ids)
    return f"journal hold table {table}: {len(ids)} row(s)"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["status", "set", "release", "sweep", "mirror"])
    ap.add_argument("--student")
    ap.add_argument("--school", action="store_true")
    ap.add_argument("--ref", help="optional case number")
    ap.add_argument("--local-dir")
    ap.add_argument("--yes", action="store_true", help="really do it (default is a dry run)")
    a = ap.parse_args(argv)
    cfg = R.settings()
    store = R.make_store(a.local_dir, cfg)
    holds = R.load_holds(store)

    if a.cmd == "mirror":      # copy the bucket's hold list to the journal's legal_hold table
        print(mirror(cfg, holds, True))
        return 0

    if a.cmd == "status":
        print(f"school-wide hold: {'ON' if holds.school else 'off'}")
        print(f"students on hold: {len(holds.students)}" + ("  (" + ", ".join(sorted(holds.students)) + ")" if holds.students else ""))
        print(f"objects in trash/: {len(store.list(R.TRASH))}")
        if holds.any():
            print("Remember: `sweep` must run at least every 3 days while a hold is on.")
        return 0

    if a.cmd in ("set", "release"):
        if bool(a.student) == bool(a.school):
            ap.error("give exactly one of --student or --school")
        if a.student:
            R.check_student_id(a.student)
        if a.ref and not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", a.ref):
            ap.error("--ref may only contain letters, digits, - and _ (a case number, never a name)")
        if a.cmd == "set":
            if a.school:
                holds.school = True
            else:
                holds.students[a.student] = {"since": R.now().isoformat(timespec="seconds"), **({"ref": a.ref} if a.ref else {})}
        else:
            if a.school:
                holds.school = False
            else:
                holds.students.pop(a.student, None)
        target = "the whole school" if a.school else a.student
        print(f"{a.cmd} hold on {target}: " + ("applying" if a.yes else "dry run (add --yes)"))
        if a.yes:
            R.save_holds(store, holds)
            print(mirror(cfg, holds, True))
        if a.cmd == "release":
            print("Released. Nothing in trash/ was deleted or restored: a person decides what to do with it "
                  "(docs/DEPLOY-SCHOOLS.md, Deleting data). Normal deletion rules apply again from now on.")
            return 0

    if a.cmd in ("set", "sweep"):
        if not holds.any():
            print("no hold is on: nothing to sweep")
            return 0
        if a.cmd == "set" and not a.yes:
            print("(the sweep below is a dry run too)")
        r = R.sweep(store, holds, apply=a.yes)
        print(f"sweep: {r['copied']} object(s) {'copied' if a.yes else 'to copy'} to trash/, {r['already']} already there")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
