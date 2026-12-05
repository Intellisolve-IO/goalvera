"""Shared code for the retention commands (docs/DEPLOY-SCHOOLS.md, "Deleting data").

  infra/legal_hold.py       pause deletion for one student or the whole school
  infra/delete_student.py   one command per student
  infra/new_school_year.py  deletes the planner data when the next school year's setup starts
  infra/journal_expire.py   blanks student ids in activity-journal rows older than 3 years

Rules (decided by the school's owner):
  * Deleting a student's data means: objects removed, and the student id blanked in the activity
    journal (the rows stay).  Nothing is "reset by date": planner data goes when the next year starts.
  * A LEGAL HOLD pauses deletion.  Data that would have been deleted is instead MOVED to trash/ in the
    same bucket: kept, not deleted, and invisible to the app (no service account can read trash/, and no
    lifecycle rule touches it).  Journal ids of held students are not blanked.
  * Data the bucket's own lifecycle rules would delete (audio 7 days, transcripts 30 days, ...) is COPIED
    to trash/ by `legal_hold.py sweep` while a hold is on.  Copy, not object holds: one mechanism
    for every case, and the held copy sits under a prefix nothing can read or auto-delete.

A "store" is the bucket (GcsStore) or a local folder with the same layout (LocalStore, tests).
Nothing here reads or prints recording text or names.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

HOLD_OBJECT = "config/legal_hold.json"
TRASH = "trash/"
SCHOOL_KEY = "*"                      # the whole-school row in the BigQuery hold table
# prefixes the bucket's lifecycle rules delete from (infra/setup.sh; media/ with setup_media.sh)
LIFECYCLE_PREFIXES = ("rec/", "transcripts/", "drafts/", "approvals/", "audit/", "materials/", "parent_email/", "media/")
TRANSIENT = ("work/", "web/")        # one-day working files (chunks, raw speech output): not copied by a sweep
STUDENT_ID_RE = re.compile(r"^[a-z0-9_]{1,64}$")
REC_RE = re.compile(r"^rec/(?P<device>[a-z0-9-]+)/(?P<stem>\d{8}_\d{6}_[A-Za-z0-9-]+)\.(wav|json)$")
STUDENTS_EVENT = "session_students_set"
FAR_PAST = "TIMESTAMP('2000-01-01')"   # the journal table requires a filter on its partition column


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


# ------------------------------------------------------------------------------------------ stores

class LocalStore:
    def __init__(self, root):
        self.root = Path(root)

    def list(self, prefix: str) -> list[str]:
        base = self.root / prefix
        if base.is_file():
            return [prefix]
        return sorted(str(p.relative_to(self.root)) for p in base.rglob("*") if p.is_file()) if base.exists() else []

    def exists(self, name: str) -> bool:
        return (self.root / name).is_file()

    def read_json(self, name: str):
        p = self.root / name
        return json.loads(p.read_text()) if p.is_file() else None

    def write_json(self, name: str, data) -> None:
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2, sort_keys=True))

    def copy(self, src: str, dst: str) -> None:
        d = self.root / dst
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.root / src, d)

    def delete(self, name: str) -> None:
        (self.root / name).unlink()


class GcsStore:
    def __init__(self, project: str, bucket: str):
        from google.cloud import storage
        self.b = storage.Client(project=project).bucket(bucket)

    def list(self, prefix: str) -> list[str]:
        return sorted(bl.name for bl in self.b.list_blobs(prefix=prefix))

    def exists(self, name: str) -> bool:
        return self.b.blob(name).exists()

    def read_json(self, name: str):
        bl = self.b.blob(name)
        return json.loads(bl.download_as_bytes()) if bl.exists() else None

    def write_json(self, name: str, data) -> None:
        self.b.blob(name).upload_from_string(json.dumps(data, indent=2, sort_keys=True), content_type="application/json")

    def copy(self, src: str, dst: str) -> None:
        self.b.copy_blob(self.b.blob(src), self.b, dst)

    def delete(self, name: str) -> None:
        self.b.blob(name).delete()


# ------------------------------------------------------------------------------------------ holds

@dataclass
class Holds:
    school: bool = False
    students: dict = field(default_factory=dict)      # student id -> {"since": iso, "ref": optional case id}

    def covers(self, student_id: str | None) -> bool:
        return bool(self.school or (student_id and student_id in self.students))

    def any(self) -> bool:
        return bool(self.school or self.students)

    def to_json(self) -> dict:
        return {"school": self.school, "students": self.students, "updated_at": now().isoformat(timespec="seconds")}


def load_holds(store) -> Holds:
    d = store.read_json(HOLD_OBJECT) or {}
    studs = d.get("students") if isinstance(d.get("students"), dict) else {}
    return Holds(school=bool(d.get("school")), students={k: v for k, v in studs.items() if STUDENT_ID_RE.match(str(k))})


def save_holds(store, holds: Holds) -> None:
    store.write_json(HOLD_OBJECT, holds.to_json())


def check_student_id(sid: str) -> str:
    if not STUDENT_ID_RE.match(sid or ""):
        raise SystemExit("student must be an internal id like stu_101 (not a name)")
    return sid


# ------------------------------------------------------------------------------------------ what belongs to whom

def session_links(store, rid: str | None = None) -> dict[str, list[str]]:
    """recording id -> student ids a teacher linked (latest record wins), like review_api/notes.py."""
    latest = {}
    for n in sorted(store.list(f"audit/{rid}/" if rid else "audit/")):
        parts = n.split("/")
        if len(parts) == 3 and f"_{STUDENTS_EVENT}_" in parts[2]:
            latest[parts[1]] = n
    out = {}
    for r, n in latest.items():
        ids = (store.read_json(n) or {}).get("student_ids")
        out[r] = [x for x in ids if isinstance(x, str)] if isinstance(ids, list) else []
    return out


def sessions_by_student(store) -> dict[str, set[str]]:
    """student id -> recording ids, from the session's own student (transcript, draft) and teacher links."""
    out: dict[str, set[str]] = {}
    for n in store.list("transcripts/"):
        m = re.match(r"^transcripts/(rec_[A-Za-z0-9_]+)\.json$", n)
        if m:
            sid = (store.read_json(n) or {}).get("student_id")
            if isinstance(sid, str) and sid:
                out.setdefault(sid, set()).add(m.group(1))
    for n in store.list("drafts/"):
        m = re.match(r"^drafts/(rec_[A-Za-z0-9_]+)\.json$", n)
        if m:
            sid = ((store.read_json(n) or {}).get("session") or {}).get("student_id")
            if isinstance(sid, str) and sid:
                out.setdefault(sid, set()).add(m.group(1))
    for rid, ids in session_links(store).items():
        for sid in ids:
            out.setdefault(sid, set()).add(rid)
    return out


