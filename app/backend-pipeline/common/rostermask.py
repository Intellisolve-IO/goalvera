"""Mask every roster name before text goes to the AI (session analyzer).

The session student's own first name becomes "the student" (gemini_analyzer/prompt.py puts it
back afterwards). EVERY other name in the school roster, whoever it belongs to, is replaced here:

  * other students (first name, last name, every name token)   -> "another student"
  * teachers and other staff (name tokens, with "Ms./Mr./Dr." in front) -> "a staff member"

These replacements are one-way: they are never put back. Matching rules are common/namematch.py
(3+ letters in any case; 1-2 letters only as capitalized whole words), so a name that is also an
ordinary word ("Will", "Hope") is masked too: privacy over a perfect transcript.
Roster initials alone ("D.") are not names and are left.

Limits: a name the speech recognizer spells differently from the roster, a nickname that is not in
the roster, and anything written on a photo are not caught (the prompt forbids copying names from photos
and gemini_analyzer.prompt.scrub_image_insights removes roster first names from the AI's photo notes).
"""
from __future__ import annotations

import re
from typing import Any

from .namematch import name_pattern

OTHER_STUDENT = "another student"
STAFF_MEMBER = "a staff member"
_HONORIFIC = r"(?:Ms|Mrs|Mr|Mx|Dr|Miss)\.?\s+"
_NAME_KEYS = re.compile(r"(^|_)(first_name|last_name|middle_name|preferred_name|nickname|legal_name|name|"
                        r"teacher_name|student_first_name|student_last_name|full_name)$")
_SKIP_WORDS = {"student", "the student", "teacher", "the teacher", "demo", "staff", "unknown"}


def _tokens(value: str) -> list[str]:
    out = []
    for t in re.split(r"[\s,;/()]+", value):
        t = t.strip(".-'\"")
        for part in re.split(r"-", t) + [t]:    # "Mary-Jane" -> "Mary", "Jane", "Mary-Jane"
            if part and part.casefold() not in _SKIP_WORDS and not re.fullmatch(r"(Ms|Mrs|Mr|Mx|Dr|Miss)\.?", part, re.I) \
                    and not (len(part) == 1 and part.upper() not in "AIO"):
                out.append(part)
    return out


def roster_names(roster: Any) -> dict[str, dict[str, set]]:
    """{"students": {student_id: {names}}, "staff": {key: {names}}} from any roster shape."""
    students: dict[str, set] = {}
    staff: dict[str, set] = {}

    def add(bucket: dict, key: str, v: Any) -> None:
        if isinstance(v, str) and v.strip():
            bucket.setdefault(key, set()).update(_tokens(v))

    def walk_student(sid: str, o: Any) -> None:
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, (dict, list)):
                    if k not in ("iep_goals",):
                        walk_student(sid, v)
                elif _NAME_KEYS.search(str(k)) and k != "teacher_name":
                    add(students, sid, v)
                elif k == "teacher_name":
                    add(staff, f"t:{v}", v)
        elif isinstance(o, list):
            for x in o:
                walk_student(sid, x)

    def walk(o: Any, section: str | None = None) -> None:
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "students" and isinstance(v, dict):
                    for sid, st in v.items():
                        walk_student(str(sid), st)
                elif k in ("teachers", "staff") and isinstance(v, dict):
                    for tid, t in v.items():
                        for kk, vv in (t.items() if isinstance(t, dict) else []):
                            if _NAME_KEYS.search(str(kk)):
                                add(staff, f"{k}:{tid}", vv)
                            elif kk == "device_labels" and isinstance(vv, list):
                                for lab in vv:
                                    add(staff, f"{k}:{tid}", lab)
                elif k == "class_codes" and isinstance(v, dict):
                    for entry in v.values():
                        if isinstance(entry, dict):
                            add(staff, f"c:{entry.get('teacher_id') or entry.get('teacher_name')}", entry.get("teacher_name"))
                            add(students, str(entry.get("student_id") or f"c:{id(entry)}"), entry.get("student_first_name")) \
                                if entry.get("student_first_name") else None
                elif isinstance(v, (dict, list)):
                    walk(v, section)
        elif isinstance(o, list):
            for x in o:
                walk(x, section)

    walk(roster)
    return {"students": students, "staff": staff}


def build_masks(roster: Any, session_first_name: str | None = None) -> list[tuple[re.Pattern, str]]:
    """(pattern, replacement) pairs, longest names first. Excludes the session student's own first name
    (that one is handled as "the student" and put back); their last name IS masked."""
    names = roster_names(roster or {})
    own = (session_first_name or "").strip().casefold()
    out: dict[str, tuple[re.Pattern, str]] = {}
    for label, group in ((STAFF_MEMBER, names["staff"]), (OTHER_STUDENT, names["students"])):
        for toks in group.values():
            for tok in toks:
                if label == OTHER_STUDENT and tok.casefold() == own:
                    continue
                if tok.casefold() == own and label == STAFF_MEMBER:
                    continue
                p = name_pattern(tok)
                if p is not None:
                    out[tok] = (p, label)     # a token that is both a student and a staff name: students win
    # a student's name that equals the session student's first name but belongs to another child can't be
    # told apart; it stays "the student" (safer for them, and the analysis only loses "another student").
    ordered = sorted(out.items(), key=lambda kv: (-len(kv[0]), kv[0]))
    return [v for _, v in ordered]


def _with_title(p: re.Pattern) -> re.Pattern:
    """The name preceded by a title ("Ms. Rivera"), so the title goes with the name."""
    return re.compile(rf"(?<![A-Za-z0-9])(?i:{_HONORIFIC})({p.pattern})", p.flags)


def mask_text(text: str, masks: list[tuple[re.Pattern, str]]) -> str:
    if not isinstance(text, str) or not masks:
        return text
    for p, label in masks:                  # "Ms. Rivera" -> "a staff member" (not "Ms. a staff member")
        if label == STAFF_MEMBER:
            text = _with_title(p).sub(r"\1", text)
    for p, label in masks:
        text = p.sub(label, text)
    return text


def mask_obj(obj: Any, masks: list[tuple[re.Pattern, str]]) -> Any:
    if isinstance(obj, str):
        return mask_text(obj, masks)
    if isinstance(obj, list):
        return [mask_obj(x, masks) for x in obj]
    if isinstance(obj, dict):
        return {k: mask_obj(v, masks) for k, v in obj.items()}
    return obj
