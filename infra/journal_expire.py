#!/usr/bin/env python3
"""Activity-journal expiry: after 3 years the student id is blanked; the rows stay.

Rows older than JOURNAL_RETENTION_DAYS (default 1095, three years) lose the student id (the student_id
column, a student-type record id, and a report's student filter). Who did what and when is kept. Held
students are skipped, and a whole-school hold skips everything.

  ./infra/journal_expire.py              # dry run: counts rows that would change, runs nothing
  ./infra/journal_expire.py --yes        # blank them now (as you, via gcloud ADC)
  ./infra/journal_expire.py --print-sql  # the statement, for a look or the monthly scheduled query
  ./infra/setup_journal_expiry.sh        # optional: run it every month as a BigQuery scheduled query

BigQuery will not update rows still in its streaming buffer (the last ~90 minutes). Those rows are by definition
far younger than three years, so expiry never meets them.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import retention_lib as R  # noqa: E402


def main(argv=None, *, bq=None, store=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--days", type=int)
    ap.add_argument("--print-sql", action="store_true")
    ap.add_argument("--local-dir", help="where the hold list lives (tests); default is the bucket")
    a = ap.parse_args(argv)
    cfg = R.settings()
    days = a.days if a.days is not None else cfg["journal_days"]
    if days < 365:
        ap.error("--days below 365 is refused (a typo would blank recent history)")
    table = R.journal_table(cfg)
    if a.print_sql:
        print(R.scheduled_expire_sql(table, R.journal_table(cfg, cfg["hold_table"]), days))
        return 0
    store = store or R.make_store(a.local_dir, cfg)
    holds = R.load_holds(store)
    if holds.school:
        print("A school-wide legal hold is on: nothing is blanked.")
        return 0
    held = sorted(holds.students)
    sql = R.expire_sql(table, held_clause="NOT IN UNNEST(@held)")
    params = {"days": days, "held": held}
    bq = bq or R.Bigquery(cfg["project"])
    if not a.yes:
        count_sql = ("SELECT COUNT(*) AS n FROM `%s` WHERE occurred_at >= %s AND occurred_at < TIMESTAMP_SUB(CURRENT_TIMESTAMP(), "
                     "INTERVAL @days DAY) AND %s AND %s NOT IN UNNEST(@held)" % (table, R.FAR_PAST, R._pred(None), R.SID_EXPR))
        rows, _ = bq.query(count_sql, params)
        print(f"dry run: {rows[0]['n'] if rows else 0} row(s) older than {days} days name a student ({len(held)} held student(s) skipped). Add --yes.")
        return 0
    _, n = bq.query(sql, params)
    print(f"blanked the student id in {n} row(s) older than {days} days ({len(held)} held student(s) skipped); rows kept")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
