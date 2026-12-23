# Changelog

All notable changes to Pressure Repair are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions use semantic-version-style tags.

## Why 0.3-0.5 exists

- **0.3 - approved rule memory:** a stateless repair protocol could not remember repeated rework preferences across sessions, so users had to restate them. Rules are now stored locally per project and only become active after explicit approval.
- **0.4 - safe candidates:** automatically saving every rework cue could turn a misread or one-off complaint into a permanent rule. Candidates stay `suggested`, never activate on their own, and the agent asks once after the repair.
- **0.5 - host adapters:** one host was not enough. Thin adapters and `ADAPTING.md` bring the same behavior to more hosts without splitting the local rule store.

## [0.8.3] — 2026-12-23

Rule scope layering: approved rules can now be project-scoped (default) or global.

### Added
- `scope: project | global` on rules. Existing rules without the field keep working as project rules; invalid scope values are rejected on read without rewriting the store.
- `add`/`approve` accept `--scope` and `--global`; approving can promote a rule to global, and global rules inject across projects within the existing load/relevance caps.
- Cross-project safety: approving another project's global rule from the current project is rejected instead of silently narrowing it; `add --global` on an existing rule applies the scope change and reports `updated`.
- Python/JS parity for all scope behavior, verified by differential tests (88 tests).

## [0.8.2] — 2026-12-23

Deep-review patch release: every finding from an independent full-code audit fixed and re-verified (75 tests).

### Fixed
- Hook stdin encoding: hooks now run with `-X utf8` and the helper reconfigures stdin to UTF-8, so UTF-8 hook payloads are no longer misdecoded under GBK on Chinese Windows (rework detection and non-ASCII project paths were silently broken).
- Concurrent writes: atomic replace retries on Windows `PermissionError`; lock waits honor their deadline on persistent read errors instead of busy-waiting forever; store reads accept a UTF-8 BOM; parent directories are fsynced after replace on POSIX.
- Cross-host parity: DSH candidate length/slicing counts Unicode code points like Python, candidate validation rejects control characters, `seen_count` coercion and migration digests match Python exactly.
- Project identity: Windows and macOS case-fold project IDs, with dual-ID compatible reads so existing macOS rules under legacy IDs keep loading (never rewritten or orphaned).
- WorkBuddy/Antigravity transcript fallbacks no longer invent phantom projects; `doctor` probes directory writability for real instead of trusting `os.access` on Windows; DSH dedupes repeated pre-step prompts within a session.

## [0.8.1] — 2026-12-22

Review-driven patch release for cross-host parity, rule-store safety, and hook privacy.

### Added
- Cross-language JSON contract tests covering `~` expansion, symlink/realpath identity, numeric literal safety, Unicode NFKC/case-folding boundary fixtures, mixed Chinese-English rework signals, stale-lock reclaim, async lock waits, debug-log rotation, and `seen_count` fallbacks (55 tests total).
- Public `prompt_hook_context()` and `file_lock()` helpers in `repair_rules.py` shared by CLI, WorkBuddy, and Antigravity hooks.
- Stale lock reclaim mutex (`.reclaim`) in Python and DSH lock handling to prevent delayed-unlink races.
- Opt-in rotating 0o600 hook debug logs via `PRESSURE_REPAIR_DEBUG=1` (DSH, WorkBuddy, Antigravity); logs are off by default and no longer dump environment variables.

