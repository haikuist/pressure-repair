# Pressure Repair — WorkBuddy adapter

Adapter package **1.0.0** wrapping Pressure Repair **0.8.4**
(https://github.com/haikuist/pressure-repair) for WorkBuddy 5.13.2.

## What it does

- `skills/pressure-repair/` — the rework-repair protocol skill plus the
  shared `repair_rules.py` rule store (local JSON at
  `~/.pressure-repair/rules.json`, no network, Python 3 standard library).
- `hooks/hooks.json` — Claude-Code-style hooks, verified against WorkBuddy
  5.13.2 on 2026-12-19:
  - `SessionStart` injects up to 2 resident project rules via
    `hookSpecificOutput.additionalContext`.
  - `UserPromptSubmit` handles rework and ordinary task contexts, extracts
    candidate rules on rework (status `suggested`, never auto-active), and
    injects up to 3 dynamically retrieved approved rules.
- `hooks/pr_hook.py` — thin wrapper. WorkBuddy ad-hoc sessions run in
  timestamped folders (`D:\workbuddy\YYYY-MM-DD-HH-MM-SS`) and SessionStart
  stdin has no `cwd`, so the wrapper resolves a stable project directory
  (timestamped session folder → its parent; transcript slug decoding as
   fallback) and forwards to `repair_rules.py` unchanged. `repair_rules.py`
   defaults to the shared `~/.pressure-repair/rules.json` store; an explicit
   `PRESSURE_REPAIR_RULES_FILE` override is preserved, and host data-dir
   variables remain available only for one-time legacy-store migration.
- Hook debug logging is off by default; set `PRESSURE_REPAIR_DEBUG=1` to
  enable a 0o600 rotating `~/.pressure-repair/hook-log.jsonl` without
  environment-variable dumps.

Hooks are an undocumented WorkBuddy capability (the official plugin
component model lists skill/connector/CLI only). If a future WorkBuddy
version tightens this, the skill layer still works standalone; only the
automatic injection/extraction degrades.

WorkBuddy 5.13.2 was verified on Windows. Non-Windows transcript slug
decoding (including timestamped POSIX slugs) is covered by unit fixtures,
but not yet verified on a real macOS/Linux WorkBuddy host.

## Install (local marketplace)

1. Copy this `pressure-repair/` directory into
   `~/.workbuddy/plugins/marketplaces/workbuddy-plugins-local/`.
2. Register it with the bundled plugin-creator script:
   `register_plugin.py <plugin-dir>` (generates `marketplace.json`).
3. In WorkBuddy: 专家·技能·连接器 → 技能 → 套件 → + 添加市场， enter the
   local marketplace path, then install the Pressure Repair card.
4. Restart WorkBuddy. WorkBuddy 5.13.2 executes hook commands through its
   bundled Git Bash and reads the `command` field; `commandWindows` is not
   recognized. `hooks/hooks.json` uses a shell loop that probes `python`
   then `python3` with `-c "import sys"` before running the bundled hook,
   so no machine-specific interpreter or plugin path needs editing.
   Python 3.12 or 3.13 must be on `PATH` (3.14 is not yet supported or tested).

## Updating

WorkBuddy has no update channel for local-marketplace plugins: bumping the
version and re-registering does not refresh the installed cache. Uninstall
and reinstall, or sync the changed files into
`~/.workbuddy/plugins/cache/workbuddy-plugins-local/pressure-repair/1.0.0/`
manually and restart.

## Rule management

```text
python -X utf8 "<plugin-root>/skills/pressure-repair/scripts/repair_rules.py" list --project "D:\workbuddy"
... approve <rule-id> --project "D:\workbuddy"
... dismiss <rule-id> --project "D:\workbuddy"
... delete <rule-id> --project "D:\workbuddy" --yes
```

Use `python3` instead of `python` where only `python3` is on `PATH`.

Candidate rules never activate without explicit approval. The current user
instruction always overrides a stored rule; conflicts must be disclosed.
