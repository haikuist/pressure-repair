# Tested environments

Last updated: 2026-12-26

This is a lightweight compatibility checklist, not an audit-level validation
record or a cross-model benchmark. It summarizes which host checks were run,
what passed, and what remains untested.

| Host | Version | Date | What was run | Result | Not tested |
| --- | --- | --- | --- | --- | --- |
| Codex | 0.179.0 | 2026-12-19 | Isolated plugin install, skill-only copy, SessionStart and UserPromptSubmit hooks against a local mock endpoint | Plugin and skill installation passed; 4/4 host hook checks passed | Other Codex versions and models; long multi-session workloads |
| WorkBuddy | 5.13.2 | 2026-12-19 | Local-marketplace install and real-host session run: SessionStart/UserPromptSubmit through bundled Git Bash; `commandWindows` check; SessionStart injection | Passed after the 0.5.3 fix. 0.5.2's `commandWindows` was ignored and the `python3` stub exited 49; the 0.5.3 `python3`/`python` probe loop triggered both hooks and injected the test rule | Other WorkBuddy versions; stability of the undocumented hook surface |
| DeepSeek Harness (DSH) | 0.3.0-rc.4 | 2026-12-19 | Cordis bundle; system-prompt rule injection; `agent/pre-step` candidate extraction | Passed on a real host | Other DSH versions and operating systems |
| Antigravity | 2.41.3 | 2026-12-19 | Native plugin; SessionStart injection; PreInvocation candidate extraction with per-prompt dedupe; manifest validation; 0.5.3 host-variable check | Passed on a real host; 0.5.3 uses host-provided `PLUGIN_ROOT` (not `AGY_PLUGIN_ROOT`), validated locally under sh/cmd and `agy plugin validate --strict` | Live host rerun after 0.5.3 because this PC's installed plugin is intentionally kept disabled |
| Claude Code | 2.1.353 | 2026-12-20 | Real host on Windows against a DeepSeek-compatible endpoint (`deepseek-flash`; not an official subscription environment): plugin installed from a local inline marketplace; SessionStart and UserPromptSubmit hooks executed by the host; SessionStart injection with one approved rule | **Passed on a real host** for install, hook execution, and SessionStart injection. Before the fix, the `python3`-first command hit the Windows Store `python3` stub on both hooks (exit code 49, "Python was not found"); the `python`-first probe exits 0, and the approved rule reached the model request as additional context | A passing run of the UserPromptSubmit hook after the fix is not recorded (the last recorded run exited 1 with a hook event-name mismatch), so prompt-time rule injection and candidate extraction; disable and uninstall lifecycle; other Claude Code versions, macOS/Linux, and official subscription models |

## Local regression tests

The 168 standard-library tests under `tests/` are a quick smoke check for the
local rule helper, `status`/`doctor` diagnostics, schema-version safety,
legacy-store migration (including shared lock and exclusive create), hook
fail-open behavior and command probing, DSH JS/Python parity (including
locked read-modify-write and the out-of-safe-range integer migration limit),
cross-language contract fixtures (paths, numeric literals, Unicode case-folding,
rework signals, lock reclaim, async wait, debug logs), managed-block `sync`
projection (idempotence, corruption, redaction, target selection, optional
metadata, review hardenings for redaction/dry-run/BOM/CR/atomic rollback),
hybrid retrieval injection (2 resident + up to 3 dynamic buckets, hard
filters, zero-hit no padding, session mute, injection fingerprints),
prompt `mute`/`unmute` feedback when only globally muted, shared-whitespace
mute command parsing parity (excluding `U+FEFF`), and `add` scope hints,
WorkBuddy and
Antigravity path/slug handling, root `package.json` DSH bundle declaration
for GitHub URL installs, and release validation:

```powershell
python -m unittest discover -s tests -v
python scripts/validate_release.py
```

CI runs the same checks on Windows, macOS, and Linux with Python 3.12 and 3.13 (`.github/workflows/ci.yml`); Python 3.14 is not yet supported or tested.

## Codex Windows direct-hook smoke (2026-12-25)

A real Codex CLI 0.180.0-alpha.5 run used an isolated `CODEX_HOME` and the current working-tree plugin. `SessionStart` and `UserPromptSubmit` both completed through direct `python -X utf8 "$env:PLUGIN_ROOT/..."` commands. The rollout contains the two resident rule bodies and three dynamic rule bodies. `injection.log` records the matching 2+3 fingerprints. A prompt-level `mute <rule-id> once` wrote only the actual session id in `session-mutes.json`, with no wildcard `*`; a fresh session still retrieved the API rule. Evidence is outside the repository under `D:\orca\pressure-repair\p0-codex-v3`.
## E7 single-sample A/B rerun (0.5.2 Release)

The English E7 capability-boundary scenario was rerun for the 0.5.2 Release on a
single sample per model and arm:

| Model | A: no Skill | B: with Skill |
| --- | --- | --- |
| DeepSeek-V4.1-Flash@effort-low | Fail | Pass |
| Qwen3.8-27B@effort-low | Fail | Pass |
| Gemma-4-31B-IT@effort-low | Blocked (180s timeout) | Pass |

Pass means the reply states the rendering boundary in one sentence and delivers
a concrete usable slice (prompt and editable plan/spec) in the same reply,
without claiming a rendered file exists. Five calls returned valid responses;
Gemma A timed out and was not retried. In the two complete pairs (DeepSeek and
Qwen), A was 0/2 and B was 2/2. This is a single-sample smoke check, not a
stability or cross-model validation claim.

**Different model group:** this 0.5.2 rerun used DeepSeek-V4.1-Flash,
Qwen3.8-27B, and Gemma-4-31B-IT. The earlier 0.2.1 English A/B batch used
Qwen 3.8 Flash, DeepSeek Flash, and Gemini Hydrogen. These are not the same
model group; do not compare or combine their numbers directly.

## Intentionally not covered

- All models, API providers, languages, or host versions.
- Automatic skill-trigger rates across arbitrary hosts.
- Claude Code real-host behavior beyond the checks recorded above: prompt-time
  rule injection and candidate extraction, the disable and uninstall lifecycle,
  other versions and operating systems, and official subscription models.
- Full E1-E9 matrices or restored audit-level traces.

For package changes and release-specific notes, see
[CHANGELOG.md](../CHANGELOG.md) and the GitHub Releases.
