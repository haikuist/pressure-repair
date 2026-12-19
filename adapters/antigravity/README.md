# Pressure Repair — Antigravity adapter

Native Antigravity plugin wrapping pressure-repair 0.5.1: skill protocol,
SessionStart injection of up to 5 user-approved rework rules, and
PreInvocation rework listening that stores `suggested` candidate rules
(never auto-active; the agent asks once after the repair).

Rules are local-only and shared with the Codex / WorkBuddy / DSH adapters:
`~/.pressure-repair/rules.json`.

## Install

Adjust the hook paths in `hooks.json` to your machine before installing:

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
- Hook commands in `hooks.json` call `D:/Python312/python.exe` and
  `C:/Users/<your-user>/.gemini/config/plugins/pressure-repair/hooks/pr_hook.py`.
  Replace `<your-user>` with your Windows user name (and adjust the Python
  path if Python lives elsewhere) before installing.
- PreInvocation fires before every model call; candidate extraction is
  deduped per (conversation, user prompt) in
  `~/.pressure-repair/antigravity-seen.json`.