def students_of_session(store, rid: str) -> set[str]:
    return {sid for sid, rids in sessions_by_student(store).items() if rid in rids}


def session_objects(store, rid: str) -> list[str]:
    """Every object of one recording (the same set infra/delete_session.py removes)."""
    names: list[str] = []
    source = None
    manifest = store.read_json(f"work/{rid}/manifest.json") or {}
    source = manifest.get("source_object")
    if not source:
        for n in store.list("rec/"):
            m = REC_RE.match(n)
            if m and n.endswith(".wav") and f"rec_{m['device']}_{m['stem']}".replace("-", "_") == rid:
                source = n
                break
    if source:
        names += [source, source[:-4] + ".json"]
    names += [f"transcripts/{rid}.json", f"drafts/{rid}.json", f"approvals/{rid}.json"]
    for pre in (f"work/{rid}/", f"audit/{rid}/", f"media/{rid}/"):
        names += store.list(pre)
    return [n for n in dict.fromkeys(names) if store.exists(n)]


def student_plan(store, sid: str, *, include_shared: bool = False) -> dict:
    """What deleting one student removes. Sessions with more than one linked student are 'shared':
    kept unless include_shared (deleting one child's data must not erase another child's record)."""
    sid = check_student_id(sid)
    by = sessions_by_student(store)
    mine = sorted(by.get(sid, set()))
    own, shared = [], []
    for rid in mine:
        others = {s for s, rids in by.items() if rid in rids and s != sid}
        (shared if others else own).append(rid)
    objs: list[str] = []
    for rid in own + (shared if include_shared else []):
        objs += session_objects(store, rid)
    objs += store.list(f"planner/students/{sid}/")
    objs += store.list(f"parent_email/sends/{sid}/")
    return {"sessions": own, "shared_sessions": shared, "shared_deleted": include_shared,
            "objects": [n for n in dict.fromkeys(objs) if n.startswith(("rec/", "work/", "transcripts/", "drafts/", "approvals/",
                                                                        "audit/", "media/", "planner/", "parent_email/"))]}


# ------------------------------------------------------------------------------------------ delete or trash

