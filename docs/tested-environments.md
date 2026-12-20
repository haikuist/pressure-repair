# Tested environments

Last updated: 2026-12-19

This is a lightweight compatibility checklist, not an audit-level validation
record or a cross-model benchmark. It summarizes which host checks were run,
what passed, and what remains untested.

| Host | Version | Date | What was run | Result | Not tested |
| --- | --- | --- | --- | --- | --- |
| Codex | 0.179.0 | 2026-12-19 | Isolated plugin install, skill-only copy, SessionStart and UserPromptSubmit hooks against a local mock endpoint | Plugin and skill installation passed; 4/4 host hook checks passed | Other Codex versions and models; long multi-session workloads |
| WorkBuddy | 5.13.2 | 2026-12-19 | Local-marketplace install and real-host session run: SessionStart/UserPromptSubmit through bundled Git Bash; `commandWindows` check; SessionStart injection | Passed after the 0.5.3 fix. 0.5.2's `commandWindows` was ignored and the `python3` stub exited 49; the 0.5.3 `python3`/`python` probe loop triggered both hooks and injected the test rule | Other WorkBuddy versions; stability of the undocumented hook surface |
| DeepSeek Harness (DSH) | 0.3.0-rc.4 | 2026-12-19 | Cordis bundle; system-prompt rule injection; `agent/pre-step` candidate extraction | Passed on a real host | Other DSH versions and operating systems |
| Antigravity | 2.41.3 | 2026-12-19 | Native plugin; SessionStart injection; PreInvocation candidate extraction with per-prompt dedupe; manifest validation; 0.5.3 host-variable check | Passed on a real host; 0.5.3 uses host-provided `PLUGIN_ROOT` (not `AGY_PLUGIN_ROOT`), validated locally under sh/cmd and `agy plugin validate --strict` | Live host rerun after 0.5.3 because this PC's installed plugin is intentionally kept disabled |
| Claude Code | manifest and hooks included | 2026-12-19 | Packaging files only | **Not tested** on a real host because the `claude` CLI was unavailable | Real-host install, hook execution, and session behavior |

## Local regression tests

The 22 standard-library tests under `tests/` are a quick smoke check for
the local rule helper, `status`/`doctor` diagnostics, and WorkBuddy and
Antigravity path/slug handling:

```powershell
python -m unittest discover -s tests -v
```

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
- Claude Code real-host behavior.
- Full E1-E9 matrices or restored audit-level traces.

For package changes and release-specific notes, see
[CHANGELOG.md](../CHANGELOG.md) and the GitHub Releases.
