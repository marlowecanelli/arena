"""Files on disk: JSON records that are written once and never changed."""

from __future__ import annotations

import json
import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def dumps(obj) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_new(path: Path, text: str) -> None:
    """Write a file that must not exist yet. The link step is atomic, so a
    record is either fully there or not there, and a second writer fails
    with FileExistsError instead of replacing the first one's work."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        os.link(tmp, path)
    finally:
        tmp.unlink()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_env(path: Path | None = None) -> dict:
    """Settings from the .env file, with real environment variables on top
    (that is how GitHub Actions secrets arrive)."""
    path = path or REPO / ".env"
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip("'\"")
    values.update(os.environ)
    return values
