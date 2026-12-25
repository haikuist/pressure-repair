#!/usr/bin/env python3
"""Antigravity hook adapter for Pressure Repair.

Contract (Antigravity App 2.41.3 / agy CLI 1.5.31, docs + local builtin
agy-customizations/docs/hooks.md, verified 2026-12-19):
- hooks.json lives at the plugin root, keyed by hook name.
- SessionStart fires once per new conversation; stdout
  {"injectSteps":[{"systemMessage":{"systemMessage": "..."}}]} injects.
- PreInvocation fires before every model call; stdin carries common fields
  including conversationId, workspacePaths, cwd, lastUserInput,
  invocationNum. Same injectSteps output.
- Commands run through cmd.exe on Windows; stdin/stdout JSON, camelCase.

PreInvocation fires per model call, not per user prompt, so candidate
extraction is deduped on (conversationId, sha256(lastUserInput)) in
~/.pressure-repair/antigravity-seen.json: each distinct user prompt is
processed once, and the ask-once injection happens only on that pass.

Rules are shared with the other hosts in ~/.pressure-repair/rules.json.
The wrapper never breaks the session: any failure exits 0 with {}.
Debug logging is opt-in via PRESSURE_REPAIR_DEBUG=1 and then appends a
minimal 0o600 rotating log line to ~/.pressure-repair/hook-log.jsonl.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path


def _load_repair_rules():
    script = (
        Path(__file__).resolve().parent.parent
        / "skills"
        / "pressure-repair"
        / "scripts"
        / "repair_rules.py"
    )
    spec = importlib.util.spec_from_file_location("repair_rules", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _project_dir(payload: dict) -> str:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        cwd = cwd.strip()
        # No-Project conversations run in a per-conversation scratch dir
        # (~/.gemini/antigravity/brain/<id>/scratch); scope those to home
        # so approved home rules load and candidates persist across chats.
        parts = [p.lower() for p in Path(cwd).parts]
        # No-Project scratch dirs have the exact shape
        # ~/.gemini/antigravity/brain/<conversation-id>/scratch.
        for index in range(len(parts) - 4):
            if (
                index + 4 == len(parts) - 1
                and parts[index:index + 3] == [".gemini", "antigravity", "brain"]
                and parts[index + 4] == "scratch"
            ):
                return str(Path.home())
        return cwd
    paths = payload.get("workspacePaths")
    if isinstance(paths, list):
        for item in paths:
            if isinstance(item, str) and item.strip():
                return item.strip()
    return str(Path.home())


def _seen_once(conversation_id: str, prompt: str, rr=None) -> bool:
    """True the first time this (conversation, prompt) pair is processed."""
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]
    key = f"{conversation_id}:{digest}"
    state_path = Path.home() / ".pressure-repair" / "antigravity-seen.json"
    module = rr or _load_repair_rules()
    try:
        with module.file_lock(state_path):
            try:
                state = json.loads(state_path.read_text(encoding="utf-8"))
                if not isinstance(state, dict):
                    state = {}
            except (OSError, json.JSONDecodeError):
                state = {}
            if key in state:
                return False
            state[key] = _dt.datetime.now().isoformat(timespec="seconds")
            # Keep the dedupe file bounded; oldest entries drop first.
            if len(state) > 500:
                for old in sorted(state, key=state.get)[: len(state) - 500]:
                    del state[old]
            tmp = state_path.with_name(
                f".{state_path.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp"
            )
            try:
                state_path.parent.mkdir(parents=True, exist_ok=True)
                # Create the temp file with 0o600 from the start so the state
                # is never briefly readable with a wider mode.
                fd = os.open(
                    str(tmp),
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                    0o600,
                )
                try:
                    handle = os.fdopen(fd, "w", encoding="utf-8")
                except BaseException:
                    os.close(fd)
                    raise
                with handle:
                    handle.write(json.dumps(state, ensure_ascii=False))
                tmp.replace(state_path)
                try:
                    os.chmod(state_path, 0o600)
                except OSError:
                    pass
            except OSError:
                try:
                    tmp.unlink()
                except OSError:
                    pass
            return True
    except Exception:
        return True


def _inject(text: str) -> str:
    if not text.strip():
        return "{}"
    return json.dumps(
        {"injectSteps": [{"systemMessage": {"systemMessage": text}}]},
        ensure_ascii=False,
    )


def _log(event: str, project: str, output: str, extra: dict) -> None:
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
            "host": "antigravity",
            "event": event,
            "project": project,
            "output_chars": len(output),
            "injected": "injectSteps" in output,
            **extra,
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
    # Preserve an explicit PRESSURE_REPAIR_RULES_FILE; otherwise let
    # repair_rules use its canonical home default (source == "default") and
    # keep legacy env vars available for one-time migration detection.
    # Done in main() so importing this module has no env side effects.
    override = os.environ.get("PRESSURE_REPAIR_RULES_FILE", "").strip()
    if override:
        os.environ["PRESSURE_REPAIR_RULES_FILE"] = override
    else:
        os.environ.pop("PRESSURE_REPAIR_RULES_FILE", None)
    event = argv[1] if len(argv) > 1 else ""
    raw = "" if sys.stdin.isatty() else sys.stdin.read(1_000_000)
    try:
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except json.JSONDecodeError:
        payload = {}
    project = _project_dir(payload)
    output = "{}"
    extra: dict = {}
    try:
        if (int(sys.version_info.major), int(sys.version_info.minor)) < (3, 12):
            raise RuntimeError(
                "Python 3.12+ is required (minimum 3.12; 3.12-3.13 tested)."
            )
        rr = _load_repair_rules()
        if event == "SessionStart":
            session_id = payload.get("conversationId")
            session_id = session_id if isinstance(session_id, str) and session_id else None
            _, loaded, active, context = rr.build_context(
                project, session_id=session_id
            )
            if loaded:
                rr.log_injection_fingerprint(
                    [
                        rule["id"]
                        for rule in rr.select_resident_rules(
                            project, session_id=session_id
                        )
                    ]
                )
            extra = {"loaded": loaded, "active": active}
            output = _inject(context)
        elif event == "PreInvocation":
            prompt = payload.get("lastUserInput")
            prompt = prompt if isinstance(prompt, str) else ""
            conversation = str(payload.get("conversationId") or "")
            extra = {"invocationNum": payload.get("invocationNum")}
            if prompt.strip() and _seen_once(conversation, prompt, rr):
                extra["processed"] = True
                ctx = rr._payload_context(payload)
                context = rr.prompt_hook_context(
                    prompt,
                    project,
                    files=ctx["files"],
                    command=ctx["command"],
                    tags=ctx["tags"],
                    tool=ctx["tool"],
                    session_id=conversation or ctx["session_id"],
                )
                if context:
                    output = _inject(context)
            else:
                extra["processed"] = False
        else:
            raise ValueError(f"unknown hook event: {event!r}")
    except Exception as exc:  # hook must never break the session
        print(f"[pressure-repair] {type(exc).__name__}: {exc}", file=sys.stderr)
        output = "{}"
        extra["error"] = f"{type(exc).__name__}: {exc}"
    print(output)
    _log(event, project, output, extra)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
