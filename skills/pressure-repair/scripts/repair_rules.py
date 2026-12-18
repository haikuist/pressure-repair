#!/usr/bin/env python3
"""Approved project rework rules for Pressure Repair.

Storage is local, project-scoped, and limited to user-approved one-line rules.
No network calls or third-party packages are used.

The rule model (if-then rules, statuses, bilingual similarity, and constraint
guards) is adapted from claude-mem's src/services/work-view/my-rules.mjs
(Apache-2.0, Copyright 2026 Alex Newman). Atomic replacement and lock-file
behavior are adapted from modelcontextprotocol/servers/src/memory/index.ts.
See THIRD_PARTY_NOTICES.md and licenses/ for attribution and license texts.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as _dt
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple


MAX_LOAD_RULES = 5
MAX_WHEN_CHARS = 240
MAX_THEN_CHARS = 500
LOCK_TIMEOUT_SECONDS = 2.0
LOCK_STALE_SECONDS = 30.0
STATUSES = ("on", "off")

_CJK_RUN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+")
_LATIN_WORD_RE = re.compile(r"[a-z0-9]+")
_CJK_STOP_CHARS = set("的了是在和与及要不把给用按只先再从对为到也都有就这那会让时中里上下来去并或而被将很更最")
_LATIN_STOP_WORDS = {
    "the", "a", "an", "to", "of", "in", "on", "for", "with", "by", "is",
    "are", "be", "it", "this", "that", "when", "then", "and", "or", "not",
    "do", "always", "never", "use", "make",
}
_COUNT_WORDS = {
    "once": "1", "twice": "2", "one": "1", "two": "2", "three": "3",
    "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
    "nine": "9", "ten": "10", "一": "1", "两": "2", "二": "2", "三": "3",
    "四": "4", "五": "5", "六": "6", "七": "7", "八": "8", "九": "9",
    "十": "10",
}
_QUANTITY_RE = re.compile(
    r"\d+(?:\.\d+)?%?|\b(?:once|twice)\b|"
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten)"
    r"(?=\s+(?:times?|attempts?|retries|seconds?|minutes?|hours?|days?|steps?|lines?)\b)|"
    r"(?<!哪|每|这|那|第)[一两二三四五六七八九十](?=次|遍|轮|步|行|秒|分钟|小时|天)"
)
_NEGATIVE_RE = re.compile(
    r"不要|不得|不许|禁止|不能|不准|切勿|避免|无需|不必|别|不|勿|严禁|"
    r"\b(?:no|not|never|without|avoid|forbid|skip)\b|n['’]t",
    re.IGNORECASE,
)
_DIRECTION_RE = re.compile(
    r"启用|禁用|关闭|开启|允许|拒绝|删除|保留|增加|减少|"
    r"\b(?:enable|disable|allow|deny|remove|keep|delete|before|after|increase|decrease)\b",
    re.IGNORECASE,
)
_NAME_RE = re.compile(r"[\w.-]+(?:/[\w.-]+)+|[\w-]+\.[a-zA-Z]+|\b[A-Z][A-Z0-9_]{1,}\b")


class RuleError(Exception):
    """A user-facing rule operation error."""


def _utc_now() -> str:
    return (
        _dt.datetime.now(_dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _normalize_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    return re.sub(r"\s+", " ", text).strip()


def _clean_field(raw: Any, *, field: str, max_length: int, required: bool) -> str:
    text = _normalize_text(raw)
    if not text:
        if required:
            raise RuleError(f"{field} is required.")
        return ""
    if len(text) > max_length:
        raise RuleError(f"{field} is too long (maximum {max_length} characters).")
    if any(ord(ch) < 32 for ch in text):
        raise RuleError(f"{field} contains control characters.")
    return text


def _feature_weights(text: str) -> Tuple[Dict[str, float], float]:
    normalized = _normalize_text(text).casefold()
    weights: Dict[str, float] = {}

    def add(key: str, weight: float) -> None:
        if weight > weights.get(key, 0.0):
            weights[key] = weight

    for match in _CJK_RUN_RE.finditer(normalized):
        run = match.group(0)
        for index, char in enumerate(run):
            if char not in _CJK_STOP_CHARS:
                add(f"c1:{char}", 0.35)
            if index + 1 < len(run):
                add(f"c2:{run[index:index + 2]}", 1.0)
    for match in _LATIN_WORD_RE.finditer(normalized):
        word = match.group(0)
        if len(word) < 2 or word in _LATIN_STOP_WORDS:
            continue
        add(f"w:{word}", 1.0)
        if len(word) >= 5:
            for index in range(len(word) - 2):
                add(f"l3:{word[index:index + 3]}", 0.3)
    return weights, sum(weights.values())


def _weighted_similarity(
    left: Tuple[Dict[str, float], float],
    right: Tuple[Dict[str, float], float],
) -> float:
    left_weights, left_sum = left
    right_weights, right_sum = right
    if not left_sum or not right_sum:
        return 0.0
    smaller, larger = (
        (left_weights, right_weights)
        if len(left_weights) <= len(right_weights)
        else (right_weights, left_weights)
    )
    overlap = 0.0
    for key, weight in smaller.items():
        if key in larger:
            overlap += min(weight, larger[key])
    if not overlap:
        return 0.0
    dice = (2.0 * overlap) / (left_sum + right_sum)
    containment = overlap / min(left_sum, right_sum)
    length_ratio = min(left_sum, right_sum) / max(left_sum, right_sum)
    return 0.55 * dice + 0.45 * containment if length_ratio >= 0.45 else dice


def rule_similarity(left: Dict[str, Any], right: Dict[str, Any]) -> float:
    left_when = _normalize_text(left.get("when"))
    right_when = _normalize_text(right.get("when"))
    left_then = _normalize_text(left.get("then"))
    right_then = _normalize_text(right.get("then"))
    if not left_then or not right_then:
        return 0.0
    if (
        left_when.casefold() == right_when.casefold()
        and left_then.casefold() == right_then.casefold()
    ):
        return 1.0
    left_full = f"{left_when} {left_then}".strip()
    right_full = f"{right_when} {right_then}".strip()
    full_score = _weighted_similarity(_feature_weights(left_full), _feature_weights(right_full))
    then_score = 0.0
    if left_when != left_then or right_when != right_then:
        then_score = 0.96 * _weighted_similarity(
            _feature_weights(left_then), _feature_weights(right_then)
        )
    return min(1.0, max(full_score, then_score))


def _constraint_signature(when: str, then: str) -> Tuple[Any, ...]:
    raw = f"{when} {then}"
    value = unicodedata.normalize("NFKC", raw).casefold()
    negative = _NEGATIVE_RE.findall(value)
    direction = _DIRECTION_RE.findall(value)
    numbers = [_COUNT_WORDS.get(item, item) for item in _QUANTITY_RE.findall(value)]
    names = _NAME_RE.findall(raw)
    return (
        tuple(sorted(negative)),
        tuple(sorted(direction)),
        tuple(sorted(numbers)),
        tuple(sorted(names)),
    )


def _chmod_private(path: Path, mode: int) -> None:
    if os.name == "nt":
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def project_identity(start: Optional[str] = None) -> Dict[str, str]:
    raw = Path(start).expanduser() if start else Path.cwd()
    try:
        current = raw.resolve()
    except OSError:
        current = raw.absolute()
    if current.is_file():
        current = current.parent
    root = current
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            root = candidate
            break
    canonical = str(root).replace("\\", "/").rstrip("/")
    if os.name == "nt":
        canonical = canonical.casefold()
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
    return {"id": f"proj-{digest}", "name": root.name or "project"}


def store_path() -> Path:
    override = os.environ.get("PRESSURE_REPAIR_RULES_FILE")
    if override:
        return Path(override).expanduser()
    plugin_data = os.environ.get("PLUGIN_DATA") or os.environ.get("CLAUDE_PLUGIN_DATA")
    if plugin_data:
        return Path(plugin_data).expanduser() / "rules.json"
    codex_home = os.environ.get("CODEX_HOME")
    if codex_home:
        return Path(codex_home).expanduser() / "pressure-repair" / "rules.json"
    return Path.home() / ".pressure-repair" / "rules.json"


def _read_store(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {"version": 1, "rules": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuleError(f"Cannot read rule store: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise RuleError("Rule store has an invalid shape; refusing to modify it.")
    for item in data["rules"]:
        required = (
            "id", "project_id", "project_name", "when", "then",
            "status", "created_at", "updated_at",
        )
        if not isinstance(item, dict) or any(key not in item for key in required):
            raise RuleError("Rule store contains an invalid rule record.")
        if item["status"] not in STATUSES:
            raise RuleError(f"Rule store contains unsupported status: {item['status']}")
    return {"version": 1, "rules": data["rules"]}


def _write_store(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _chmod_private(path.parent, 0o700)
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        _chmod_private(tmp_path, 0o600)
        os.replace(str(tmp_path), str(path))
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


@contextlib.contextmanager
def _store_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    _chmod_private(path.parent, 0o700)
    lock_path = Path(f"{path}.lock")
    token = f"{os.getpid()}:{time.time_ns()}"
    deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
    fd: Optional[int] = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.write(fd, (token + "\n").encode("utf-8"))
            os.fsync(fd)
            os.close(fd)
            fd = None
            break
        except FileExistsError:
            try:
                age = time.time() - lock_path.stat().st_mtime
            except FileNotFoundError:
                continue
            if age > LOCK_STALE_SECONDS:
                try:
                    lock_path.unlink()
                except FileNotFoundError:
                    pass
                continue
            if time.monotonic() >= deadline:
                raise RuleError("Rule store is busy; try again.")
            time.sleep(0.05)
    try:
        yield
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            owner = lock_path.read_text(encoding="utf-8").strip()
            if owner == token:
                lock_path.unlink()
        except OSError:
            pass


def _rule_id(project_id: str, when: str, then: str) -> str:
    payload = "\n".join((project_id, when.casefold(), then.casefold()))
    return "rule-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _public_rule(rule: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": rule["id"],
        "project_id": rule["project_id"],
        "project_name": rule["project_name"],
        "when": rule["when"],
        "then": rule["then"],
        "status": rule["status"],
        "created_at": rule["created_at"],
        "updated_at": rule["updated_at"],
    }


def add_rule(when_raw: str, then_raw: str, project_start: Optional[str] = None) -> Dict[str, Any]:
    when = _clean_field(when_raw, field="when", max_length=MAX_WHEN_CHARS, required=False)
    then = _clean_field(then_raw, field="then", max_length=MAX_THEN_CHARS, required=True)
    project = project_identity(project_start)
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        for existing in store["rules"]:
            if existing["project_id"] != project["id"]:
                continue
            same_text = (
                existing["when"].casefold() == when.casefold()
                and existing["then"].casefold() == then.casefold()
            )
            same_constraints = (
                _constraint_signature(existing["when"], existing["then"])
                == _constraint_signature(when, then)
            )
            if same_text or (same_constraints and rule_similarity(existing, {"when": when, "then": then}) >= 0.9):
                return {
                    "action": "unchanged",
                    "reason": "matching rule already exists",
                    "rule": _public_rule(existing),
                }
        now = _utc_now()
        rule = {
            "id": _rule_id(project["id"], when, then),
            "project_id": project["id"],
            "project_name": project["name"],
            "when": when,
            "then": then,
            "status": "on",
            "created_at": now,
            "updated_at": now,
        }
        store["rules"].append(rule)
        _write_store(path, store)
    return {"action": "added", "rule": _public_rule(rule)}


def list_rules(project_start: Optional[str] = None, show_all: bool = False) -> Dict[str, Any]:
    project = project_identity(project_start)
    store = _read_store(store_path())
    rules = store["rules"] if show_all else [
        rule for rule in store["rules"] if rule["project_id"] == project["id"]
    ]
    rules = sorted(rules, key=lambda rule: rule["id"])
    rules = sorted(rules, key=lambda rule: rule["updated_at"], reverse=True)
    rules = sorted(rules, key=lambda rule: 0 if rule["status"] == "on" else 1)
    return {
        "project": project,
        "show_all": show_all,
        "count": len(rules),
        "rules": [_public_rule(rule) for rule in rules],
    }


def change_status(
    rule_id: str,
    status: str,
    project_start: Optional[str] = None,
) -> Dict[str, Any]:
    if status not in STATUSES:
        raise RuleError(f"Unsupported status: {status}")
    project = project_identity(project_start)
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        match = next((rule for rule in store["rules"] if rule["id"] == rule_id), None)
        if match is None:
            raise RuleError(f"Rule not found: {rule_id}")
        if match["project_id"] != project["id"]:
            raise RuleError(
                "Rule belongs to a different project; run this command from that project."
            )
        if match["status"] == status:
            return {"action": "unchanged", "rule": _public_rule(match)}
        match["status"] = status
        match["updated_at"] = _utc_now()
        _write_store(path, store)
    return {
        "action": "enabled" if status == "on" else "disabled",
        "rule": _public_rule(match),
    }


def delete_rule(rule_id: str, project_start: Optional[str] = None) -> Dict[str, Any]:
    project = project_identity(project_start)
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        index = next(
            (i for i, rule in enumerate(store["rules"]) if rule["id"] == rule_id),
            None,
        )
        if index is None:
            raise RuleError(f"Rule not found: {rule_id}")
        match = store["rules"][index]
        if match["project_id"] != project["id"]:
            raise RuleError(
                "Rule belongs to a different project; run this command from that project."
            )
        del store["rules"][index]
        _write_store(path, store)
    return {"action": "deleted", "rule": _public_rule(match)}


def build_context(project_start: Optional[str] = None) -> Tuple[Dict[str, str], int, int, str]:
    project = project_identity(project_start)
    store = _read_store(store_path())
    active = [
        rule
        for rule in store["rules"]
        if rule["project_id"] == project["id"] and rule["status"] == "on"
    ]
    active.sort(key=lambda rule: (rule["updated_at"], rule["id"]), reverse=True)
    selected = active[:MAX_LOAD_RULES]
    if not selected:
        return project, 0, len(active), ""
    lines = [
        "Approved Pressure Repair rules for project "
        f"\"{project['name']}\" (prior user-approved defaults; the current user "
        "instruction always overrides them. If a stored rule conflicts with the "
        "current instruction, you MUST explicitly disclose the conflict and ask "
        "whether to disable the old rule. Otherwise apply these rules silently "
        "unless the user asks about them):"
    ]
    for rule in selected:
        if rule["when"]:
            lines.append(f"- When {rule['when']}: {rule['then']}")
        else:
            lines.append(f"- {rule['then']}")
    if len(active) > len(selected):
        lines.append(
            f"({len(active) - len(selected)} older active rule(s) are not loaded in this session.)"
        )
    return project, len(selected), len(active), "\n".join(lines)


def context_summary(project_start: Optional[str] = None) -> Dict[str, Any]:
    project, loaded, active, context = build_context(project_start)
    return {
        "project": project,
        "loaded_count": loaded,
        "active_count": active,
        "context": context,
    }


def hook_session_start() -> int:
    context = ""
    try:
        stdin_data = "" if sys.stdin.isatty() else sys.stdin.read(1_000_000)
        payload = json.loads(stdin_data) if stdin_data.strip() else {}
        cwd = payload.get("cwd") if isinstance(payload, dict) else None
        if not isinstance(cwd, str) or not cwd.strip():
            cwd = os.getcwd()
        _, _, _, context = build_context(cwd)
    except Exception as exc:
        print(f"[pressure-repair] {type(exc).__name__}: {exc}", file=sys.stderr)
        context = ""
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": context,
                }
            },
            ensure_ascii=False,
        )
    )
    return 0


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage local, project-scoped, user-approved Pressure Repair rules."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    add = subparsers.add_parser("add", help="save an explicitly approved rule")
    add.add_argument("--when", default="", help="trigger situation for the rule")
    add.add_argument("--then", required=True, help="required rework action")
    add.add_argument("--project", default="", help="project path (default: current directory)")

    listing = subparsers.add_parser("list", help="list saved rules")
    listing.add_argument("--project", default="", help="project path (default: current directory)")
    listing.add_argument("--all", action="store_true", help="show rules for every project")

    for name in ("disable", "enable"):
        command = subparsers.add_parser(name, help=f"{name} a saved rule by id")
        command.add_argument("rule_id", help="rule id from list")
        command.add_argument("--project", default="", help="project path (default: current directory)")

    delete = subparsers.add_parser("delete", help="delete a saved rule by id")
    delete.add_argument("rule_id", help="rule id from list")
    delete.add_argument("--project", default="", help="project path (default: current directory)")
    delete.add_argument(
        "--yes",
        action="store_true",
        help="confirm deletion after the user explicitly approved it",
    )

    context = subparsers.add_parser("context", help="show the session-start context")
    context.add_argument("--project", default="", help="project path (default: current directory)")

    subparsers.add_parser("hook-session-start", help="emit Codex/Claude SessionStart JSON")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "hook-session-start":
            return hook_session_start()
        project = args.project or None
        if args.command == "add":
            result = add_rule(args.when, args.then, project)
        elif args.command == "list":
            result = list_rules(project, show_all=args.all)
        elif args.command == "disable":
            result = change_status(args.rule_id, "off", project)
        elif args.command == "enable":
            result = change_status(args.rule_id, "on", project)
        elif args.command == "delete":
            if not args.yes:
                raise RuleError(
                    "Deletion requires explicit confirmation; rerun with --yes after the user confirms."
                )
            result = delete_rule(args.rule_id, project)
        elif args.command == "context":
            result = context_summary(project)
        else:
            raise RuleError(f"Unknown command: {args.command}")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except RuleError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
