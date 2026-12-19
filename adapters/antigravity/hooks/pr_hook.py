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
A minimal log line (event, project, sizes; never prompt text) is appended
to ~/.pressure-repair/hook-log.jsonl.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

# Pin the shared store before importing repair_rules (its store_path()
# honors PRESSURE_REPAIR_RULES_FILE first, then host data-dir env vars).
os.environ["PRESSURE_REPAIR_RULES_FILE"] = str(
    Path.home() / ".pressure-repair" / "rules.json"
)
for _key in ("PLUGIN_DATA", "CLAUDE_PLUGIN_DATA", "CODEX_HOME"):
    os.environ.pop(_key, None)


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
        if "antigravity" in parts and "brain" in parts:
            return str(Path.home())
        return cwd
    paths = payload.get("workspacePaths")
    if isinstance(paths, list):
        for item in paths:
            if isinstance(item, str) and item.strip():
                return item.strip()
    return str(Path.home())


def _seen_once(conversation_id: str, prompt: str) -> bool:
    """True the first time this (conversation, prompt) pair is processed."""
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]
    key = f"{conversation_id}:{digest}"
    state_path = Path.home() / ".pressure-repair" / "antigravity-seen.json"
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
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        tmp.replace(state_path)
    except OSError:
        pass
    return True


def _inject(text: str) -> str:
    if not text.strip():
        return "{}"
    return json.dumps(
        {"injectSteps": [{"systemMessage": {"systemMessage": text}}]},
        ensure_ascii=False,
    )


def _log(event: str, project: str, output: str, extra: dict) -> None:
    try:
        log_path = Path.home() / ".pressure-repair" / "hook-log.jsonl"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": _dt.datetime.now().isoformat(timespec="seconds"),
            "host": "antigravity",
            "event": event,
            "project": project,
            "output_chars": len(output),
            "injected": "injectSteps" in output,
            **extra,
        }
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def main(argv: list[str]) -> int:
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
        rr = _load_repair_rules()
        if event == "SessionStart":
            _, loaded, active, context = rr.build_context(project)
            extra = {"loaded": loaded, "active": active}
            output = _inject(context)
        elif event == "PreInvocation":
            prompt = payload.get("lastUserInput")
            prompt = prompt if isinstance(prompt, str) else ""
            conversation = str(payload.get("conversationId") or "")
            extra = {"invocationNum": payload.get("invocationNum")}
            if prompt.strip() and _seen_once(conversation, prompt):
                extra["processed"] = True
                if rr._REWORK_SIGNAL_RE.search(rr._normalize_text(prompt)):
                    proj = rr.project_identity(project)
                    candidate = None
                    candidate_text = rr.extract_candidate_rule(prompt)
                    if candidate_text:
                        outcome = rr.suggest_candidate(candidate_text, project)
                        extra["candidate_action"] = outcome["action"]
                        if outcome["action"] in ("created", "updated"):
                            candidate = outcome["rule"]
                    relevant = rr.find_relevant_rules(proj["id"], prompt)
                    if candidate is not None or relevant:
                        lines = [
                            f'Pressure Repair rework prompt detected for project '
                            f'"{proj["name"]}". The current user instruction '
                            "always overrides stored rules."
                        ]
                        if relevant:
                            lines.append("Relevant approved project rules:")
                            for rule in relevant:
                                lines.append(f"- {rr._format_rule(rule)}")
                            lines.append(
                                "If a stored rule conflicts with the current "
                                "user instruction, you MUST explicitly disclose "
                                "the conflict and ask whether to disable the "
                                "old rule."
                            )
                        if candidate is not None:
                            lines.append(
                                "Candidate rule for user approval (status: "
                                "suggested; NOT active):"
                            )
                            lines.append(
                                f"- {rr._format_rule(candidate)} "
                                f"[id: {candidate['id']}]"
                            )
                            lines.append(
                                "Do not treat this candidate as active or "
                                "interrupt the current repair for it. After "
                                "completing the repair, ask once whether the "
                                "user wants to approve or dismiss it; if the "
                                "wording needs changes, ask for the corrected "
                                "wording before saving it."
                            )
                        output = _inject("\n".join(lines))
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