### Changed
- DSH expands `~`, resolves real paths/symlinks like Python, trims `PRESSURE_REPAIR_RULES_FILE`, and enforces numeric literal safety on the main read path (unsafe integers, any exponent/scientific-notation literal, high-precision decimals, `-0`, and non-integer spellings are rejected instead of being silently rounded).
- Python legacy-store migration rescans and validates legacy stores inside the shared file lock.
- DSH lock waits use asynchronous backoff instead of blocking the event loop with `Atomics.wait`; candidate extraction reads only the last eligible user message and accepts plain-string content.
- Bare `again` no longer triggers rework detection; full candidate queues (5/5) emit an explicit approve/dismiss reminder; English keyword matching uses ASCII word boundaries in both Python and JavaScript so mixed Chinese-English text behaves identically.
- Codex and WorkBuddy hooks align with the silent `python` → `python3` probe; WorkBuddy/Antigravity preserve explicit `PRESSURE_REPAIR_RULES_FILE` overrides, do not inject a home override, and keep legacy host env vars available so one-time legacy-store migration still runs.
- Python/DSH validation rejects non-string required fields and non-finite JSON constants; DSH updates write 0o600 files with fsync and private directories, and normalizes `seen_count`/sorting consistently.
- WorkBuddy path decoding supports non-Windows paths (including timestamped transcript slugs) with bounded candidates and no hardcoded `D:\workbuddy` fallback; Antigravity dedupe uses the shared lock and randomized temp files.
- Rule IDs and similarity pin NFKC to Python 3.12 / Unicode 15 semantics (with an exception table for the 37 code points whose newer Unicode NFKC mappings differ) and use a full Unicode case-fold table derived from Python `str.casefold()` (U+0131, Cherokee, U+A7F1, U+1CCD6 boundary fixtures), aligned across Python and JavaScript; `SKILL.md` documents `status`/`doctor` and the full-queue reminder.
- CI covers Python 3.10 and 3.12, checks DSH syntax, and fails on skipped tests; `validate_release.py` also checks SKILL.md core drift, stale previous-version references, and hook/plugin relative paths.

### Fixed
- `doctor` reports a valid schema version separately from structural store errors, rejects explicit `version: null` and invalid `NaN`/UTF-8/large-integer JSON without crashing or misreporting the version; `add` returns a reactivation hint for matching `off`/`dismissed` rules.
- Hook debug logs are created with private `os.open(..., 0o600)` permissions and rotate at 1 MiB via atomic replace; WorkBuddy/Antigravity logs no longer store environment dictionaries.
- `.reclaim` cleanup only removes the reclaim file when the written token matches, and stale reclaim cleanup re-verifies age and owner before unlinking.

## [0.8.0] — 2026-12-21

Stabilization release focused on rule-store data safety, hook reliability, CI, and documentation alignment.

### Added
- Rule-store schema version validation: unsupported newer versions and non-integer version values (including `1.0`, `1e0`, booleans, strings, and `null`) are rejected for reads and writes without overwriting or truncating the original file.
- One-time legacy rule-store migration from `PLUGIN_DATA`, `CLAUDE_PLUGIN_DATA`, and `CODEX_HOME/pressure-repair/rules.json` to `~/.pressure-repair/rules.json`; an existing home store is never overwritten, and conflicting or unsafe legacy stores are not auto-merged.
- Shared `${file}.lock` coordination across Python and DSH JavaScript read-modify-write paths, with exclusive creation for migration and candidate writes plus conflict retries so concurrent home rules are preserved.
- Silent `python -c "import sys"` → `python3` hook probing in `hooks/hooks.json` (shell and PowerShell), avoiding command-not-found noise and duplicate execution.
- GitHub Actions CI on Windows, macOS, and Linux plus `scripts/validate_release.py` for JSON, version consistency, README local links, and rule-helper copy checks.
- Regression suite expanded to 44 tests covering path priority, schema-version safety, legacy migration, hook fail-open, DSH/Python parity, shared-lock concurrency, and release validation.

### Changed
- Documentation cleanup: clarified `doctor`/`status` availability (introduced in the 0.6 development line, first shipped in the v0.7.0 Release), version references, Claude Code verification status, legacy-store migration notes, submission drafts, and issue templates.
- DSH refuses automatic legacy migration when a store contains integers outside the JavaScript safe integer range (an intentional safety limit that avoids silent precision loss).

### Fixed
- Rule-store writes no longer overwrite or truncate malformed, unsupported-version, or concurrently modified stores.
- DSH candidate writes respect the shared rule-store lock and fail open on lock timeout without creating or overwriting the home store.

## [0.7.0] — 2026-12-20

0.6 had no separate Release; 0.7.0 ships the 0.6 and 0.7 changes together.

### Added
- 1.0 compatibility contract (English and Chinese).
- `doctor` and `status` diagnostics (22 tests total).
- Simplified install entry, host support matrix, and post-install self-check.

### Fixed
- Claude Code on Windows: hook now probes `python` before the Windows Store `python3` stub.
- Shared rule store unified on the home path; host sandbox paths are never used, so first-run rules are not stranded.

## [0.5.3] — 2026-12-19

Host compatibility and path-testing release. Core skill behavior is unchanged
from 0.5.2.

### Fixed

- WorkBuddy 5.13.2: real-host retest showed that the host ignores
  `commandWindows` and executes the `command` field through its bundled Git
  Bash. Replaced it with a shell loop that probes `python3` then `python` by
  executing `-c "import sys"`, avoiding the Windows Store `python3` stub.
