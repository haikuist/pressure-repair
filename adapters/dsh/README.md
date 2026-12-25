# dsh-pressure-repair

DeepSeek Harness adapter for Pressure Repair 0.8.5.

- System-prompt section injects up to 2 resident project rules at session
  start; each task turn can retrieve up to 3 more dynamic rules (hard budget
  2+3, and zero-hit dynamic slots stay empty).
- `agent/pre-step` listener watches rework prompts; a clear rule cue
  becomes a `suggested` candidate (not active). After the repair the
  agent asks once whether to approve or dismiss it.
- Rule store: `~/.pressure-repair/rules.json`, shared with the
  Codex/Claude/WorkBuddy adapters. Manage with the skill's
  `repair_rules.py` (list/approve/dismiss).
- Skill body: `~/.dsh/skills/pressure-repair/SKILL.md`.
- Hook debug logging is off by default; set `PRESSURE_REPAIR_DEBUG=1` to
  enable a 0o600 rotating `~/.pressure-repair/dsh-hook-log.jsonl`.

## Install

1. Copy `skill/pressure-repair/` to `~/.dsh/skills/pressure-repair/`
   (directory-watched, no restart needed for the skill layer).
2. In DSH: Plugins → Add plugin → either enter the GitHub repository URL
   `https://github.com/haikuist/pressure-repair` directly, or enter the local
   path of this `adapters/dsh/` directory → Install → Enable. The repository
   root `package.json` declares `dsh.bundle` pointing to
   `./adapters/dsh/cordis.patch.yml` and exports the entry from `./index.js`
   in this directory, under the same package name `dsh-pressure-repair`.
   Install only one of the two forms (both use package name
   `dsh-pressure-repair`). The plugin manager registers the dependency and
   bundle entry itself; do not hand-edit the profile `package.json`.
3. Restart DSH and start a new session.

Update: edit the linked directory, then recompose the plugin row or
restart DSH.