def trash_name(name: str) -> str:
    return TRASH + name


def discard(store, names: list[str], *, held: bool, apply: bool, say=print) -> dict:
    """Delete the objects, or, when held, move them to trash/ (copy, check, then remove the original).
    Safe to re-run: an object already gone is skipped; an existing trash copy is not copied again."""
    done = {"deleted": 0, "trashed": 0, "missing": 0}
    for n in names:
        if n.startswith(TRASH):
            raise SystemExit(f"refusing to touch {n}: trash/ is only released by a person (see the guide)")
        if not store.exists(n):
            done["missing"] += 1
            continue
        verb = ("moving to trash/" if held else "deleting") if apply else ("would move to trash/" if held else "would delete")
        say(f"  {verb}: {n}")
        if not apply:
            continue
        if held:
            if not store.exists(trash_name(n)):
                store.copy(n, trash_name(n))
            if not store.exists(trash_name(n)):
                raise SystemExit(f"could not copy {n} to trash/: nothing was deleted for it")
            store.delete(n)
            done["trashed"] += 1
        else:
            store.delete(n)
            done["deleted"] += 1
    return done


def sweep(store, holds: Holds, *, apply: bool, say=print) -> dict:
    """Copy to trash/ what the lifecycle rules would delete, for held data. Originals stay (the lifecycle
    rules remove them on their own schedule). Idempotent."""
    names: list[str] = []
    if holds.school:
        for pre in LIFECYCLE_PREFIXES:
            names += store.list(pre)
    else:
        by = sessions_by_student(store)
        for sid in holds.students:
            for rid in by.get(sid, ()):
                names += session_objects(store, rid)
            names += store.list(f"parent_email/sends/{sid}/")
    out = {"copied": 0, "already": 0}
    for n in dict.fromkeys(x for x in names if not x.startswith(TRANSIENT)):
        if store.exists(trash_name(n)):
            out["already"] += 1
            continue
        say(f"  {'copying' if apply else 'would copy'} to trash/: {n}")
        if apply:
            store.copy(n, trash_name(n))
        out["copied"] += 1
    return out


# ------------------------------------------------------------------------------------------ activity journal (BigQuery)

def _pred(sid_param: str | None) -> str:
    """Rows that name a student: the student_id column, a student-type record id, a report's student filter."""
    if sid_param:
        return (f"(student_id = {sid_param} OR (record_type = 'student' AND record_id = {sid_param}) "
                f"OR JSON_VALUE(details, '$.filter_student_id') = {sid_param})")
    return ("(student_id IS NOT NULL OR (record_type = 'student' AND record_id IS NOT NULL) "
            "OR JSON_VALUE(details, '$.filter_student_id') IS NOT NULL)")


_SET = ("SET student_id = {sid_col}, "
        "record_id = IF(record_type = 'student' AND ({rid_cond}), NULL, record_id), "
        "details = IF({det_cond}, JSON_REMOVE(details, '$.filter_student_id'), details)")


def blank_student_sql(table: str, *, before_param: bool = False) -> str:
    """Blank ONE student's id (@sid) everywhere it appears in the journal. Rows stay."""
    set_ = _SET.format(sid_col="IF(student_id = @sid, NULL, student_id)", rid_cond="record_id = @sid",
                       det_cond="JSON_VALUE(details, '$.filter_student_id') = @sid")
    cut = " AND occurred_at < @before" if before_param else ""
    return f"UPDATE `{table}` {set_} WHERE occurred_at >= {FAR_PAST}{cut} AND {_pred('@sid')}"


def count_student_sql(table: str) -> str:
    return f"SELECT COUNT(*) AS n FROM `{table}` WHERE occurred_at >= {FAR_PAST} AND {_pred('@sid')}"


SID_EXPR = ("COALESCE(student_id, IF(record_type = 'student', record_id, NULL), "
            "JSON_VALUE(details, '$.filter_student_id'))")


def expire_sql(table: str, *, held_clause: str, days_expr: str = "@days") -> str:
    """Blank every student id in rows older than the retention period, except held students.
    held_clause: 'NOT IN UNNEST(@held)' (command line) or 'NOT IN (SELECT student_id FROM `...legal_hold`)'."""
    set_ = _SET.format(sid_col="NULL", rid_cond="TRUE", det_cond="JSON_VALUE(details, '$.filter_student_id') IS NOT NULL")
    return (f"UPDATE `{table}` {set_} WHERE occurred_at >= {FAR_PAST} "
            f"AND occurred_at < TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {days_expr} DAY) "
            f"AND {_pred(None)} AND {SID_EXPR} {held_clause}")