- Antigravity: `AGY_PLUGIN_ROOT` is not supported; the host provides
  `PLUGIN_ROOT` and `PLUGIN_DATA`. Hook commands now resolve
  `hooks/pr_hook.py` from `PLUGIN_ROOT` in Python (falling back to the
  documented plugin-folder cwd on older hosts without `PLUGIN_ROOT`), so
  current hosts do not depend on cwd. Revalidated with
  `agy plugin validate --strict`.

### Added

- Added the 0.5.2 E7 single-sample three-model A/B result table to
  `docs/tested-environments.md`, explicitly separating this model group from
  the 0.2.1 batch.
- Added five WorkBuddy and Antigravity path/slug regression tests (18 tests
  total), covering timestamp directory normalization, transcript slug parsing,
  cwd precedence, and Antigravity brain-scratch scoping.

### Changed

- Synchronized current version references to 0.5.3.

## [0.5.2] — 2026-12-19

Documentation, test, and adapter-portability release. Core skill behavior is
unchanged from 0.5.1.

### Added

- Added `docs/tested-environments.md` with lightweight host versions, checks,
  results, and untested areas.
- Added 13 standard-library `unittest` cases under `tests/` covering file
  locking, project isolation, candidate approval, five-rule limits, non-JSON
  stdin, and Windows UTF-8 output.
- Added a three-item post-install smoke checklist to both READMEs.
- Added a short 0.3-0.5 motivation note to both READMEs and changelogs.

### Fixed

- Removed hardcoded Windows Python paths and user-specific hook paths from
  adapter configurations and command examples.
- WorkBuddy hooks now use a `python3`/`python` fallback plus
  `commandWindows`; Antigravity hooks use the bundled relative hook path
  with a `python3`/`python` fallback.

### Notes

- Single-sample E7 A/B rerun results are recorded in the v0.5.2 Release notes.

## [0.5.1] — 2026-12-19

Correction release: the Antigravity adapter is enabled by default on fresh
installs. Core protocol, rule storage, hooks, candidate behavior, and the
other adapters are unchanged from v0.5.0.

### Fixed

- Removed the erroneous `"disabled": true` field from
  `adapters/antigravity/plugin.json`.
- Updated the Antigravity install and host-support documentation for
  default-enabled fresh installs while preserving explicit disable and
  re-enable controls.
- Synchronized current package version references to 0.5.1.

## [0.5.0] — 2026-12-19

Host adapters and a self-adaptation contract, released as v0.5.0. Core
protocol and rule behavior are unchanged from v0.4.0.

### Added

- Added `adapters/workbuddy/`: WorkBuddy local-marketplace plugin
  (SessionStart injection, UserPromptSubmit candidate extraction), tested
  on a real WorkBuddy 5.13.2 host. Hooks are an undocumented WorkBuddy
  capability; the skill layer degrades standalone if that changes.
- Added `adapters/dsh/`: DeepSeek Harness Cordis bundle plus skill copy,
  tested on a real DSH 0.3.0-rc.4 host. Install through the DSH plugin
  manager; do not hand-edit the profile manifest.
- Added `adapters/antigravity/`: native Antigravity plugin (SessionStart
  injection, PreInvocation candidate extraction), tested on a real
  Antigravity 2.41.3 host. Hook paths in `hooks.json` need local
  adjustment; 0.5.1 fixes the adapter's default-enabled behavior.
- Added `ADAPTING.md` and `ADAPTING.zh-CN.md`: the self-adaptation
  contract for hosts without a shipped adapter — rule store format,
  injection (≤5) and candidate limits, suggested candidates never
  auto-active, ask-once behavior, shared `~/.pressure-repair/rules.json`,
  marker verification, and skill-only degradation.
- Added a host support matrix to both READMEs. Codex, WorkBuddy, DSH, and
  Antigravity are tested on real hosts; Claude Code packaging is included
  but still not tested on a real host.

### Limits and non-changes

- All adapters share one local rule store; no per-host store split.
- Candidates are never auto-approved on any host.
- No model-weight updates, autonomous learning, raw transcript capture,
  network-backed memory, or automatic rule evolution were added.

## [0.4.0] — 2026-12-19

Stage B candidate hooks, released as v0.4.0.

### Added

