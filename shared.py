#!/usr/bin/env python3
"""
shared — Shared utilities for speaker-profiler standalone.

Extracted from Bronzo toolchain nanobot_utils.py.
Only the functions used by speaker-profiler are included.

Path constants use ~/.speaker_profiler/ for standalone distribution.
"""

import os
import sys
import json
import shutil
import tempfile
from pathlib import Path
from typing import Optional

# ─── Path Constants ───────────────────────────────────────────────────────────

SPEAKER_PROFILER_DIR = Path.home() / ".speaker_profiler"
ENV_PATH = SPEAKER_PROFILER_DIR / ".env"

# ─── Internal state ───────────────────────────────────────────────────────────

_env_cache = None

# ─── Shared Functions ─────────────────────────────────────────────────────────

def json_output(data, file=sys.stdout):
    """
    Print data as formatted JSON on stdout.

    Standard for all tools: structured output on stdout, errors on stderr.
    """
    print(json.dumps(data, ensure_ascii=False, indent=2), file=file)


def json_error(message: str, exit_code: int = 1):
    """
    Print error as JSON on stderr and exit.
    """
    print(json.dumps({"error": message}), file=sys.stderr)
    sys.exit(exit_code)


def read_json(path: Path, default=None):
    """
    Safely read a JSON file. Returns default if file does not exist.
    """
    if not path.exists():
        if default is not None:
            return default
        json_error(f"File not found: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        json_error(f"JSON parse error in {path}: {e}")


def write_json_safe(path: Path, data, ensure_dir: bool = True) -> None:
    """
    Write a JSON file with atomic write (temp file + rename).

    Prevents corruption on mid-write crash.
    """
    if ensure_dir:
        path.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_path = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.tmp.",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(fd)
        shutil.move(tmp_path, str(path))
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def load_env(required: Optional[list] = None) -> dict:
    """
    Load .env file and return dict {key: value}.
    Also sets variables in os.environ (without overwriting).
    """
    global _env_cache
    if _env_cache is not None:
        return _env_cache

    env = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            env[key] = value
            os.environ.setdefault(key, value)

    if required:
        missing = [k for k in required if not env.get(k)]
        if missing:
            print(json.dumps({
                "error": f"Missing keys in {ENV_PATH}: {', '.join(missing)}"
            }), file=sys.stderr)
            sys.exit(1)

    _env_cache = env
    return env