def scheduled_expire_sql(table: str, hold_table: str, days: int) -> str:
    """The monthly scheduled query: does nothing while a whole-school hold is on."""
    inner = expire_sql(table, held_clause=f"NOT IN (SELECT student_id FROM `{hold_table}`)", days_expr=str(int(days)))
    return (f"IF NOT EXISTS (SELECT 1 FROM `{hold_table}` WHERE student_id = '{SCHOOL_KEY}') THEN\n  {inner};\nEND IF;")


class Bigquery:
    """The few BigQuery calls the retention commands need (google-cloud-bigquery, as you via gcloud ADC)."""

    def __init__(self, project: str):
        from google.cloud import bigquery
        self.bq, self.mod, self.project = bigquery.Client(project=project), bigquery, project

    def query(self, sql: str, params: dict | None = None) -> tuple[list[dict], int]:
        cfg = self.mod.QueryJobConfig(query_parameters=[
            self.mod.ArrayQueryParameter(k, "STRING", v) if isinstance(v, list) else
            self.mod.ScalarQueryParameter(k, "TIMESTAMP" if isinstance(v, dt.datetime) else ("INT64" if isinstance(v, int) else "STRING"), v)
            for k, v in (params or {}).items()])
        job = self.bq.query(sql, job_config=cfg)
        rows = [dict(r) for r in job.result()]
        return rows, int(job.num_dml_affected_rows or 0)

    def streaming_cutoff(self, table: str):
        t = self.bq.get_table(table)
        sb = getattr(t, "streaming_buffer", None)
        return sb.oldest_entry_time if sb and sb.oldest_entry_time else None

    def replace_hold_table(self, table: str, ids: list[str]) -> None:
        schema = [self.mod.SchemaField("student_id", "STRING", mode="REQUIRED"),
                  self.mod.SchemaField("held_at", "TIMESTAMP")]
        rows = [{"student_id": i, "held_at": now().isoformat()} for i in ids]
        job = self.bq.load_table_from_json(rows, table, job_config=self.mod.LoadJobConfig(
            schema=schema, write_disposition="WRITE_TRUNCATE"))
        job.result()


def blank_journal_student(bq, table: str, sid: str) -> dict:
    """Blank one student's id in the journal. Rows still in BigQuery's streaming buffer (written in the last
    ~90 minutes) cannot be updated yet: they are counted, not failed. Re-run later to finish."""
    cutoff = bq.streaming_cutoff(table)
    before = (cutoff - dt.timedelta(minutes=5)) if cutoff else None
    try:
        bq.query(blank_student_sql(table, before_param=before is not None),
                 {"sid": sid, **({"before": before} if before is not None else {})})
        error = None
    except Exception as e:  # DML over a streaming buffer is refused; anything else is real
        error = str(e)
        if "streaming buffer" not in error.lower():
            raise
    rows, _ = bq.query(count_student_sql(table), {"sid": sid})
    return {"pending": int(rows[0]["n"]) if rows else 0, "buffer_oldest": cutoff.isoformat() if cutoff else None,
            "retry_error": error}


# ------------------------------------------------------------------------------------------ command-line plumbing

def settings() -> dict:
    """PROJECT_ID, BUCKET and the journal names, from infra/deploy.env (or the environment)."""
    import os
    from deploy_env import load_into_environ
    load_into_environ()
    project = os.environ.get("PROJECT_ID", "")
    return {"project": project, "bucket": os.environ.get("BUCKET") or f"{project}-recordings",
            "dataset": os.environ.get("JOURNAL_DATASET", "goalvera_journal"),
            "table": os.environ.get("JOURNAL_TABLE", "activity"),
            "hold_table": os.environ.get("JOURNAL_HOLD_TABLE", "legal_hold"),
            "journal_days": int(os.environ.get("JOURNAL_RETENTION_DAYS", "1095"))}


def make_store(local_dir: str | None, cfg: dict):
    import os
    from deploy_env import require_project
    if local_dir:
        return LocalStore(local_dir)
    require_project(cfg["project"])
    os.environ.setdefault("GOOGLE_CLOUD_QUOTA_PROJECT", cfg["project"])
    return GcsStore(cfg["project"], cfg["bucket"])


def journal_table(cfg: dict, name: str | None = None) -> str:
    return f"{cfg['project']}.{cfg['dataset']}.{name or cfg['table']}"