- Added a `UserPromptSubmit` hook for both Codex and Claude Code alongside the existing `SessionStart` hook.
- Added detection of supported rework signals and reusable rule cues in user prompts.
- Added local `suggested` candidate records. Candidate text can be stored before approval, but candidates are not active.
- Added `approve` and `dismiss` rule-management commands, plus `origin` and `seen_count` in public rule records.
- Added candidate deduplication, seen-count updates, suppression of matching dismissed candidates, and a five-candidate limit per project.
- Added prompt-time surfacing of up to three relevant active rules for the current project, in addition to candidate review context.
- Added instructions to ask once about approving or dismissing a candidate after the repair, without interrupting the repair to ask.

### Changed

- Expanded local rule storage to include inactive candidate text as well as approved and disabled rules.
- Kept current user instructions above stored rules and required disclosure when a stored rule conflicts with the current instruction.
- Updated public README descriptions to distinguish approved active rules from inactive candidates.

### Limits and non-changes

- Candidates are never auto-approved and do not become active through repeated detection alone.
- Session-start loading remains limited to five active rules for the current project.
- Disabled, dismissed, and deleted rules are not automatically reactivated.
- No model-weight updates, autonomous learning, raw transcript capture, network-backed memory, or automatic rule evolution were added.

## [0.3.0] — 2026-12-19

### Added

- Added local, project-scoped approved rework-rule memory.
- Added `skills/pressure-repair/scripts/repair_rules.py`, implemented with the Python 3 standard library and local JSON storage.
- Added Codex and Claude Code plugin packaging and `SessionStart` hooks for loading up to five active project rules in a new session.
- Added user-facing rule management for listing, disabling, enabling, and deleting saved rules; deletion requires explicit confirmation.
- Added current-instruction priority and conflict-disclosure behavior for stored rules.
- Added third-party notices and license references for adapted rule-model and storage mechanisms.

### Changed

- Merged the former Core and Plus distributions into one `pressure-repair` package and one behavior identity.
- Moved domain checks into the single `skills/pressure-repair/SKILL.md` source instead of maintaining separate Core/Plus behavior.
- Revised capability-boundary handling so a limitation must be accompanied by the strongest usable slice in the same reply, rather than a bluff, endless retry, or offer without content.
- Clarified that Pressure Repair is a recovery layer and does not replace domain production workflows, host permissions, or approval rules.

### Removed

- Retired the Core/Plus package split and the obsolete `references/` packaging assumption.
- Removed public validation records from the repository's `main` content. Historical validation details remain available in the v0.2.1 Release notes; no new validation coverage is claimed by this entry.

## [0.2.1] — 2026-12-17

This prerelease was explicitly labeled **experimental** and was not independently cross-model validated.

### Added

- Added the reviewed English evaluation prompt pack under `evaluations/prompts-en.md` at that revision.
- Published Core and Plus archives containing the same `SKILL.md`.

### Changed

- Clarified capability-boundary behavior: stating a limitation or merely offering a fallback is incomplete unless the usable slice is delivered in the same reply.
- Reconciled the validation record with the Chinese 0.2.0 baseline and the English 0.2.1 three-model A/B single-sample run.

### Recorded validation scope

- English 0.2.1: 60 valid responses across Qwen 3.8 Flash, DeepSeek Flash, and Gemini Hydrogen; 48 Pass / 12 Fail.
- Without Skill: 20/30 Pass. With Skill: 28/30 Pass; the Release notes record 8 rescued and 0 harmed.
- Two Skill-arm hard-gate failures remained: Qwen E7 and DeepSeek E8-Expert.
- All three English model tiers were recorded as `Unknown`; none was classified as low-cost or small in that run.
- Chinese coverage was a complete four-model 0.2.0 exploratory baseline, not a test of 0.2.1.
- Single-sample results did not establish stability, generality, or independent cross-model validation.

[Unreleased]: https://github.com/haikuist/pressure-repair/compare/v0.8.2...main
[0.8.2]: https://github.com/haikuist/pressure-repair/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/haikuist/pressure-repair/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/haikuist/pressure-repair/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/haikuist/pressure-repair/compare/v0.5.3...v0.7.0
[0.5.3]: https://github.com/haikuist/pressure-repair/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/haikuist/pressure-repair/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/haikuist/pressure-repair/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/haikuist/pressure-repair/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/haikuist/pressure-repair/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/haikuist/pressure-repair/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/haikuist/pressure-repair/releases/tag/v0.2.1
