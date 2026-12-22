#!/usr/bin/env python3
"""Lightweight release validation for Pressure Repair.

Checks JSON manifests, version consistency, README local links, and that the
four distributed copies of the rule helper stay identical. Uses only the
Python standard library so it can run directly in CI on any platform.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import unquote


REPO_ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".pytest_cache", "__pycache__", "node_modules", "dist"}
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
RULE_HELPER_PATHS = (
    "skills/pressure-repair/scripts/repair_rules.py",
    "adapters/workbuddy/skills/pressure-repair/scripts/repair_rules.py",
    "adapters/antigravity/skills/pressure-repair/scripts/repair_rules.py",
    "adapters/dsh/skill/pressure-repair/scripts/repair_rules.py",
)
SKILL_PATHS = (
    "skills/pressure-repair/SKILL.md",
    "adapters/antigravity/skills/pressure-repair/SKILL.md",
    "adapters/dsh/skill/pressure-repair/SKILL.md",
    "adapters/workbuddy/skills/pressure-repair/SKILL.md",
)
PLUGIN_MANIFESTS = (
    (".codex-plugin/plugin.json", "."),
    (".claude-plugin/plugin.json", "."),
    ("adapters/dsh/package.json", "adapters/dsh"),
    ("adapters/antigravity/plugin.json", "adapters/antigravity"),
    ("adapters/workbuddy/.codebuddy-plugin/plugin.json", "adapters/workbuddy"),
)
CORE_VERSION_MANIFESTS = (
    ".claude-plugin/plugin.json",
    ".codex-plugin/plugin.json",
)
ADAPTER_VERSION_MANIFESTS = (
    "adapters/dsh/package.json",
    "adapters/antigravity/plugin.json",
    "adapters/workbuddy/.codebuddy-plugin/plugin.json",
)
HOOK_PATH_CHECKS = (
    (
        "hooks/hooks.json", ".", "skills/pressure-repair/scripts/repair_rules.py",
        "skills/pressure-repair/scripts/repair_rules.py",
    ),
    (
        "hooks/codex-hooks.json", ".", "skills/pressure-repair/scripts/repair_rules.py",
        "skills/pressure-repair/scripts/repair_rules.py",
    ),
    (
        "adapters/workbuddy/hooks/hooks.json", "adapters/workbuddy",
        "hooks/pr_hook.py", "hooks/pr_hook.py",
    ),
    (
        "adapters/antigravity/hooks.json", "adapters/antigravity",
        "pr_hook.py", "hooks/pr_hook.py",
    ),
)


def _relative(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path)


def check_json_files(root: Path) -> tuple[int, List[str]]:
    errors: List[str] = []
    count = 0
    for path in sorted(root.rglob("*.json")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        count += 1
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"json: {_relative(path, root)}: {exc}")
    return count, errors


def _manifest_version(root: Path, rel: str, errors: List[str]) -> str | None:
    path = root / rel
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"version: {rel}: {exc}")
        return None
    version = data.get("version") if isinstance(data, dict) else None
    if not isinstance(version, str) or not VERSION_RE.match(version):
        errors.append(f"version: {rel}: invalid or missing version {version!r}")
        return None
    return version


def _current_version(root: Path) -> tuple[str | None, List[str]]:
    errors: List[str] = []
    core: Dict[str, str] = {}
    for rel in CORE_VERSION_MANIFESTS:
        version = _manifest_version(root, rel, errors)
        if version is not None:
            core[rel] = version
    if len(set(core.values())) > 1:
        rendered = ", ".join(f"{rel}={version}" for rel, version in core.items())
        errors.append(f"version: plugin manifests disagree ({rendered})")
        return None, errors
    adapters: Dict[str, str] = {}
    for rel in ADAPTER_VERSION_MANIFESTS:
        version = _manifest_version(root, rel, errors)
        if version is not None:
            adapters[rel] = version
    if len(set(adapters.values())) > 1:
        rendered = ", ".join(f"{rel}={version}" for rel, version in adapters.items())
        errors.append(f"version: adapter manifests disagree ({rendered})")
    if len(core) != len(CORE_VERSION_MANIFESTS) or len(adapters) != len(
        ADAPTER_VERSION_MANIFESTS
    ):
        return None, errors
    return next(iter(core.values())), errors


def check_version_consistency(root: Path) -> tuple[str | None, List[str]]:
    version, errors = _current_version(root)
    if version is None:
        return None, errors
    required_references = (
        ("CHANGELOG.md", f"## [{version}]"),
        ("CHANGELOG.zh-CN.md", f"## [{version}]"),
        ("README.md", f"v{version}"),
        ("README.zh-CN.md", f"v{version}"),
        ("FAQ.md", f"v{version}"),
        ("FAQ.zh-CN.md", f"v{version}"),
        ("adapters/workbuddy/README.md", f"**{version}**"),
        (
            "adapters/workbuddy/.codebuddy-plugin/plugin.json",
            f"Pressure Repair {version}",
        ),
        ("adapters/dsh/README.md", f"Pressure Repair {version}"),
        ("adapters/antigravity/README.md", f"pressure-repair {version}"),
        ("docs/1.0-contract.md", f"v{version}"),
        ("docs/1.0-contract.zh-CN.md", f"v{version}"),
        ("docs/awesome-submission.md", f"v{version}"),
        ("docs/awesome-submission.zh-CN.md", f"v{version}"),
        ("docs/skill-directory-submission.md", f"v{version}"),
        ("docs/skill-directory-submission.zh-CN.md", f"v{version}"),
        ("docs/README-badges.md", f"v{version}"),
        ("docs/README-badges.zh-CN.md", f"v{version}"),
        (".github/ISSUE_TEMPLATE/bug_report.yml", f"v{version} Release"),
    )
    for rel, needle in required_references:
        path = root / rel
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"version: {rel}: {exc}")
            continue
        if needle not in text:
            errors.append(f"version: {rel}: missing current version reference {needle!r}")
    changelog_versions = re.findall(
        r"^## \[(\d+\.\d+\.\d+)\]",
        (root / "CHANGELOG.md").read_text(encoding="utf-8")
        if (root / "CHANGELOG.md").exists()
        else "",
        re.MULTILINE,
    )
    previous = changelog_versions[1] if len(changelog_versions) > 1 else None
    if previous:
        stale_re = re.compile(rf"(?<![\d.])v?{re.escape(previous)}(?![\d.])")
        for rel, _needle in required_references:
            if rel in ("CHANGELOG.md", "CHANGELOG.zh-CN.md",
                       ".github/ISSUE_TEMPLATE/bug_report.yml"):
                continue
            path = root / rel
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            if stale_re.search(text):
                errors.append(
                    f"version: {rel}: stale previous-version reference {previous!r}"
                )
    return version, errors


def _is_local_link(target: str) -> bool:
    if not target or target.startswith("#"):
        return False
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
        return False
    return True


def check_readme_local_links(root: Path) -> tuple[int, List[str]]:
    errors: List[str] = []
    checked = 0
    for rel in ("README.md", "README.zh-CN.md"):
        path = root / rel
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"links: {rel}: {exc}")
            continue
        for match in LINK_RE.finditer(text):
            target = match.group(1).strip("<>")
            if not _is_local_link(target):
                continue
            local = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if not local:
                continue
            checked += 1
            if not (root / local).exists():
                line = text.count("\n", 0, match.start()) + 1
                errors.append(
                    f"links: {rel}:{line}: missing local link target {target!r}"
                )
    return checked, errors


def check_rule_helper_copies(root: Path) -> tuple[int, List[str]]:
    errors: List[str] = []
    hashes: Dict[str, str] = {}
    for rel in RULE_HELPER_PATHS:
        path = root / rel
        try:
            hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as exc:
            errors.append(f"copies: {rel}: {exc}")
    if len(hashes) == len(RULE_HELPER_PATHS) and len(set(hashes.values())) > 1:
        rendered = ", ".join(
            f"{rel}={digest[:12]}" for rel, digest in hashes.items()
        )
        errors.append(f"copies: rule helper copies differ ({rendered})")
    return len(hashes), errors


def _skill_core(text: str) -> str:
    core = re.split(
        r"\n## (?:Antigravity|DSH|WorkBuddy) adapter notes\n", text, maxsplit=1
    )[0]
    return core.replace("PreInvocation", "UserPromptSubmit").strip()


def check_skill_copies(root: Path) -> tuple[int, List[str]]:
    errors: List[str] = []
    cores: Dict[str, str] = {}
    for rel in SKILL_PATHS:
        path = root / rel
        try:
            cores[rel] = _skill_core(path.read_text(encoding="utf-8"))
        except OSError as exc:
            errors.append(f"skill: {rel}: {exc}")
    if len(cores) == len(SKILL_PATHS) and len(set(cores.values())) > 1:
        errors.append("skill: core SKILL.md content differs across copies")
    return len(cores), errors


def _collect_dot_paths(value: Any, out: List[str]) -> None:
    if isinstance(value, str):
        if value.startswith("./"):
            out.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            _collect_dot_paths(item, out)
    elif isinstance(value, list):
        for item in value:
            _collect_dot_paths(item, out)


def check_plugin_and_hook_paths(root: Path) -> tuple[int, List[str]]:
    errors: List[str] = []
    checked = 0
    for manifest_rel, plugin_root_rel in PLUGIN_MANIFESTS:
        path = root / manifest_rel
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        dot_paths: List[str] = []
        _collect_dot_paths(data, dot_paths)
        for value in dot_paths:
            if "*" in value:
                continue
            checked += 1
            if not (root / plugin_root_rel / value).exists():
                errors.append(
                    f"paths: {manifest_rel}: missing relative path {value!r}"
                )
    marketplace = root / ".agents/plugins/marketplace.json"
    if marketplace.exists():
        try:
            data = json.loads(marketplace.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {}
        for plugin in data.get("plugins", []) if isinstance(data, dict) else []:
            source = plugin.get("source", {}) if isinstance(plugin, dict) else {}
            url = source.get("url") if isinstance(source, dict) else None
            if isinstance(url, str) and url.startswith("."):
                checked += 1
                if not (root / url).exists():
                    errors.append(
                        f"paths: .agents/plugins/marketplace.json: missing {url!r}"
                    )
    for hook_rel, base_rel, marker, target_rel in HOOK_PATH_CHECKS:
        path = root / hook_rel
        if not path.exists():
            errors.append(f"paths: {hook_rel}: missing hook file")
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"paths: {hook_rel}: {exc}")
            continue
        checked += 1
        if marker not in text:
            errors.append(f"paths: {hook_rel}: expected reference {marker!r}")
        if not (root / base_rel / target_rel).exists():
            errors.append(f"paths: {hook_rel}: target {target_rel!r} does not exist")
    return checked, errors


def validate_repository(root: Path = REPO_ROOT) -> Dict[str, Any]:
    root = Path(root).resolve()
    errors: List[str] = []
    json_count, json_errors = check_json_files(root)
    errors.extend(json_errors)
    version, version_errors = check_version_consistency(root)
    errors.extend(version_errors)
    link_count, link_errors = check_readme_local_links(root)
    errors.extend(link_errors)
    copy_count, copy_errors = check_rule_helper_copies(root)
    errors.extend(copy_errors)
    skill_count, skill_errors = check_skill_copies(root)
    errors.extend(skill_errors)
    path_count, path_errors = check_plugin_and_hook_paths(root)
    errors.extend(path_errors)
    return {
        "version": version,
        "errors": errors,
        "stats": {
            "json_files": json_count,
            "readme_links": link_count,
            "rule_copies": copy_count,
            "skill_copies": skill_count,
            "hook_plugin_paths": path_count,
        },
    }


def main(argv: List[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0]) if args else REPO_ROOT
    report = validate_repository(root)
    errors = report["errors"]
    print(f"Pressure Repair release validation (version {report['version'] or 'unknown'})")
    if errors:
        for error in errors:
            print(f"[FAIL] {error}")
        print(f"\nRelease validation failed: {len(errors)} issue(s).")
        return 1
    stats = report["stats"]
    print(f"[OK] JSON files: {stats['json_files']} parsed")
    print(f"[OK] Version consistency: {report['version']}")
    print(f"[OK] README local links: {stats['readme_links']} checked")
    print(f"[OK] Rule helper copies: {stats['rule_copies']} identical")
    print(f"[OK] SKILL.md cores: {stats['skill_copies']} identical")
    print(f"[OK] Hook/plugin paths: {stats['hook_plugin_paths']} checked")
    print("Release validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
