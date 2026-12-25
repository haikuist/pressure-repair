# Pressure Repair — Antigravity adapter

Native Antigravity plugin wrapping pressure-repair 0.8.5: skill protocol,
hybrid SessionStart injection of up to 2 resident project rules plus up to 3
dynamically retrieved rules per task turn, and
PreInvocation rework listening that stores `suggested` candidate rules
(never auto-active; the agent asks once after the repair).

Rules are local-only and shared with the Codex / WorkBuddy / DSH adapters:
`~/.pressure-repair/rules.json`.

## Install

```text
agy plugin install <path-to-this-folder>
```

The plugin is enabled by default on a fresh install. Enable/disable state is
recorded in `~/.gemini/config/config.json` under
`plugins.pressure-repair.enabled` and survives reinstalls; the settings UI
plugin section toggles the same entry. To keep it off, run
`agy plugin disable pressure-repair`.

## Disable / re-enable

```text
agy plugin disable pressure-repair
agy plugin enable pressure-repair
agy plugin list
```

## Notes

- `hooks.json` must sit at the plugin root (native plugin discovery does
  not relocate `hooks/hooks.json`).
- Antigravity exposes `PLUGIN_ROOT` and `PLUGIN_DATA` (not
  `AGY_PLUGIN_ROOT`) to plugin hooks. `hooks.json` resolves
  `hooks/pr_hook.py` from `PLUGIN_ROOT` in Python, falling back to the
  documented plugin-folder cwd on older hosts without `PLUGIN_ROOT`, and
  tries `python` then `python3`. It needs no machine-specific install
  path, and current hosts do not depend on cwd. Python 3.12 or 3.13 must be on `PATH` (3.14 is not yet supported or tested).
- PreInvocation fires before every model call; candidate extraction is
  deduped per (conversation, user prompt) in
  `~/.pressure-repair/antigravity-seen.json`.
- The dedupe state uses the shared file lock and randomized temp files; hook
  debug logging is off by default and can be enabled with
  `PRESSURE_REPAIR_DEBUG=1` (0o600 rotating
  `~/.pressure-repair/hook-log.jsonl`).
