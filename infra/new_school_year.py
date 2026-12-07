#!/usr/bin/env python3
"""Start a new school year: delete the lesson-planner data of the old one.

Planner data is NOT deleted on a date. It is deleted when the next school year's setup starts, and this
command is that step. Whatever begins the new year (the new roster import, once it exists) must run it
first. It removes everything under planner/ (weekly plans, weekly student summaries and teacher notes,
lesson-plan materials, every version) and writes config/school_year.json (ids and dates only).

  ./infra/new_school_year.py --school-year 2027-28            # dry run
  ./infra/new_school_year.py --school-year 2027-28 --yes
  --local-dir DIR for a local folder (tests); --force to re-run a year that was already started

Legal hold: a student on hold keeps their planner data: it is MOVED to trash/ (kept, hidden from the app),
and with a whole-school hold all of it is. Everything else is deleted.

It does not touch recordings, transcripts or the journal (they have their own rules: 7/30 days, and
journal_expire.py), and it does not delete the roster.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import retention_lib as R  # noqa: E402

MARKER = "config/school_year.json"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--school-year", required=True, help="the year that is starting, like 2027-28")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--force", action="store_true", help="run again for a year that was already started")
    ap.add_argument("--local-dir")
    a = ap.parse_args(argv)
    if not re.fullmatch(r"20\d\d-\d\d", a.school_year):
        ap.error("--school-year looks like 2027-28")
    cfg = R.settings()
    store = R.make_store(a.local_dir, cfg)
    marker = store.read_json(MARKER) or {}
    if marker.get("school_year") == a.school_year and not a.force:
        print(f"{a.school_year} was already started on {marker.get('started_at')}: nothing to do (use --force to run again)")
        return 0
    holds = R.load_holds(store)
    names = [n for n in store.list("planner/")]
    held_names, plain = [], []
    for n in names:
        m = re.match(r"^planner/students/([a-z0-9_]+)/", n)
        (held_names if holds.covers(m.group(1) if m else None) else plain).append(n)
    print(f"New school year {a.school_year}: {len(names)} planner object(s): {len(plain)} to delete, {len(held_names)} to move to trash/ (legal hold)")
    d1 = R.discard(store, plain, held=False, apply=a.yes)
    d2 = R.discard(store, held_names, held=True, apply=a.yes)
    if not a.yes:
        print("dry run - add --yes to do it")
        return 0
    store.write_json(MARKER, {"school_year": a.school_year, "started_at": R.now().isoformat(timespec="seconds")})
    print(f"deleted {d1['deleted']}, moved to trash {d2['trashed']}. School year {a.school_year} recorded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
