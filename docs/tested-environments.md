# Tested environments

Last updated: 2026-12-19

This is a lightweight compatibility checklist, not an audit-level validation
record or a cross-model benchmark. It summarizes which host checks were run,
what passed, and what remains untested.

| Host | Version | Date | What was run | Result | Not tested |
| --- | --- | --- | --- | --- | --- |
| Codex | 0.179.0 | 2026-12-19 | Isolated plugin install, skill-only copy, SessionStart and UserPromptSubmit hooks against a local mock endpoint | Plugin and skill installation passed; 4/4 host hook checks passed | Other Codex versions and models; long multi-session workloads |
| WorkBuddy | 5.13.2 | 2026-12-19 | Local-marketplace plugin; SessionStart injection; UserPromptSubmit candidate extraction; timestamped project normalization | Passed on a real host | Other WorkBuddy versions; stability of the undocumented hook surface; live host rerun after the 0.5.2 Python-path cleanup |
| DeepSeek Harness (DSH) | 0.3.0-rc.4 | 2026-12-19 | Cordis bundle; system-prompt rule injection; `agent/pre-step` candidate extraction | Passed on a real host | Other DSH versions and operating systems |
| Antigravity | 2.41.3 | 2026-12-19 | Native plugin; SessionStart injection; PreInvocation candidate extraction with per-prompt dedupe; manifest validation | Passed on a real host; 0.5.2 relative hook path and Python fallback validated locally | Live host rerun after 0.5.2 because this PC's installed plugin is intentionally kept disabled |
| Claude Code | manifest and hooks included | 2026-12-19 | Packaging files only | **Not tested** on a real host because the `claude` CLI was unavailable | Real-host install, hook execution, and session behavior |

## Local regression tests

The standard-library suite under `tests/` is a quick smoke check for the
local rule helper:

```powershell
python -m unittest discover -s tests -v
```

## Intentionally not covered

- All models, API providers, languages, or host versions.
- Automatic skill-trigger rates across arbitrary hosts.
- Claude Code real-host behavior.
- Full E1-E9 matrices or restored audit-level traces.

For package changes and release-specific notes, see
[CHANGELOG.md](../CHANGELOG.md) and the GitHub Releases.
