"""Settings for the infra/ Python helpers, read the same way infra/config.sh reads them.

Order: a value already in the environment wins; otherwise infra/deploy.env (copy of
infra/deploy.env.example, gitignored) fills it in. There is no default project: a helper that needs
the cloud stops with a clear message instead of silently acting on someone else's project id.

    from deploy_env import load_into_environ, require_project
    load_into_environ()
    PROJECT = os.environ.get("PROJECT_ID", "")
    ...
    def main():
        require_project(PROJECT)

Only plain KEY=VALUE lines are read (optional "export", optional quotes, # comments). ${VAR} and $VAR
are expanded from what is already known. Nothing is executed. Never put secrets in deploy.env.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

DEPLOY_ENV = Path(__file__).resolve().parent / "deploy.env"
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _value(raw: str) -> str:
    raw = raw.strip()
    if raw[:1] in ("'", '"'):
        q = raw[0]
        end = raw.find(q, 1)
        return raw[1:end] if end > 0 else raw[1:]
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


def read(path: Path | str | None = None) -> dict[str, str]:
    """The KEY=VALUE pairs in deploy.env (empty if the file is missing), ${VAR} expanded."""
    p = Path(path) if path else Path(os.environ.get("GOALVERA_DEPLOY_ENV") or DEPLOY_ENV)
    if not p.is_file():
        return {}
    out: dict[str, str] = {}
    for line in p.read_text().splitlines():
        m = _LINE.match(line)
        if not m or line.lstrip().startswith("#"):
            continue
        known = {**out, **os.environ}
        out[m.group(1)] = _REF.sub(lambda r: known.get(r.group(1) or r.group(2), ""), _value(m.group(2)))
    return out


def load_into_environ(path: Path | str | None = None) -> dict[str, str]:
    """Copy deploy.env values into os.environ where the environment doesn't already set them."""
    vals = read(path)
    for k, v in vals.items():
        if v != "" and not os.environ.get(k):
            os.environ[k] = v
    return vals


def require_project(project: str | None) -> str:
    """Stop (exit 2) unless a real Google Cloud project id is set."""
    if not project:
        sys.exit("PROJECT_ID is not set. Put PROJECT_ID=<your project id> in infra/deploy.env "
                 "(copy infra/deploy.env.example) or run: export PROJECT_ID=<your project id>")
    return project
