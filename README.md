# Pressure Repair

[中文](README.zh-CN.md) · [English](README.md)

[![CI](https://github.com/haikuist/pressure-repair/actions/workflows/ci.yml/badge.svg)](https://github.com/haikuist/pressure-repair/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/haikuist/pressure-repair?display_name=tag)](https://github.com/haikuist/pressure-repair/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.12-3.13](https://img.shields.io/badge/python-3.12--3.13-blue.svg)](skills/pressure-repair/scripts/repair_rules.py)
[![Status: experimental](https://img.shields.io/badge/status-experimental-orange.svg)](https://github.com/haikuist/pressure-repair)

[![pressure-repair](https://github-readme-stats.vercel.app/api/pin/?username=haikuist&repo=pressure-repair&theme=dark&hide_border=true)](https://github.com/haikuist/pressure-repair)
**You corrected it three times. The fourth time, it does it again. Pressure Repair makes corrections stick.**

Strong models rarely fail from lack of ability. They fail by repeating the exact mistake you already corrected: the same format you banned, the same file they were told not to touch, the same apology followed by the same behavior next session. Rules in a config file get skimmed, saved memories get ignored, and every new session starts from zero.

Pressure Repair is a harness around the model, not another model in the loop. When you correct the agent, the correction becomes a candidate rule. You approve it once, and from then on it is injected back at the moment it matters — session start and task turns that match — under a hard budget, so it cannot bloat into another ignored wall of text. Rework also stays minimal: fix what was criticized, keep what already worked.

Here, "harness" means the guardrails around the model: no extra model call to decide what to remember, no embedding search, and no background rewriting of your setup. A deterministic local helper stores short rule text with `project` (default) or `global` scope and loads it back under fixed limits.

### The approval gate is the design

- **Nothing activates on its own.** A detected rework candidate is saved as `suggested` and stays inactive until you explicitly approve it. Dismissed, disabled, and deleted rules never come back by themselves.
- **Bounded context.** The hybrid budget is five rules: at most two resident project rules at session start plus at most three dynamically retrieved rules per task turn. Zero-hit dynamic slots stay empty. Approved text does not grow into an unbounded memory dump.
- **Your current instruction wins.** If a stored rule conflicts with what you just asked, the agent must disclose the conflict and ask whether to disable the old rule.
- **Deterministic, auditable, no extra model calls.** The helper uses only Python's standard library and local files. No LLM call is spent writing, merging, or retrieving rules, and every rule has a status and origin you can inspect with `list`, then disable or delete.

That is the line between this and its neighbours. Memory layers that absorb observations automatically can drift without anyone signing off on the change. Harness frameworks that edit configuration on their own change the ground rules while you are mid-task. Pressure Repair keeps memory deliberately plain: human-approved text, stored locally, loaded under a cap, with no implicit drift.

> **Version note:** the latest Release is **v0.8.5**. It is a review-fix release on top of the previous release: it keeps scoped rule evidence and metadata, managed-block sync, reliable correction capture, and hybrid retrieval injection (2 resident + up to 3 dynamic rules) with deterministic ranking, session mute, and injection fingerprints, and fixes review findings in trigger counting and resident deduplication, cross-language whitespace normalization, Python 3.10 version-guard bypass, sync tag/file hit parity, CLI and prompt mute/unmute contracts (including session unmute feedback while globally muted and U+FEFF-safe command parsing), Codex Windows hook command probing, zero-rule fingerprint logging, and unchanged-scope hint wording. It requires Python 3.12-3.13 and includes 168 regression tests.

### Why rule memory exists

The repair protocol itself is stateless. Versions 0.3-0.5 added only the pieces needed to address concrete failures:

- **0.3 — approved rule memory:** repeated rework preferences were forgotten between sessions, so users had to restate them. Rules are now stored locally with `project` or `global` scope and become active only after explicit approval.
- **0.4 — safe candidates:** automatically saving every rework cue could turn a misread or one-off complaint into a permanent rule. Candidates stay `suggested`, never activate on their own, and the agent asks once after the repair.
- **0.5 — host adapters:** one host was not enough. Thin adapters and `ADAPTING.md` bring the same behavior to more hosts without splitting the local rule store.

## The behavior change

**Before:** You told the agent three times: never edit generated files, change the source instead. New session, same task — it edits the generated file again, apologizes, and promises to remember. It won't.

**After:** The first correction became a candidate rule; you approved it once. Next session it is loaded before work starts, and when the task touches generated files the rule is injected again:

```text
Approved rule on file: never edit generated files; change the source and rebuild.
Editing the source template instead, then regenerating.
```

Pressure Repair is designed to make models:

- Inspect the original goal and current deliverable instead of reacting to tone alone.
- Separate real defects from unsupported accusations.
- Preserve effective details that were not criticized.
- Repair one verifiable unit at a time when the work is complex or uncertain.
- Ask one high-value question instead of interrogating the user.
- State a real capability limit instead of pretending or retrying forever.

It does not make every model equally capable, remove the need for domain tools, or replace an agent's existing permissions and approval rules. It is not a film, image, writing, coding, or research production workflow.

Pressure Repair is primarily an in-session feedback-repair protocol. Its optional rule layer stores rule text locally with `project` (default) or `global` scope. Only explicitly approved rules become active. Stage B can store a candidate as `suggested` before approval, but that candidate is not active. The helper does not capture raw conversation transcripts, update model weights, or learn on its own.

## One package

Pressure Repair ships as one package:

- The complete `skills/pressure-repair/` folder contains the recovery protocol, domain checks, and the local rule helper.
- The plugin manifests and hooks under `.codex-plugin/`, `.claude-plugin/`, and `hooks/` load approved rules at session start. Stage B also listens to rework prompts and manages candidate suggestions.
- Host adapters under [`adapters/`](adapters/README.md) provide the same injection and listening on WorkBuddy, DSH, and Antigravity. All hosts share one local rule store: `~/.pressure-repair/rules.json`.

The old Core/Plus split is retired: there is one package and one behavior identity.

**Install only one form of the package.** Do not install both the plugin and a manual copy of the same skill. Plugin installation is required for automatic `SessionStart` and `UserPromptSubmit` hook behavior; a skill-only copy does not install those hooks.

## Install

For normal use, install the latest tagged Release. Use `main` only when testing
unreleased changes. Install **one** form for your host: a plugin/adapter (hooks
included) or a copy of `skills/pressure-repair/` (no automatic hooks). Do not
install both.

| Host | Recommended path | Status |
| --- | --- | --- |
| [Codex](#codex) | Plugin from this repository | Plugin install and hook smoke checks passed |
| [Claude Code](#claude-code) | Plugin or skill-only | Tested on Windows 2.1.353 with a DeepSeek-compatible endpoint |
| [WorkBuddy](adapters/workbuddy/README.md) | Adapter plugin | Tested on 5.13.2 |
| [DeepSeek Harness / DSH](adapters/dsh/README.md) | Adapter bundle + skill | Tested on 0.3.0-rc.4 |
| [Antigravity](adapters/antigravity/README.md) | Adapter plugin | Tested on 2.41.3; enabled by default |
| [Other hosts](#other-hosts) | Skill-only or `ADAPTING.md` | Depends on host events |

### Codex

#### Plugin: recommended, includes hooks

For the current v0.8.5 Release:

```bash
codex plugin marketplace add haikuist/pressure-repair --ref v0.8.5
codex plugin add pressure-repair@pressure-repair
codex plugin list
```

For unreleased `main`, replace `--ref v0.8.5` with `--ref main`. Start a new
Codex session after installation so the bundled skill and hooks load. The
marketplace uses `.agents/plugins/marketplace.json`, the plugin manifest is
`.codex-plugin/plugin.json`, and the hook configuration is
`hooks/codex-hooks.json`.

#### Skill-only: no automatic hooks

Copy the **complete** `skills/pressure-repair/` folder, preserving the folder name, to one of these locations:

- User scope: `~/.agents/skills/pressure-repair/`
- Current repository: `.agents/skills/pressure-repair/`

Example for a fresh user-scope installation on Windows PowerShell:

```powershell
New-Item -ItemType Directory -Force "$HOME\.agents\skills" | Out-Null
Copy-Item -Recurse "C:\path\to\pressure-repair\skills\pressure-repair" "$HOME\.agents\skills\pressure-repair"
```

Start a new Codex session after copying. This path provides the recovery
protocol and local rule helper, but does not install plugin hooks or load rules
automatically.

### Claude Code

> **Verification status — partially tested:** Claude Code 2.1.353 on Windows was tested against a DeepSeek-compatible endpoint (`deepseek-flash`; not an official subscription environment). Plugin installation, hook execution, and SessionStart injection passed; prompt-time rule injection and candidate extraction, disable/uninstall, other platforms, and official subscription models remain untested. The commands below remain the reference installation path.

#### Plugin from Git: includes hooks

Claude Code v2.1.337 or later can install a single-plugin repository directly. Type this command yourself in an interactive Claude Code terminal session:

```text
/plugin marketplace add haikuist/pressure-repair
/plugin install pressure-repair@pressure-repair
```

This installs the repository's current default branch at user scope and reloads plugins.  Verify installation from the shell:

```bash
claude plugin list
```

Start a new session after installation to run the `SessionStart` hook. The plugin uses `.claude-plugin/plugin.json` and `hooks/hooks.json`.

#### v0.8.5 Release archive: one-session plugin load

To test the exact v0.8.5 Release asset without a persistent installation:

```bash
claude --plugin-url "https://github.com/haikuist/pressure-repair/releases/download/v0.8.5/pressure-repair-0.8.5.zip"
```

`--plugin-url` loads the archive for that session only. It does not install the
plugin for future sessions.

#### Skill-only: no automatic hooks

Copy the **complete** `skills/pressure-repair/` folder, preserving the folder name, to one of these locations:

- User scope: `~/.claude/skills/pressure-repair/`
- Current project: `.claude/skills/pressure-repair/`

Example for a fresh user-scope installation on Windows PowerShell:

```powershell
New-Item -ItemType Directory -Force "$HOME\.claude\skills" | Out-Null
Copy-Item -Recurse "C:\path\to\pressure-repair\skills\pressure-repair" "$HOME\.claude\skills\pressure-repair"
```

Start a new Claude Code session after copying. This path provides the recovery
protocol and local rule helper, but does not install plugin hooks or load rules
automatically.

### WorkBuddy, DSH, Antigravity

Tested adapters ship in [`adapters/`](adapters/README.md). Each adapter
README has the exact install steps for its host:

- **WorkBuddy** (tested on 5.13.2): local-marketplace plugin in
  [`adapters/workbuddy/`](adapters/workbuddy/README.md). SessionStart
  injection and UserPromptSubmit candidate extraction. Hooks are an
  undocumented WorkBuddy capability; if a future version tightens this,
  the skill layer still works standalone.
- **DeepSeek Harness / DSH** (tested on 0.3.0-rc.4): Cordis bundle plus
  skill copy in [`adapters/dsh/`](adapters/dsh/README.md). Install through
  the DSH plugin manager; do not hand-edit the profile manifest. You can
  also paste the repository URL `https://github.com/haikuist/pressure-repair`
  directly into the plugin manager: the repository root declares `dsh.bundle`
  pointing at `adapters/dsh/cordis.patch.yml`.
- **Antigravity** (tested on 2.41.3): native plugin in
  [`adapters/antigravity/`](adapters/antigravity/README.md). It is enabled
  by default after installation and runs its bundled hook with a
  `python3`/`python` fallback, so no machine-specific hook path is needed.
  Use `agy plugin disable pressure-repair` if you want to keep it off.

### Other hosts

No shipped adapter? Give your agent [ADAPTING.md](ADAPTING.md). It is the
contract for adapting Pressure Repair to a new host: rule store format,
injection and candidate limits, ask-once behavior, marker verification,
and skill-only degradation when the host has no hook events.

### Post-install check

1. **Host sees the package:** run the host's plugin-list command (for example
   `codex plugin list` or `agy plugin list`). Confirm Pressure Repair is listed
   with the expected enabled state. Fresh Antigravity installs are enabled by
   default; keep it disabled if you intentionally disabled it.
2. **Run the helper diagnostics:** from the project root, run
   `python "<plugin>/skills/pressure-repair/scripts/repair_rules.py" doctor --project .`
   and `status --project .` (use `python3` where needed). `doctor` should report
   `"ok": true` and `"fail": 0`; a `hook_environment` warning is normal when
   run from a shell outside the host. All-zero counts are also normal in a fresh
   project: they mean no rules exist yet, not that installation failed.
   `doctor` and `status` were introduced in the 0.6 development line and are
   included from the v0.7.0 Release onward.
3. **Verify automatic loading in the host:** start a new host session with at
   least one approved rule in the project. The session should load it, and
   `context --project .` should show `loaded_count > 0` with a non-empty
   `context`.

### Ask your AI to install it

Give your AI the repository URL and your host. Unless you explicitly ask for
`main`, it should install the latest tagged Release:

```text
Read the pressure-repair repository and its README. Install one pressure-repair
package for my host: use the plugin or shipped adapter and its hooks on a
plugin-capable host, or copy the complete skills/pressure-repair folder on a
skill-only setup. If no adapter exists for my host, follow ADAPTING.md.
Use the latest tagged Release unless I explicitly ask for main. Do not install
both forms. Keep rules local. After installation, run the helper's doctor and
status commands when available and report any failed checks.
```

## Rule management quick reference

The helper is `skills/pressure-repair/scripts/repair_rules.py` inside the installed package. Run commands from the current project root; `--project` defaults to the current directory.

For plugin installations, replace the example path below with the actual plugin root reported by your host. For manual user-scope installations, the helper is normally under:

- Codex: `~/.agents/skills/pressure-repair/scripts/repair_rules.py`
- Claude Code: `~/.claude/skills/pressure-repair/scripts/repair_rules.py`

Bash setup:

```bash
RULES="/absolute/path/to/skills/pressure-repair/scripts/repair_rules.py"
```

PowerShell setup:

```powershell
$RULES = "C:\absolute\path\to\skills\pressure-repair\scripts\repair_rules.py"
```

The table uses Bash syntax. In PowerShell, use `python $RULES` instead of `python "$RULES"`. Use your installed Python 3.12 or 3.13 command (`python` or `python3`); Python 3.14 is not yet supported or tested.

| Action | Command |
| --- | --- |
| Show current project and rule-store summary | `python "$RULES" status` |
| Run installation diagnostics | `python "$RULES" doctor` |
| List rules for the current project | `python "$RULES" list` |
| List rules for every project | `python "$RULES" list --all` |
| Save an explicitly approved rule | `python "$RULES" add --when "rework affects a report section" --then "preserve verified evidence and revise only the defective section" [--scope project\|global] [--always]` |
| Approve a suggested candidate by ID | `python "$RULES" approve rule-... [--scope project\|global] [--when TEXT] [--then TEXT] [--always]` |
| Dismiss a suggested candidate by ID | `python "$RULES" dismiss rule-...` |
| Disable an approved rule by ID | `python "$RULES" disable rule-...` |
| Re-enable an approved rule by ID | `python "$RULES" enable rule-...` |
| Delete a rule after explicit user confirmation | `python "$RULES" delete rule-... --yes` |
| Preview the current project's session-start context | `python "$RULES" context` |
| Preview hybrid injection (2 resident + up to 3 dynamic) for a task context | `python "$RULES" retrieve [--prompt TEXT] [--file PATH] [--command SHELL] [--tag TAG] [--dry-run]` |
| Mute a rule for the current session without deleting it | `python "$RULES" mute rule-... once --session ID` |
| Clear a session mute | `python "$RULES" unmute rule-... [--session ID]` |
| Project approved rules into a managed block in `CLAUDE.md`, `AGENTS.md`, `.cursorrules`, or `.pressure-repair/RULES.md` | `python "$RULES" sync [--target NAME] [--tag TAG] [--file PATH] [--project-only] [--dry-run]` |

Add `--project "/path/to/project"` when you need to identify a project explicitly. Approving a rule or narrowing an existing rule to `project` scope rejects a rule owned by another project; run from that project or pass its path. `--global` is shorthand for `--scope global`. Global rules apply across projects and keep `project_id` as their originating project.

`status` and `doctor` were introduced in the 0.6 development line and are
included from the v0.7.0 Release onward.

`sync` projects the approved rules that apply to the current project (project-local
plus `global`; `--project-only` excludes global) into a managed block in an
existing `CLAUDE.md`, `AGENTS.md`, `.cursorrules`, or `.pressure-repair/RULES.md`.
It keeps at most five rules, ordered by `seen_count` then `last_triggered_at`;
rules whose `tags`/`file_globs` match `--tag`/`--file` context hints take the
priority slots. The block is delimited by `<!-- pressure-repair:start count=N
sha256=... -->` and `<!-- pressure-repair:end -->`; an unchanged `sha256` writes
nothing, a corrupt marker aborts with its line number, and a missing target is
created only when named with `--target`. Credentials and privacy data (tokens,
keys, emails, home paths, IPv4 addresses) are redacted with warnings instead of
blocking the write, `--dry-run` prints the planned diff without writing, and a
rule referenced by another rule's `supersedes` field is not projected. Projection
redacts complete private-key blocks (not just headers), Slack `xox`/`xapp` tokens,
and home paths including case-insensitive Windows paths and `/root`; `--dry-run`
redacts existing block secrets in its diff and performs no writes or store
migration. CR-only newline styles and exact leading BOM count are preserved, and
multi-target writes are prepared first with rollback on mid-batch failure.

Important command behavior:

- Get explicit approval before `add`; `add` creates an active `on` rule. `--scope project|global` sets its scope (default `project`), and `add --scope` on an existing matching rule updates that rule's scope (subject to owner-project checks for `project`). Optional metadata flags on `add`: repeatable `--tag`, repeatable `--file-glob`, and `--supersedes <rule-id>`.
- `add --always` marks a project-scoped red-line rule for one of the two resident slots. `retrieve` (alias `inject`) prints the hybrid resident/dynamic decision, ranking matches, and fingerprint without editing rules; `mute <rule-id> once --session ID` writes a session mute and leaves the rule and its history intact. `once` requires an explicit session id, and passing `--session` without `once` is rejected; `mute <rule-id>` without either is an explicit global mute. `unmute <rule-id>` clears all sessions unless `--session ID` is given. Each injection decision appends one minimal line such as `[pr: injected 2 rules: rule-..., rule-...]` (or `[pr: injected 0 rules]`) to `injection.log` beside the rule store.
- Use `approve` or `dismiss` for candidates. `approve --scope global` (or `--global`) promotes a candidate to global scope; `approve <id> --when ... --then ...` fills or corrects a candidate before it becomes active. `disable` and `enable` apply to approved rules, not to `suggested` or `dismissed` candidates. `add` never deletes or dismisses other suggested candidates.
- `delete` requires `--yes`; pass it only after the user has confirmed deletion.
- Disabled, dismissed, and deleted rules are not reactivated automatically.

## Use it with another workflow

Pressure Repair supplements domain-specific skills:

```text
Domain workflow creates or edits
→ user reports failure
→ Pressure Repair defines the bounded repair
→ domain workflow executes and verifies it
```

The domain skill continues to own technical production, rendering, tests, source checks, and other required steps. Pressure Repair decides what the failure means, what may change, what must be preserved, and when work returns to the domain workflow.

Example instruction:

```text
Use my writing workflow to make the document. When I reject the result or report a
repeated failure, apply pressure-repair to determine the minimum repair scope,
then return to the writing workflow to execute and verify it.
```

## When it activates

Use it only when a current deliverable or working context exists and feedback signals explicit rework, the same defect again, a failed previous repair, or a request to recheck the work.

Do not trigger it for ordinary local edits such as "make the title shorter."

## Approved and candidate rework rules

A rule is a short if-then statement with scope `project` (default) or `global`, stored locally by `skills/pressure-repair/scripts/repair_rules.py`. `project` rules apply only in their project; `global` rules apply across projects, with `project_id` recording the originating project. Legacy rules without a `scope` field default to `project`.

| Status | Meaning | Active? |
| --- | --- | --- |
| `on` | Explicitly approved rule | Yes |
| `off` | Approved but disabled rule | No |
| `suggested` | Candidate awaiting review; its text is stored locally | No |
| `dismissed` | Candidate rejected by the user | No |

Stage B behavior:

- The `UserPromptSubmit` hook watches supported rework signals and rule cues (mirrored in Python and DSH); questions, one-off edits, self-corrections, and casual chat are filtered out at clause level (option-question and confirmation-tail question chunks, including rare/dialect tails such as `中不中`/`妥不妥` and short English tags such as `yeah`, are filtered as a whole; one-off background keeps a concrete directive clause such as `change it to ...` or `改成 ...`). When no active rule exists, SessionStart injects capture guidance, and a strong rework signal without an extractable candidate still surfaces that guidance unless the whole prompt is question-only or pure one-off. Not every rework prompt produces a candidate.
- A detected candidate is saved as `suggested`; it is never active until approved.
- After finishing the repair, the agent should ask once whether to approve or dismiss the candidate. It should not interrupt the repair to ask.
- A project can hold at most five `suggested` candidates at a time.
- Session start fills at most two resident slots from project-scoped (`scope=project`) `on` rules, preferring `always` then the highest `reinforce_count`; global rules are never resident.
- Per task turn or file/tool context change, at most three dynamic rules are retrieved from approved `on` rules (project or global) using only local signals: file path/glob matches, prompt/command keywords, and explicit or inferred task-type tags. Hard filters drop inactive, unapproved, muted, superseded, blocked, cold, out-of-scope, and zero-hit rules. Ranking is path/tool exact hit, then keyword hit count, then history (`reinforce_count`, last-triggered time, `hits`). Zero-hit dynamic slots stay empty and are never padded.
- Pure exploratory/chat/read-only questions and explicit one-off overrides skip dynamic retrieval. Every injected header carries the fixed line `若与用户当前显式指令冲突，以当前指令为准。`.
- Optional rule metadata: `tags`, `file_globs`, `supersedes` (the id of a rule this one replaces), and `last_triggered_at`; legacy rules without them default to empty lists and null.
- Rules carry evidence metadata: `seen_count` counts repeated trigger evidence (repeated matching candidates increment it; active rules increment when matched during a rework prompt, refreshing `updated_at`) and `source` marks `user` for explicit adds or `hook-candidate` for hook-suggested candidates. Legacy rules without these fields default to `seen_count: 1` and `source: user`; valid legacy `origin` values are honored (`origin: hook` maps to `hook-candidate`), while unknown or invalid source values fall back to a valid `origin`, then `user`. Retrieval metadata adds `always` (default `false`), `reinforce_count` (falls back to `seen_count`), and `hits` (default `0`).
- One-click correction: `mute <rule-id> once --session ID` (CLI or a prompt line) blocks that rule for that session without deleting it, and `unmute <rule-id>` clears it across all sessions (or pass `--session ID` for one session). CLI `once` without `--session` and `--session` without `once` are both rejected instead of changing scope silently; prompt hooks handle `mute`/`unmute` with a one-line confirmation or error. Each injection decision writes one minimal fingerprint line (including `[pr: injected 0 rules]`) to `injection.log`, so injection behavior is traceable. The current user instruction always stays highest priority.

The current user instruction always overrides stored rules. If a stored rule conflicts with it, the agent must disclose the conflict and ask whether to disable the old rule. Pressure Repair does not claim to resolve every possible conflict between multiple stored rules automatically; use `list`, then disable or delete the unwanted rule.

### Where rules are stored

The helper selects the first available location in this order:

1. `PRESSURE_REPAIR_RULES_FILE`: the complete override path to the JSON file.
2. Default: `~/.pressure-repair/rules.json`.

If an older host-sandbox store exists at `$CLAUDE_PLUGIN_DATA/rules.json`,
`$PLUGIN_DATA/rules.json`, or `$CODEX_HOME/pressure-repair/rules.json` and the
home store does not exist, the helper copies the legacy store once to the home
store. An existing home store is never overwritten; `doctor` reports detected
legacy stores.

The store contains rule text, project identity, scope (`project` or `global`), status, source (`user` or `hook-candidate`, mirrored in `origin`), evidence/retrieval metadata (`seen_count`, `always`, `reinforce_count`, `hits`), optional metadata (`tags`, `file_globs`, `supersedes`, `last_triggered_at`), and timestamps. `seen_count` is coerced identically in Python and JS (ASCII decimal strings, integer truncation, safe-integer bound; invalid/out-of-range values fall back to 1). `project_id` is the originating project for global rules. On Stage B this includes inactive candidate text. It does not contain raw conversation transcripts. Session mutes are stored separately in `session-mutes.json` beside the store, and injection fingerprints in `injection.log`. The helper does not filter rule text by content type.

The helper requires Python 3.12-3.13 (minimum 3.12; Python 3.14 is not yet supported or tested) and uses only the Python standard library and local files. No database, network call, model training, or third-party package is required.

## Validation status

Experimental. Public validation records were removed from `main`; consult each version's Release notes for its recorded scope, and see [docs/tested-environments.md](docs/tested-environments.md) for the lightweight host checklist. This README does not claim independent cross-model validation or equal effectiveness across models.

The stability boundary planned for 1.0 is defined in
[docs/1.0-contract.md](docs/1.0-contract.md). It is a development contract, not
a claim that 1.0 has shipped.

## Trial feedback

If you try Pressure Repair, please share what actually happened in
[GitHub Issues](https://github.com/haikuist/pressure-repair/issues) —
including cases where it did not help. Please include:

- which host you used (for example Codex, Claude Code, WorkBuddy, DSH, or Antigravity);
- which version you installed;
- whether approved rules took effect (loaded at session start, suggested on rework prompts), and what you observed;
- if possible, a minimal synthetic example and relevant `doctor` output.

Do not paste private conversations, secrets, or personal files. This is a
trial-feedback entry point, not a claim of effectiveness.

## Repository contents

- [`skills/pressure-repair/SKILL.md`](skills/pressure-repair/SKILL.md): recovery protocol, domain checks, and approved-rule behavior.
- [`skills/pressure-repair/scripts/repair_rules.py`](skills/pressure-repair/scripts/repair_rules.py): local rule storage, file locking, candidate handling, hook context, and `status`/`doctor` diagnostics.
- [`skills/pressure-repair/agents/openai.yaml`](skills/pressure-repair/agents/openai.yaml): Skill UI metadata.
- [`.codex-plugin/plugin.json`](.codex-plugin/plugin.json), [`.claude-plugin/plugin.json`](.claude-plugin/plugin.json), and [`hooks/codex-hooks.json`](hooks/codex-hooks.json): plugin packaging and hooks.
- [`adapters/`](adapters/README.md): tested WorkBuddy, DSH, and Antigravity adapters sharing `~/.pressure-repair/rules.json`.
- [`ADAPTING.md`](ADAPTING.md): self-adaptation contract for hosts without a shipped adapter.
- [`docs/tested-environments.md`](docs/tested-environments.md): lightweight host compatibility checklist.
- [`docs/1.0-contract.md`](docs/1.0-contract.md): stability contract and gates for reaching 1.0.
- [`tests/`](tests/test_pressure_repair.py): standard-library regression tests for the local rule helper.
- [`scripts/validate_release.py`](scripts/validate_release.py) and [`.github/workflows/ci.yml`](.github/workflows/ci.yml): release validation (JSON, version consistency, README local links) and Windows/macOS/Linux CI.
- [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md): third-party notices and license references.
- [`docs/maintainer-iteration.md`](docs/maintainer-iteration.md): maintenance and release guidance.

## License

[MIT](LICENSE)
