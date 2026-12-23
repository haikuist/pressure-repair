#!/usr/bin/env python3
"""WorkBuddy hook adapter for Pressure Repair.

WorkBuddy hook contract (verified 2026-12-19, WorkBuddy 5.13.2):
- SessionStart stdin has no cwd; it carries transcript_path whose parent
  directory name encodes the session cwd (e.g. d-workbuddy-2026-12-19-17-26-31).
- UserPromptSubmit stdin carries cwd and prompt.
- WorkBuddy gives each ad-hoc session a timestamped working directory
  (D:\\workbuddy\\YYYY-MM-DD-HH-MM-SS), so project-scoped rules would never
  survive to the next session if keyed on the raw cwd.

This wrapper resolves a stable project directory, injects it as payload cwd,
and forwards to the shared repair_rules.py hook entry points unchanged.
Timestamped session directories map to their parent; a real project folder
opened in WorkBuddy keeps its own identity.

The wrapper never breaks the session: any failure exits 0 with an empty
additionalContext for SessionStart and no output for UserPromptSubmit.
Debug logging is opt-in via PRESSURE_REPAIR_DEBUG=1 and then appends a
0o600 rotating line (event, project, output size; never prompt text or env)
to ~/.pressure-repair/hook-log.jsonl.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

_TIMESTAMP_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2}$")
_SLUG_TIMESTAMP_RE = re.compile(
    r"^(?:([a-zA-Z])-)?(.+)-(\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2})$"
)


def _normalize_project_dir(raw: str) -> str:
    path = raw.strip().rstrip("\\/")
    if not path:
        return path
    parts = re.split(r"[\\/]", path)
    base = parts[-1]
    parent = parts[-2] if len(parts) > 1 else ""
    # WorkBuddy ad-hoc sessions live under a workbuddy root with a timestamped
    # child directory (D://workbuddy//YYYY-MM-DD-HH-MM-SS). Only normalize that
    # known layout so a real project folder with a timestamp-like name keeps
    # its own project identity.
    if _TIMESTAMP_DIR_RE.match(base) and parent.casefold() == "workbuddy":
        normalized_parent = re.split(r"[\\/][^\\/]+$", path)[0]
        return normalized_parent or path
    return path


def _decode_slug_candidates(slug: str) -> list[str]:
    """Yield possible paths for a transcript project slug.

    The slug replaces ':' and path separators with '-'. Folder names may
    themselves contain '-', so every dash is ambiguous; candidates are
    checked for existence by the caller. Non-Windows paths never get a drive
    letter, and long slugs use a bounded set of likely candidates.
    """
    if os.name == "nt":
        match = re.match(r"^([a-zA-Z])-(.+)$", slug)
        if not match:
            return []
        prefix = f"{match.group(1).upper()}:\\"
        rest = match.group(2)
        sep = "\\"
    else:
        rest = slug.lstrip("-")
        if not rest:
            return []
        prefix = "/"
        sep = "/"
    parts = rest.split("-")
    if len(parts) > 12:
        return [prefix + sep.join(parts)]
    gaps = len(parts) - 1
    if gaps > 8:
        masks = [0] + [1 << index for index in range(gaps)]
    else:
        masks = range(1 << gaps)
    candidates = []
    # Each gap between parts is either a separator or a literal dash.
    for mask in masks:
        segments = [parts[0]]
        for index, part in enumerate(parts[1:]):
            if mask & (1 << index):
                segments[-1] = segments[-1] + "-" + part
            else:
                segments.append(part)
        candidates.append(prefix + sep.join(segments))
    # Prefer fewer literal dashes (plain separator decoding) first.
    candidates.sort(key=lambda item: item.count("-"))
    return candidates


def _project_from_transcript(transcript_path: str) -> str:
    if not transcript_path:
        return ""
    slug = Path(transcript_path.replace("\\", "/")).parent.name
    if not slug:
        return ""
    timestamp = _SLUG_TIMESTAMP_RE.match(slug)
    if timestamp:
        drive, rest = timestamp.group(1), timestamp.group(2)
        parent_slug = f"{drive}-{rest}" if drive else rest
        candidates = _decode_slug_candidates(parent_slug)
        for candidate in candidates:
            if os.path.isdir(candidate):
                return _normalize_project_dir(candidate)
        # No decoded candidate exists on disk: fall through to the home-store
        # fallback instead of inventing a phantom project scope.
        return ""
    for candidate in _decode_slug_candidates(slug):
        if os.path.isdir(candidate):
            return _normalize_project_dir(candidate)
    return ""


def resolve_project_dir(payload: dict) -> str:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return _normalize_project_dir(cwd)
    from_transcript = _project_from_transcript(str(payload.get("transcript_path") or ""))
    if from_transcript:
        return from_transcript
    return str(Path.home())


def _log(event: str, project: str, output: str) -> None:
    debug = os.environ.get("PRESSURE_REPAIR_DEBUG", "").strip().lower()
    if debug not in ("1", "true", "yes", "on"):
        return
    try:
        log_path = Path.home() / ".pressure-repair" / "hook-log.jsonl"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if log_path.exists() and log_path.stat().st_size >= 1024 * 1024:
                rotated = log_path.with_name(log_path.name + ".1")
                log_path.replace(rotated)
        except OSError:
            pass
        entry = {
            "ts": _dt.datetime.now().isoformat(timespec="seconds"),
            "host": "workbuddy",
            "event": event,
            "project": project,
            "output_chars": len(output),
            "injected": "additionalContext" in output and len(output) > 90,
        }
        fd = os.open(
            str(log_path),
            os.O_CREAT | os.O_APPEND | os.O_WRONLY,
            0o600,
        )
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        try:
            os.chmod(log_path, 0o600)
        except OSError:
            pass
    except OSError:
        pass


def main(argv: list[str]) -> int:
    event = argv[1] if len(argv) > 1 else ""
    subcommand = {
        "SessionStart": "hook-session-start",
        "UserPromptSubmit": "hook-user-prompt",
    }.get(event)
    raw = "" if sys.stdin.isatty() else sys.stdin.read(1_000_000)
    try:
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except json.JSONDecodeError:
        payload = {}
    project = ""
    output = ""
    try:
        if subcommand is None:
            raise ValueError(f"unknown hook event: {event!r}")
        project = resolve_project_dir(payload)
        payload["cwd"] = project
        plugin_root = Path(__file__).resolve().parent.parent
        script = (
            plugin_root
            / "skills"
            / "pressure-repair"
            / "scripts"
            / "repair_rules.py"
        )
        # repair_rules.store_path() now defaults to ~/.pressure-repair/rules.json
        # (source == "default") and only reads PLUGIN_DATA / CLAUDE_PLUGIN_DATA /
        # CODEX_HOME to discover legacy stores for one-time migration. Preserve
        # an explicit PRESSURE_REPAIR_RULES_FILE, but do not fabricate one or
        # strip those legacy vars when no override exists.
        child_env = dict(os.environ)
        override = str(child_env.get("PRESSURE_REPAIR_RULES_FILE") or "").strip()
        if override:
            child_env["PRESSURE_REPAIR_RULES_FILE"] = override
        else:
            child_env.pop("PRESSURE_REPAIR_RULES_FILE", None)
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(script), subcommand],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=8,
            env=child_env,
        )
        output = result.stdout.strip()
    except Exception as exc:  # hook must never break the session
        print(f"[pressure-repair] {type(exc).__name__}: {exc}", file=sys.stderr)
        output = ""
    if not output and event == "SessionStart":
        output = json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": "",
                }
            },
            ensure_ascii=False,
        )
    if output:
        print(output)
    _log(event, project, output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
