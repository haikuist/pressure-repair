#!/usr/bin/env python3
"""Approved project rework rules for Pressure Repair.

Storage is local, scoped to a project or global, and limited to user-approved
one-line rules.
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
MAX_SUGGESTED_RULES = 5
MAX_RELEVANT_RULES = 3
RELEVANCE_THRESHOLD = 0.12
MAX_WHEN_CHARS = 240
MAX_THEN_CHARS = 500
LOCK_TIMEOUT_SECONDS = 2.0
LOCK_STALE_SECONDS = 30.0
STATUSES = ("on", "off", "suggested", "dismissed")
STATUS_ORDER = {"on": 0, "suggested": 1, "off": 2, "dismissed": 3}
STORE_VERSION = 1
SCOPES = ("project", "global")
DEFAULT_SCOPE = "project"
STRING_RULE_FIELDS = (
    "id", "project_id", "project_name", "when", "then",
    "status", "created_at", "updated_at",
)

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
    r"\d+(?:\.\d+)?%?|(?<![A-Za-z0-9_])(?:once|twice)(?![A-Za-z0-9_])|"
    r"(?<![A-Za-z0-9_])(?:one|two|three|four|five|six|seven|eight|nine|ten)"
    r"(?=\s+(?:times?|attempts?|retries|seconds?|minutes?|hours?|days?|steps?|lines?)(?![A-Za-z0-9_]))|"
    r"(?<!哪|每|这|那|第)[一两二三四五六七八九十](?=次|遍|轮|步|行|秒|分钟|小时|天)"
)
_NEGATIVE_RE = re.compile(
    r"不要|不得|不许|禁止|不能|不准|切勿|避免|无需|不必|别|不|勿|严禁|"
    r"(?<![A-Za-z0-9_])(?:no|not|never|without|avoid|forbid|skip)(?![A-Za-z0-9_])|n['’]t",
    re.IGNORECASE,
)
_DIRECTION_RE = re.compile(
    r"启用|禁用|关闭|开启|允许|拒绝|删除|保留|增加|减少|"
    r"(?<![A-Za-z0-9_])(?:enable|disable|allow|deny|remove|keep|delete|before|after|increase|decrease)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_NAME_RE = re.compile(
    r"[\w.-]+(?:/[\w.-]+)+|[\w-]+\.[a-zA-Z]+|(?<![A-Za-z0-9_])[A-Z][A-Z0-9_]{1,}(?![A-Za-z0-9_])"
)

_REWORK_SIGNAL_RE = re.compile(
    r"还是不对|又不对|又跑偏|跑偏了|又错了|你?改坏了?|又改坏|重做|返工|重来|根本没修|根本没改|"
    r"(?<![A-Za-z0-9_])(?:still wrong|wrong again|try again|do (?:it|that) again|redo|rework|you broke|"
    r"didn't fix|did not fix|not fixed|broken again|fail(?:s|ed)? again)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_RULE_CUE_RE = re.compile(
    r"不要|不能|不准|不许|保留|保持|只修|只改|只调整|必须|应该|以后|下次|别再|不要再|"
    r"别改|别动|别把|别让|别用|别加|别删|避免|"
    r"(?<![A-Za-z0-9_])(?:do not|don't|never|keep|preserve|only|must|should|next time|from now on|avoid|stop)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_META_CLAUSE_RE = re.compile(
    r"^(?:请)?(?:别|不要)?(?:解释|说明|废话|道歉)|^直接给|^直接告诉|^只回复|^不要说太多|"
    r"^(?:no explanation|don't explain|do not explain|just give|reply only|say only)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_REWORK_PREFIX_ZH_RE = re.compile(
    r"^(?:(?:还是不对|又不对|又错了|又跑偏了?|跑偏了?|你?改坏了?|重做|返工|重来)[，,：:\s-]*)"
)
_REWORK_PREFIX_EN_RE = re.compile(
    r"^(?:(?:still wrong|wrong again|try again|do (?:it|that) again|redo|rework|"
    r"you broke it|it broke|broken again|fail(?:s|ed)? again)[\s,:;\-]*)",
    re.IGNORECASE,
)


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


def _normalize_scope(raw: Any) -> str:
    if raw is None:
        return DEFAULT_SCOPE
    if not isinstance(raw, str):
        raise RuleError("scope must be 'project' or 'global'.")
    value = raw.strip().casefold()
    if value not in SCOPES:
        raise RuleError("scope must be 'project' or 'global'.")
    return value


def _rule_scope(rule: Dict[str, Any]) -> str:
    value = rule.get("scope")
    return value if isinstance(value, str) and value in SCOPES else DEFAULT_SCOPE


def _rule_applies_to_project(rule: Dict[str, Any], allowed_project_ids: Any) -> bool:
    return _rule_scope(rule) == "global" or rule.get("project_id") in allowed_project_ids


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


def _same_rule_kind(left: Dict[str, Any], right: Dict[str, Any]) -> bool:
    return (
        _constraint_signature(left.get("when", ""), left.get("then", ""))
        == _constraint_signature(right.get("when", ""), right.get("then", ""))
        and rule_similarity(left, right) >= 0.9
    )


def _chmod_private(path: Path, mode: int) -> None:
    if os.name == "nt":
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _project_root(start: Optional[str] = None) -> Path:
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
    return root


def _project_id_from_canonical(canonical: str) -> str:
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
    return f"proj-{digest}"


def _project_ids_for_root(root: Path) -> List[str]:
    """Return accepted project ids for read matching.

    The first id is the current canonical id (case-folded on Windows and
    macOS). On macOS the pre-casefold id is still accepted so rules written
    before the macOS case-fold fix remain visible after upgrade.
    """
    base = str(root).replace("\\", "/").rstrip("/")
    folded = base.casefold() if (os.name == "nt" or sys.platform == "darwin") else base
    ids = [_project_id_from_canonical(folded)]
    if sys.platform == "darwin" and base != folded:
        legacy = _project_id_from_canonical(base)
        if legacy not in ids:
            ids.append(legacy)
    return ids


class _ProjectId(str):
    """str project id that also carries accepted legacy ids for read matching."""

    aliases: Tuple[str, ...]

    def __new__(cls, value: str, aliases: List[str]) -> "_ProjectId":
        obj = super().__new__(cls, value)
        obj.aliases = tuple(aliases)
        return obj


def project_ids(start: Optional[str] = None) -> List[str]:
    return _project_ids_for_root(_project_root(start))


def project_identity(start: Optional[str] = None) -> Dict[str, str]:
    root = _project_root(start)
    ids = _project_ids_for_root(root)
    return {"id": _ProjectId(ids[0], ids), "name": root.name or "project"}


def _store_location() -> Tuple[Path, str]:
    override = os.environ.get("PRESSURE_REPAIR_RULES_FILE")
    if override and override.strip():
        return Path(override.strip()).expanduser(), "PRESSURE_REPAIR_RULES_FILE"
    # The shared home store is canonical across hosts for all new reads and
    # writes. Host sandbox paths (PLUGIN_DATA, CLAUDE_PLUGIN_DATA, CODEX_HOME)
    # are only detected as legacy sources for one-time migration.
    return Path.home() / ".pressure-repair" / "rules.json", "default"


def _same_path(left: Path, right: Path) -> bool:
    try:
        return left.resolve() == right.resolve()
    except OSError:
        return str(left) == str(right)


def _legacy_store_candidates() -> List[Tuple[Path, str]]:
    """Return old host-sandbox rule stores that may still hold rules."""
    raw: List[Tuple[Path, str]] = []
    for env_key in ("PLUGIN_DATA", "CLAUDE_PLUGIN_DATA"):
        value = os.environ.get(env_key)
        if value and value.strip():
            raw.append((Path(value.strip()).expanduser() / "rules.json", env_key))
    codex_home = os.environ.get("CODEX_HOME")
    if codex_home and codex_home.strip():
        raw.append(
            (
                Path(codex_home.strip()).expanduser() / "pressure-repair" / "rules.json",
                "CODEX_HOME",
            )
        )
    candidates: List[Tuple[Path, str]] = []
    seen = set()
    for path, source in raw:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path.absolute())
        if key in seen:
            continue
        seen.add(key)
        try:
            if path.is_file():
                candidates.append((path, source))
        except OSError:
            continue
    return candidates


def _canonical_digest_value(value: Any) -> Any:
    """Normalize numbers so 2 and 2.0 hash identically (JS JSON semantics)."""
    if isinstance(value, float):
        if value == 0:
            return 0
        if value.is_integer() and abs(value) < 1e21:
            return int(value)
        return value
    if isinstance(value, dict):
        return {key: _canonical_digest_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_canonical_digest_value(item) for item in value]
    return value


def _legacy_store_state(target: Path) -> Dict[str, Any]:
    entries: List[Dict[str, Any]] = []
    valid: List[Tuple[Path, str, Dict[str, Any], str]] = []
    for path, source in _legacy_store_candidates():
        if _same_path(path, target):
            continue
        entry: Dict[str, Any] = {"path": str(path), "source": source}
        try:
            data = _read_store(path)
        except (RuleError, OSError) as exc:
            entry["valid"] = False
            entry["error"] = str(exc)
        else:
            entry["valid"] = True
            digest = hashlib.sha256(
                json.dumps(
                    _canonical_digest_value(data),
                    ensure_ascii=False,
                    sort_keys=True,
                ).encode("utf-8")
            ).hexdigest()
            valid.append((path, source, data, digest))
        entries.append(entry)
    if not entries:
        status = "none"
    elif target.exists():
        status = "home_exists"
    elif not valid:
        status = "invalid"
    elif len({item[3] for item in valid}) > 1:
        status = "conflict"
    else:
        status = "migratable"
    return {"status": status, "entries": entries, "_valid": valid}


def _maybe_migrate_legacy_store(home_path: Path) -> None:
    """Copy one legacy host-sandbox store to the home store exactly once.

    Never overwrites an existing home store and never blocks the caller.
    """
    try:
        if home_path.exists() or not _legacy_store_candidates():
            return
        with _store_lock(home_path):
            if home_path.exists():
                return
            state = _legacy_store_state(home_path)
            if state["status"] != "migratable":
                return
            data = state["_valid"][0][2]
            _write_store(home_path, data)
            for legacy_path, _, _, _ in state["_valid"]:
                try:
                    legacy_path.replace(
                        legacy_path.with_name(legacy_path.name + ".migrated")
                    )
                except OSError:
                    pass
    except Exception:
        # Migration is best-effort and must never break a hook or command.
        return


def store_path() -> Path:
    path, source = _store_location()
    if source == "default":
        _maybe_migrate_legacy_store(path)
    return path


def _reject_json_constant(value: str) -> Any:
    raise RuleError(f"Rule store contains unsupported JSON constant: {value}")


def _read_store(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {"version": STORE_VERSION, "rules": []}
    try:
        data = json.loads(
            path.read_text(encoding="utf-8-sig"),
            parse_constant=_reject_json_constant,
        )
    except (OSError, ValueError) as exc:
        raise RuleError(f"Cannot read rule store: {exc}") from exc
    if not isinstance(data, dict):
        raise RuleError("Rule store has an invalid shape; refusing to modify it.")
    if "version" in data:
        version = data["version"]
        if (
            isinstance(version, int)
            and not isinstance(version, bool)
            and version > STORE_VERSION
        ):
            raise RuleError(
                f"Rule store version {version} is newer than supported version "
                f"{STORE_VERSION}; refusing to read or modify it. The store was not modified."
            )
        if isinstance(version, bool) or not isinstance(version, int) or version != STORE_VERSION:
            raise RuleError(
                f"Unsupported rule store version {version!r}; this build supports "
                f"version {STORE_VERSION}. The store was not modified."
            )
    if not isinstance(data.get("rules"), list):
        raise RuleError("Rule store has an invalid shape; refusing to modify it.")
    for item in data["rules"]:
        if not isinstance(item, dict) or any(key not in item for key in STRING_RULE_FIELDS):
            raise RuleError("Rule store contains an invalid rule record.")
        if any(not isinstance(item[key], str) for key in STRING_RULE_FIELDS):
            raise RuleError("Rule store contains an invalid rule record.")
        if item["status"] not in STATUSES:
            raise RuleError(f"Rule store contains unsupported status: {item['status']}")
        if "scope" in item and (
            not isinstance(item["scope"], str) or item["scope"] not in SCOPES
        ):
            raise RuleError(
                "Rule store contains unsupported scope: "
                f"{json.dumps(_canonical_digest_value(item['scope']), ensure_ascii=False)}"
            )
    store = dict(data)
    store["version"] = STORE_VERSION
    return store


def _replace_with_retry(source: Path, target: Path) -> None:
    """os.replace with a short Windows retry for transient sharing violations."""
    attempts = 5 if os.name == "nt" else 1
    for attempt in range(attempts):
        try:
            os.replace(str(source), str(target))
            return
        except PermissionError:
            if attempt + 1 >= attempts:
                raise
            time.sleep(0.05 * (attempt + 1))


def _fsync_directory(directory: Path) -> None:
    """Best-effort fsync of a POSIX parent directory after rename."""
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(str(directory), flags)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _write_store(path: Path, data: Dict[str, Any]) -> None:
    if path.exists():
        # Re-check just before replacing: never overwrite a malformed store or
        # one written by an unsupported newer version.
        _read_store(path)
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise RuleError("Refusing to write an invalid rule store.")
    version = data.get("version", STORE_VERSION)
    if isinstance(version, bool) or not isinstance(version, int) or version != STORE_VERSION:
        raise RuleError(
            f"Unsupported rule store version {version!r}; refusing to write it."
        )
    payload_data = dict(data)
    payload_data["version"] = STORE_VERSION
    path.parent.mkdir(parents=True, exist_ok=True)
    _chmod_private(path.parent, 0o700)
    payload = json.dumps(payload_data, ensure_ascii=False, indent=2) + "\n"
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
        _replace_with_retry(tmp_path, path)
        _fsync_directory(path.parent)
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _reclaim_stale_lock(lock_path: Path, observed_owner: str) -> bool:
    """Remove an observed stale lock once, guarded by a reclaim mutex."""
    reclaim_path = Path(f"{lock_path}.reclaim")
    token = f"{os.getpid()}:{time.time_ns()}"
    try:
        rfd = os.open(
            str(reclaim_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
        )
    except FileExistsError:
        try:
            first_stat = reclaim_path.stat()
            first_owner = reclaim_path.read_text(encoding="utf-8").strip()
            if time.time() - first_stat.st_mtime > LOCK_STALE_SECONDS:
                second_stat = reclaim_path.stat()
                second_owner = reclaim_path.read_text(encoding="utf-8").strip()
                if (
                    second_owner == first_owner
                    and time.time() - second_stat.st_mtime > LOCK_STALE_SECONDS
                ):
                    reclaim_path.unlink()
        except OSError:
            pass
        return False
    except OSError:
        return False
    removed = False
    token_written = False
    try:
        try:
            payload = (token + "\n").encode("utf-8")
            written = os.write(rfd, payload)
            if written != len(payload):
                return False
            os.fsync(rfd)
            token_written = True
        except OSError:
            return False
        try:
            current_owner = lock_path.read_text(encoding="utf-8").strip()
            age = time.time() - lock_path.stat().st_mtime
        except OSError:
            return False
        if age > LOCK_STALE_SECONDS and current_owner == observed_owner:
            try:
                lock_path.unlink()
                removed = True
            except FileNotFoundError:
                pass
            except OSError:
                pass
    finally:
        try:
            os.close(rfd)
        except OSError:
            pass
        if token_written:
            try:
                owner = reclaim_path.read_text(encoding="utf-8").strip()
                if owner == token:
                    reclaim_path.unlink()
            except OSError:
                pass
    return removed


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
        except FileExistsError:
            try:
                observed_owner = lock_path.read_text(encoding="utf-8").strip()
                age = time.time() - lock_path.stat().st_mtime
            except FileNotFoundError:
                if time.monotonic() >= deadline:
                    raise RuleError("Rule store is busy; try again.")
                time.sleep(0.05)
                continue
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuleError("Rule store is busy; try again.")
                time.sleep(0.05)
                continue
            if age > LOCK_STALE_SECONDS:
                if _reclaim_stale_lock(lock_path, observed_owner):
                    continue
            if time.monotonic() >= deadline:
                raise RuleError("Rule store is busy; try again.")
            time.sleep(0.05)
            continue
        payload = (token + "\n").encode("utf-8")
        try:
            written = os.write(fd, payload)
            if written != len(payload):
                raise OSError("Short write while creating rule store lock.")
            os.fsync(fd)
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            fd = None
            try:
                lock_path.unlink()
            except OSError:
                pass
            raise
        try:
            os.close(fd)
        except OSError:
            fd = None
            try:
                lock_path.unlink()
            except OSError:
                pass
            raise
        fd = None
        break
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


@contextlib.contextmanager
def file_lock(path: Path) -> Iterator[None]:
    with _store_lock(Path(path)):
        yield


def _rule_id(project_id: str, when: str, then: str) -> str:
    payload = "\n".join((project_id, when.casefold(), then.casefold()))
    return "rule-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _seen_count(value: Any) -> int:
    if value is None or isinstance(value, bool):
        return 1
    try:
        count = int(value)
    except (TypeError, ValueError, OverflowError):
        return 1
    return count if count >= 1 else 1


def _public_rule(rule: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": rule["id"],
        "project_id": rule["project_id"],
        "project_name": rule["project_name"],
        "when": rule["when"],
        "then": rule["then"],
        "status": rule["status"],
        "scope": _rule_scope(rule),
        "created_at": rule["created_at"],
        "updated_at": rule["updated_at"],
        "origin": rule.get("origin", "user"),
        "seen_count": _seen_count(rule.get("seen_count")),
    }


def add_rule(
    when_raw: str,
    then_raw: str,
    project_start: Optional[str] = None,
    scope: Optional[str] = None,
) -> Dict[str, Any]:
    when = _clean_field(when_raw, field="when", max_length=MAX_WHEN_CHARS, required=False)
    then = _clean_field(then_raw, field="then", max_length=MAX_THEN_CHARS, required=True)
    requested_scope = None if scope is None else _normalize_scope(scope)
    new_scope = requested_scope or DEFAULT_SCOPE
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        for existing in store["rules"]:
            if not _rule_applies_to_project(existing, allowed_project_ids):
                continue
            same_text = (
                existing["when"].casefold() == when.casefold()
                and existing["then"].casefold() == then.casefold()
            )
            if same_text or _same_rule_kind(existing, {"when": when, "then": then}):
                if existing["status"] == "suggested":
                    existing["status"] = "on"
                    existing["scope"] = (
                        requested_scope
                        if requested_scope is not None
                        else _rule_scope(existing)
                    )
                    existing["updated_at"] = _utc_now()
                    _write_store(path, store)
                    return {
                        "action": "approved",
                        "rule": _public_rule(existing),
                    }
                if (
                    requested_scope is not None
                    and requested_scope != _rule_scope(existing)
                ):
                    existing["scope"] = requested_scope
                    existing["updated_at"] = _utc_now()
                    _write_store(path, store)
                    return {"action": "updated", "rule": _public_rule(existing)}
                result: Dict[str, Any] = {
                    "action": "unchanged",
                    "reason": "matching rule already exists",
                    "rule": _public_rule(existing),
                }
                if existing["status"] in ("off", "dismissed"):
                    action = "enable" if existing["status"] == "off" else "approve"
                    result["hint"] = (
                        f"Matching rule is {existing['status']}; use "
                        f"{action} {existing['id']} to reactivate it."
                    )
                return result
        now = _utc_now()
        rule = {
            "id": _rule_id(project["id"], when, then),
            "project_id": project["id"],
            "project_name": project["name"],
            "when": when,
            "then": then,
            "status": "on",
            "scope": new_scope,
            "created_at": now,
            "updated_at": now,
            "origin": "user",
            "seen_count": 1,
        }
        store["rules"].append(rule)
        _write_store(path, store)
    return {"action": "added", "rule": _public_rule(rule)}


def list_rules(project_start: Optional[str] = None, show_all: bool = False) -> Dict[str, Any]:
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    store = _read_store(store_path())
    rules = store["rules"] if show_all else [
        rule
        for rule in store["rules"]
        if _rule_applies_to_project(rule, allowed_project_ids)
    ]
    rules = sorted(rules, key=lambda rule: rule["id"])
    rules = sorted(rules, key=lambda rule: rule["updated_at"], reverse=True)
    rules = sorted(rules, key=lambda rule: STATUS_ORDER.get(rule["status"], 99))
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
    allowed_project_ids = set(project_ids(project_start))
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        match = next((rule for rule in store["rules"] if rule["id"] == rule_id), None)
        if match is None:
            raise RuleError(f"Rule not found: {rule_id}")
        if not _rule_applies_to_project(match, allowed_project_ids):
            raise RuleError(
                "Rule belongs to a different project; run this command from that project."
            )
        if match["status"] in ("suggested", "dismissed"):
            raise RuleError(
                "Candidate rules use approve or dismiss; enable/disable applies only to approved rules."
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
    allowed_project_ids = set(project_ids(project_start))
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
        if not _rule_applies_to_project(match, allowed_project_ids):
            raise RuleError(
                "Rule belongs to a different project; run this command from that project."
            )
        del store["rules"][index]
        _write_store(path, store)
    return {"action": "deleted", "rule": _public_rule(match)}


def approve_rule(
    rule_id: str,
    project_start: Optional[str] = None,
    scope: Optional[str] = None,
) -> Dict[str, Any]:
    requested_scope = None if scope is None else _normalize_scope(scope)
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        match = next((rule for rule in store["rules"] if rule["id"] == rule_id), None)
        if match is None:
            raise RuleError(f"Rule not found: {rule_id}")
        if match["project_id"] not in allowed_project_ids:
            raise RuleError(
                "Rule belongs to a different project; run this command from that project."
            )
        if match["status"] == "on":
            if requested_scope is None or requested_scope == _rule_scope(match):
                return {"action": "unchanged", "rule": _public_rule(match)}
            match["scope"] = requested_scope
            match["updated_at"] = _utc_now()
            _write_store(path, store)
            return {"action": "approved", "rule": _public_rule(match)}
        match["status"] = "on"
        match["scope"] = (
            requested_scope if requested_scope is not None else _rule_scope(match)
        )
        match["updated_at"] = _utc_now()
        _write_store(path, store)
    return {"action": "approved", "rule": _public_rule(match)}


def dismiss_rule(rule_id: str, project_start: Optional[str] = None) -> Dict[str, Any]:
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        match = next((rule for rule in store["rules"] if rule["id"] == rule_id), None)
        if match is None:
            raise RuleError(f"Rule not found: {rule_id}")
        if not _rule_applies_to_project(match, allowed_project_ids):
            raise RuleError(
                "Rule belongs to a different project; run this command from that project."
            )
        if match["status"] == "dismissed":
            return {"action": "unchanged", "rule": _public_rule(match)}
        if match["status"] != "suggested":
            raise RuleError(
                "Only suggested candidate rules can be dismissed; use disable or delete for approved rules."
            )
        match["status"] = "dismissed"
        match["updated_at"] = _utc_now()
        _write_store(path, store)
    return {"action": "dismissed", "rule": _public_rule(match)}


def _split_prompt_clauses(prompt: str) -> List[str]:
    normalized = _normalize_text(prompt)
    clauses: List[str] = []
    for chunk in re.split(r"[。！？!?；;\n]+|(?<!\d)\.(?!\d)", normalized):
        for piece in re.split(r"[，,]+", chunk):
            piece = piece.strip(" \t\r\n：:-\"'“”‘’")
            if piece:
                clauses.append(piece)
    return clauses


def _strip_rework_prefix(clause: str) -> str:
    clause = clause.strip(" \t\r\n：:-\"'“”‘’")
    previous = None
    while clause and clause != previous:
        previous = clause
        clause = _REWORK_PREFIX_ZH_RE.sub("", clause, count=1).strip(" \t\r\n：:-\"'“”‘’")
        clause = _REWORK_PREFIX_EN_RE.sub("", clause, count=1).strip(" \t\r\n：:-\"'“”‘’")
    return clause


def extract_candidate_rule(prompt: str) -> str:
    normalized = _normalize_text(prompt)
    if not normalized or not _REWORK_SIGNAL_RE.search(normalized):
        return ""
    selected: List[str] = []
    seen = set()
    for clause in _split_prompt_clauses(prompt):
        clause = _strip_rework_prefix(clause)
        if not clause or _META_CLAUSE_RE.search(clause):
            continue
        if not _RULE_CUE_RE.search(clause):
            continue
        key = clause.casefold()
        if key in seen:
            continue
        seen.add(key)
        selected.append(clause)
        if len(selected) >= 3:
            break
    if not selected:
        return ""
    separator = "；" if any(_CJK_RUN_RE.search(clause) for clause in selected) else ". "
    candidate = ""
    for clause in selected:
        trial = f"{candidate}{separator if candidate else ''}{clause}"
        if len(trial) > MAX_THEN_CHARS:
            break
        candidate = trial
    return candidate or selected[0][:MAX_THEN_CHARS].rstrip()


def suggest_candidate(then_raw: str, project_start: Optional[str] = None) -> Dict[str, Any]:
    then = _clean_field(then_raw, field="then", max_length=MAX_THEN_CHARS, required=True)
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        candidate_shape = {"when": "", "then": then}
        for existing in store["rules"]:
            if not _rule_applies_to_project(existing, allowed_project_ids):
                continue
            if not _same_rule_kind(existing, candidate_shape):
                continue
            if existing["status"] == "suggested":
                existing["seen_count"] = _seen_count(existing.get("seen_count")) + 1
                existing["updated_at"] = _utc_now()
                _write_store(path, store)
                return {"action": "updated", "rule": _public_rule(existing)}
            if existing["status"] == "dismissed":
                return {"action": "suppressed", "reason": "matching rule was dismissed", "rule": _public_rule(existing)}
            return {"action": "existing", "rule": _public_rule(existing)}
        suggested_count = sum(
            1
            for rule in store["rules"]
            if _rule_applies_to_project(rule, allowed_project_ids)
            and rule["status"] == "suggested"
        )
        if suggested_count >= MAX_SUGGESTED_RULES:
            return {"action": "capped", "reason": "suggested rule limit reached", "rule": None}
        now = _utc_now()
        rule = {
            "id": _rule_id(project["id"], "", then),
            "project_id": project["id"],
            "project_name": project["name"],
            "when": "",
            "then": then,
            "status": "suggested",
            "scope": DEFAULT_SCOPE,
            "created_at": now,
            "updated_at": now,
            "origin": "hook-candidate",
            "seen_count": 1,
        }
        store["rules"].append(rule)
        _write_store(path, store)
    return {"action": "created", "rule": _public_rule(rule)}


def _format_rule(rule: Dict[str, Any]) -> str:
    when = str(rule.get("when", "")).strip()
    then = str(rule.get("then", "")).strip()
    return f"When {when}: {then}" if when else then


def find_relevant_rules(
    project_id: str,
    prompt: str,
    limit: int = MAX_RELEVANT_RULES,
    allowed_project_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    accepted = set(allowed_project_ids or ())
    accepted.add(project_id)
    accepted.update(getattr(project_id, "aliases", ()))
    store = _read_store(store_path())
    scored: List[Tuple[float, Dict[str, Any]]] = []
    prompt_features = _feature_weights(prompt)
    for rule in store["rules"]:
        if rule["status"] != "on":
            continue
        if _rule_scope(rule) != "global" and rule["project_id"] not in accepted:
            continue
        score = _weighted_similarity(_feature_weights(_format_rule(rule)), prompt_features)
        if score >= RELEVANCE_THRESHOLD:
            scored.append((score, rule))
    scored.sort(key=lambda item: (item[0], item[1]["updated_at"], item[1]["id"]), reverse=True)
    return [_public_rule(rule) for _, rule in scored[:limit]]


def _read_hook_payload() -> Dict[str, Any]:
    stdin_data = "" if sys.stdin.isatty() else sys.stdin.read(1_000_000)
    if not stdin_data.strip():
        return {}
    try:
        payload = json.loads(stdin_data)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _hook_prompt(payload: Dict[str, Any]) -> str:
    for key in ("prompt", "user_prompt", "message"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def build_context(project_start: Optional[str] = None) -> Tuple[Dict[str, str], int, int, str]:
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    store = _read_store(store_path())
    active = [
        rule
        for rule in store["rules"]
        if rule["status"] == "on"
        and _rule_applies_to_project(rule, allowed_project_ids)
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


def _count_rules(rules: List[Dict[str, Any]]) -> Dict[str, int]:
    counts = {status: 0 for status in STATUSES}
    for rule in rules:
        counts[rule["status"]] += 1
    return counts


def _session_start_summary(active_count: int) -> Dict[str, int]:
    loaded = min(active_count, MAX_LOAD_RULES)
    return {
        "loaded_count": loaded,
        "active_count": active_count,
        "not_loaded_count": active_count - loaded,
    }


def status_summary(project_start: Optional[str] = None) -> Dict[str, Any]:
    root = _project_root(project_start)
    project = project_identity(str(root))
    path, source = _store_location()
    store = _read_store(path)
    legacy_entries: List[Dict[str, Any]] = []
    if source == "default":
        legacy_entries = [
            {
                "path": entry["path"],
                "source": entry["source"],
                "valid": bool(entry.get("valid")),
            }
            for entry in _legacy_store_state(path)["entries"]
        ]
    allowed_project_ids = set(_project_ids_for_root(root))
    project_rules = [
        rule
        for rule in store["rules"]
        if _rule_applies_to_project(rule, allowed_project_ids)
    ]
    counts = _count_rules(project_rules)
    return {
        "project": {
            "id": project["id"],
            "name": project["name"],
            "path": str(root),
        },
        "store": {
            "path": str(path),
            "source": source,
            "exists": path.exists(),
            "legacy": legacy_entries,
        },
        "counts": counts,
        "total": len(project_rules),
        "session_start": _session_start_summary(counts["on"]),
    }


def _directory_writable(directory: Path) -> bool:
    """Probe real write access with a temporary file (os.access is weak on Windows)."""
    probe: Optional[Path] = None
    try:
        fd, name = tempfile.mkstemp(
            prefix=".pressure-repair-write-test.", dir=str(directory)
        )
        probe = Path(name)
        os.close(fd)
        return True
    except OSError:
        return False
    finally:
        if probe is not None:
            try:
                probe.unlink()
            except OSError:
                pass


def doctor_report(project_start: Optional[str] = None) -> Dict[str, Any]:
    root = _project_root(project_start)
    project = project_identity(str(root))
    path, source = _store_location()
    checks: List[Dict[str, str]] = []

    def add_check(name: str, status: str, detail: str) -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    add_check(
        "python_runtime",
        "pass",
        f"Python {sys.version.split()[0]} at {sys.executable}",
    )
    if root.exists():
        add_check("project_path", "pass", f"Project root: {root}")
    else:
        add_check("project_path", "fail", f"Project path does not exist: {root}")

    store_exists = path.exists()
    store_valid = False
    raw_loaded = False
    raw_has_version = False
    store_version: Any = None
    store_error = ""
    counts = {status: 0 for status in STATUSES}

    if store_exists:
        try:
            raw = json.loads(
                path.read_text(encoding="utf-8-sig"),
                parse_constant=_reject_json_constant,
            )
            if isinstance(raw, dict):
                raw_loaded = True
                raw_has_version = "version" in raw
                store_version = raw.get("version")
        except (OSError, ValueError, RuleError):
            raw_loaded = False
            raw_has_version = False
            store_version = None
    version_is_supported = (
        isinstance(store_version, int)
        and not isinstance(store_version, bool)
        and store_version == STORE_VERSION
    )

    try:
        store = _read_store(path)
        store_valid = True
    except (RuleError, OSError, ValueError) as exc:
        store = None
        store_error = str(exc)

    if store_valid:
        allowed_project_ids = set(_project_ids_for_root(root))
        project_rules = [
            rule
            for rule in store["rules"]
            if _rule_applies_to_project(rule, allowed_project_ids)
        ]
        counts = _count_rules(project_rules)
        if store_exists:
            add_check("rule_store", "pass", f"Readable: {path} ({source}).")
            if version_is_supported:
                add_check("rule_store_version", "pass", "Schema version 1.")
            elif not raw_has_version:
                add_check(
                    "rule_store_version",
                    "warn",
                    "No explicit version field; version 1 is assumed.",
                )
            else:
                rendered = str(store_version)
                if len(rendered) > 40:
                    rendered = rendered[:40] + "..."
                add_check(
                    "rule_store_version",
                    "fail",
                    f"Unsupported schema version {rendered!r}; doctor did not modify the store.",
                )
        else:
            add_check(
                "rule_store",
                "pass",
                f"No store yet; the first approved rule will create {path} ({source}).",
            )
            add_check(
                "rule_store_version",
                "pass",
                "Not created yet; new stores use schema version 1.",
            )
    else:
        add_check("rule_store", "fail", store_error)
        if store_exists:
            if raw_loaded and version_is_supported:
                add_check("rule_store_version", "pass", "Schema version 1.")
            elif raw_loaded and not raw_has_version:
                add_check(
                    "rule_store_version",
                    "warn",
                    "No explicit version field; version 1 is assumed.",
                )
            elif raw_loaded:
                rendered = str(store_version)
                if len(rendered) > 40:
                    rendered = rendered[:40] + "..."
                add_check(
                    "rule_store_version",
                    "fail",
                    f"Unsupported schema version {rendered!r}; doctor did not modify the store.",
                )
            else:
                add_check(
                    "rule_store_version",
                    "fail",
                    "Could not determine a supported schema version; doctor did not modify the store.",
                )
        else:
            add_check(
                "rule_store_version",
                "fail",
                "Rule store could not be read; doctor did not modify the store.",
            )
        add_check(
            "rule_store_write",
            "fail",
            "Write access was not tested because the rule store could not be read.",
        )

    if store_valid:
        parent = path.parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        if _directory_writable(parent):
            add_check("rule_store_write", "pass", f"Writable location: {parent}")
        else:
            add_check(
                "rule_store_write",
                "warn",
                f"Could not confirm write access for {parent}",
            )

    if source == "default":
        legacy_state = _legacy_store_state(path)
        legacy_status = legacy_state["status"]
        if legacy_status != "none":
            paths_text = ", ".join(
                f"{entry['path']} ({entry['source']})"
                for entry in legacy_state["entries"]
            )
            if legacy_status == "migratable":
                add_check(
                    "legacy_rule_store",
                    "warn",
                    f"Legacy rule store found at {paths_text}; it will be copied once "
                    f"to {path} on the next rule operation.",
                )
            elif legacy_status == "home_exists":
                add_check(
                    "legacy_rule_store",
                    "warn",
                    f"Legacy rule store found at {paths_text}; the home store at {path} "
                    "already exists and was not overwritten.",
                )
            elif legacy_status == "conflict":
                add_check(
                    "legacy_rule_store",
                    "warn",
                    f"Multiple legacy rule stores differ ({paths_text}); none was copied "
                    "automatically. Merge them or set PRESSURE_REPAIR_RULES_FILE explicitly.",
                )
            else:
                errors_text = "; ".join(
                    f"{entry['path']}: {entry.get('error', 'unreadable')}"
                    for entry in legacy_state["entries"]
                    if not entry.get("valid")
                )
                add_check(
                    "legacy_rule_store",
                    "warn",
                    f"Legacy rule store found but not migrated: {errors_text}",
                )

    host_roots = [
        key
        for key in ("PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT", "CODEBUDDY_PLUGIN_ROOT")
        if os.environ.get(key)
    ]
    if host_roots:
        add_check(
            "hook_environment",
            "pass",
            f"Host plugin environment detected ({', '.join(host_roots)}).",
        )
    else:
        add_check(
            "hook_environment",
            "warn",
            "No host plugin root variable detected; start a new host session to verify automatic hook execution.",
        )

    if store_valid:
        session_start = _session_start_summary(counts["on"])
        if counts["on"]:
            add_check(
                "session_start_context",
                "pass",
                (
                    f"{session_start['loaded_count']} of {counts['on']} active rule(s) "
                    "will be injected for this project."
                ),
            )
        else:
            add_check(
                "session_start_context",
                "pass",
                (
                    "No active approved rules for this project yet; session-start "
                    "injection will be empty until one is approved."
                ),
            )
    else:
        session_start = _session_start_summary(0)
        add_check(
            "session_start_context",
            "fail",
            "Session-start context is unavailable because the rule store could not be read.",
        )

    summary = {
        status: sum(1 for check in checks if check["status"] == status)
        for status in ("pass", "warn", "fail")
    }
    return {
        "ok": summary["fail"] == 0,
        "python": {
            "version": sys.version.split()[0],
            "executable": sys.executable,
        },
        "project": {
            "id": project["id"],
            "name": project["name"],
            "path": str(root),
            "exists": root.exists(),
        },
        "store": {
            "path": str(path),
            "source": source,
            "exists": store_exists,
            "version": store_version
            if store_valid or (store_exists and raw_loaded and version_is_supported)
            else None,
        },
        "counts": counts,
        "total": sum(counts.values()),
        "session_start": session_start,
        "checks": checks,
        "summary": summary,
    }


def hook_session_start() -> int:
    context = ""
    try:
        payload = _read_hook_payload()
        cwd = payload.get("cwd")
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


def prompt_hook_context(prompt: str, project_start: Optional[str] = None) -> str:
    normalized = _normalize_text(prompt)
    if not normalized or not _REWORK_SIGNAL_RE.search(normalized):
        return ""
    cwd = project_start or os.getcwd()
    project = project_identity(cwd)
    candidate = None
    candidate_capped = False
    candidate_text = extract_candidate_rule(prompt)
    if candidate_text:
        outcome = suggest_candidate(candidate_text, cwd)
        if outcome["action"] in ("created", "updated"):
            candidate = outcome["rule"]
        elif outcome["action"] == "capped":
            candidate_capped = True
    relevant = find_relevant_rules(
        project["id"], prompt, allowed_project_ids=project_ids(cwd)
    )
    if not candidate and not relevant and not candidate_capped:
        return ""
    lines = [
        f'Pressure Repair rework prompt detected for project "{project["name"]}". '
        "The current user instruction always overrides stored rules."
    ]
    if relevant:
        lines.append("Relevant approved project rules:")
        for rule in relevant:
            lines.append(f"- {_format_rule(rule)}")
        lines.append(
            "If a stored rule conflicts with the current user instruction, you MUST explicitly "
            "disclose the conflict and ask whether to disable the old rule."
        )
    if candidate is not None:
        lines.append("Candidate rule for user approval (status: suggested; NOT active):")
        lines.append(f"- {_format_rule(candidate)} [id: {candidate['id']}]")
        lines.append(
            "Do not treat this candidate as active or interrupt the current repair for it. "
            "After completing the repair, ask once whether the user wants to approve or dismiss it; "
            "if the wording needs changes, ask for the corrected wording before saving it."
        )
    if candidate_capped:
        lines.append(
            f"Candidate rule queue is full ({MAX_SUGGESTED_RULES}/{MAX_SUGGESTED_RULES}). "
            "Tell the user to approve or dismiss existing candidates before saving new ones."
        )
    return "\n".join(lines)


def hook_user_prompt() -> int:
    try:
        payload = _read_hook_payload()
        prompt = _hook_prompt(payload)
        if not prompt:
            return 0
        cwd = payload.get("cwd")
        if not isinstance(cwd, str) or not cwd.strip():
            cwd = os.getcwd()
        context = prompt_hook_context(prompt, cwd)
        if not context:
            return 0
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "UserPromptSubmit",
                        "additionalContext": context,
                    }
                },
                ensure_ascii=False,
            )
        )
    except Exception as exc:
        print(f"[pressure-repair] {type(exc).__name__}: {exc}", file=sys.stderr)
    return 0


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError, ValueError):
        pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage local, project/global-scoped, user-approved Pressure Repair rules."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    add = subparsers.add_parser("add", help="save an explicitly approved rule")
    add.add_argument("--when", default="", help="trigger situation for the rule")
    add.add_argument("--then", required=True, help="required rework action")
    add.add_argument(
        "--scope",
        choices=SCOPES,
        default=None,
        help="rule scope: project (default) or global",
    )
    add.add_argument(
        "--global",
        dest="scope",
        action="store_const",
        const="global",
        help="shorthand for --scope global",
    )
    add.add_argument("--project", default="", help="project path (default: current directory)")

    listing = subparsers.add_parser("list", help="list saved rules")
    listing.add_argument("--project", default="", help="project path (default: current directory)")
    listing.add_argument("--all", action="store_true", help="show rules for every project")

    for name in ("disable", "enable"):
        command = subparsers.add_parser(name, help=f"{name} a saved rule by id")
        command.add_argument("rule_id", help="rule id from list")
        command.add_argument("--project", default="", help="project path (default: current directory)")

    for name in ("approve", "dismiss"):
        command = subparsers.add_parser(name, help=f"{name} a suggested rule by id")
        command.add_argument("rule_id", help="rule id from list")
        if name == "approve":
            command.add_argument(
                "--scope",
                choices=SCOPES,
                default=None,
                help="scope after approval: project (default) or global",
            )
            command.add_argument(
                "--global",
                dest="scope",
                action="store_const",
                const="global",
                help="shorthand for --scope global",
            )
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

    status = subparsers.add_parser(
        "status",
        help="show current project and rule-store summary",
    )
    status.add_argument("--project", default="", help="project path (default: current directory)")

    doctor = subparsers.add_parser(
        "doctor",
        help="check Python, project path, rule store, and hook environment",
    )
    doctor.add_argument("--project", default="", help="project path (default: current directory)")

    subparsers.add_parser("hook-session-start", help="emit Codex/Claude SessionStart JSON")
    subparsers.add_parser("hook-user-prompt", help="detect rework signals and emit prompt context")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "hook-session-start":
            return hook_session_start()
        if args.command == "hook-user-prompt":
            return hook_user_prompt()
        project = args.project or None
        if args.command == "add":
            result = add_rule(args.when, args.then, project, scope=args.scope)
        elif args.command == "list":
            result = list_rules(project, show_all=args.all)
        elif args.command == "disable":
            result = change_status(args.rule_id, "off", project)
        elif args.command == "enable":
            result = change_status(args.rule_id, "on", project)
        elif args.command == "approve":
            result = approve_rule(args.rule_id, project, scope=args.scope)
        elif args.command == "dismiss":
            result = dismiss_rule(args.rule_id, project)
        elif args.command == "delete":
            if not args.yes:
                raise RuleError(
                    "Deletion requires explicit confirmation; rerun with --yes after the user confirms."
                )
            result = delete_rule(args.rule_id, project)
        elif args.command == "context":
            result = context_summary(project)
        elif args.command == "status":
            result = status_summary(project)
        elif args.command == "doctor":
            result = doctor_report(project)
        else:
            raise RuleError(f"Unknown command: {args.command}")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.command == "doctor" and not result["ok"]:
            return 1
        return 0
    except RuleError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    except OSError as exc:
        print(
            json.dumps(
                {"error": f"Rule store operation failed: {exc}"},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
