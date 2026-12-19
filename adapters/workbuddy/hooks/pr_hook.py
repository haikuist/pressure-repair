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
A minimal log line (event, project, output size; never prompt text) is
appended to ~/.pressure-repair/hook-log.jsonl for evidence and debugging.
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
    r"^([a-zA-Z])-(.+)-(\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2})$"
)


def _normalize_project_dir(raw: str) -> str:
    path = raw.strip().rstrip("\\/")
    if not path:
        return path
    base = re.split(r"[\\/]", path)[-1]
    if _TIMESTAMP_DIR_RE.match(base):
        parent = re.split(r"[\\/][^\\/]+$", path)[0]
        return parent or path
    return path


def _decode_slug_candidates(slug: str) -> list[str]:
    """Yield possible Windows paths for a transcript project slug.

    The slug replaces ':' and path separators with '-'. Folder names may
    themselves contain '-', so every dash is ambiguous; candidates are
    checked for existence by the caller.
    """
    match = re.match(r"^([a-zA-Z])-(.+)$", slug)
    if not match:
        return []
    drive, rest = match.group(1).upper(), match.group(2)
    parts = rest.split("-")
    if len(parts) > 12:
        return [f"{drive}:\\" + "\\".join(parts)]
    candidates = []
    # Each gap between parts is either a separator or a literal dash.
    for mask in range(1 << (len(parts) - 1)):
        segments = [parts[0]]
        for index, part in enumerate(parts[1:]):
            if mask & (1 << index):
                segments[-1] = segments[-1] + "-" + part
            else:
                segments.append(part)
        candidates.append(f"{drive}:\\" + "\\".join(segments))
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
        parent_slug = f"{timestamp.group(1)}-{timestamp.group(2)}"
        for candidate in _decode_slug_candidates(parent_slug):
            if os.path.isdir(candidate):
                return candidate
        decoded = _decode_slug_candidates(parent_slug)
        return decoded[0] if decoded else ""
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
    fallback = r"D:\workbuddy"
    if os.path.isdir(fallback):
        return fallback
    return str(Path.home())


def _log(event: str, project: str, output: str) -> None:
    try:
        log_path = Path.home() / ".pressure-repair" / "hook-log.jsonl"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": _dt.datetime.now().isoformat(timespec="seconds"),
            "event": event,
            "project": project,
            "output_chars": len(output),
            "injected": "additionalContext" in output and len(output) > 90,
            "home": str(Path.home()),
            "env": {
                key: os.environ.get(key, "")
                for key in (
                    "USERPROFILE",
                    "HOME",
                    "PLUGIN_DATA",
                    "CLAUDE_PLUGIN_DATA",
                    "CODEX_HOME",
                    "PRESSURE_REPAIR_RULES_FILE",
                    "CODEBUDDY_PLUGIN_ROOT",
                )
            },
        }
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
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
        # WorkBuddy sets CLAUDE_PLUGIN_DATA to its per-plugin data dir, which
        # repair_rules.store_path() would honor over the shared store. Pin the
        # shared ~/.pressure-repair/rules.json so rules stay consistent
        # across hosts, and drop host data-dir overrides for the child.
        child_env = dict(os.environ)
        for key in ("PLUGIN_DATA", "CLAUDE_PLUGIN_DATA", "CODEX_HOME"):
            child_env.pop(key, None)
        child_env["PRESSURE_REPAIR_RULES_FILE"] = str(
            Path.home() / ".pressure-repair" / "rules.json"
        )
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
