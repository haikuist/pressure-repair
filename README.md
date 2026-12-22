# Pressure Repair

[中文](README.zh-CN.md) · [English](README.md)

[![CI](https://github.com/hchengrui9-del/pressure-repair/actions/workflows/ci.yml/badge.svg)](https://github.com/hchengrui9-del/pressure-repair/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/hchengrui9-del/pressure-repair?display_name=tag)](https://github.com/hchengrui9-del/pressure-repair/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3](https://img.shields.io/badge/python-3-blue.svg)](skills/pressure-repair/scripts/repair_rules.py)
[![Status: experimental](https://img.shields.io/badge/status-experimental-orange.svg)](https://github.com/hchengrui9-del/pressure-repair)

[![pressure-repair](https://github-readme-stats.vercel.app/api/pin/?username=hchengrui9-del&repo=pressure-repair&theme=dark&hide_border=true)](https://github.com/hchengrui9-del/pressure-repair)
**Human-approved, local, zero-LLM-cost harness memory for rework recovery.**

Pressure Repair is a harness around the model, not another model in the loop: a feedback-repair layer for any AI workflow that turns user dissatisfaction into one evidence-based, minimal-scope repair instead of digging in or throwing away the parts that already work.

When an agent is rejected, it should not rewrite everything or keep defending the same output. It should find the real problem first, fix only what needs fixing, and keep what was already right.

Here, "harness" means the guardrails around the model: no extra model call to decide what to remember, no embedding search, and no background rewriting of your setup. A deterministic local helper stores short, project-scoped rule text and loads it back under fixed limits.

### The approval gate is the design

- **Nothing activates on its own.** A detected rework candidate is saved as `suggested` and stays inactive until you explicitly approve it. Dismissed, disabled, and deleted rules never come back by themselves.
- **Bounded context.** A new session loads at most five approved rules; a rework prompt injects at most three relevant ones. Approved text does not grow into an unbounded memory dump.
- **Your current instruction wins.** If a stored rule conflicts with what you just asked, the agent must disclose the conflict and ask whether to disable the old rule.
- **Deterministic, auditable, no extra model calls.** The helper uses only Python's standard library and local files. No LLM call is spent writing, merging, or retrieving rules, and every rule has a status and origin you can inspect with `list`, then disable or delete.

That is the line between this and its neighbours. Memory layers that absorb observations automatically can drift without anyone signing off on the change. Harness frameworks that edit configuration on their own change the ground rules while you are mid-task. Pressure Repair keeps memory deliberately plain: human-approved text, stored locally, loaded under a cap, with no implicit drift.

> **Version note:** the latest Release is **v0.8.1**. It fixes cross-host path/number/case-folding parity, locks Python legacy migration inside the shared lock, adds stale-lock reclaim protection, private opt-in debug logs, async DSH lock waits, tighter rework signals with a full-queue reminder, aligned Codex/WorkBuddy hook probes, and 55 regression tests; it includes the previous release's data-safety work and `doctor`/`status` diagnostics. Core skill behavior is unchanged from v0.5.2.

### Why rule memory exists

The repair protocol itself is stateless. Versions 0.3-0.5 added only the pieces needed to address concrete failures:

- **0.3 — approved rule memory:** repeated rework preferences were forgotten between sessions, so users had to restate them. Rules are now stored locally per project and become active only after explicit approval.
- **0.4 — safe candidates:** automatically saving every rework cue could turn a misread or one-off complaint into a permanent rule. Candidates stay `suggested`, never activate on their own, and the agent asks once after the repair.
- **0.5 — host adapters:** one host was not enough. Thin adapters and `ADAPTING.md` bring the same behavior to more hosts without splitting the local rule store.

## The behavior change

**Before:** A user says section 3 of a report is off topic. The model apologizes, rewrites the whole report, and accidentally removes its strongest verified evidence.

**After:**

```text
The mismatch is in section 3, not the evidence table or section 2. I will revise
only section 3, preserve the verified data, and deliver the revised section first.
```

Pressure Repair is designed to make models:

- Inspect the original goal and current deliverable instead of reacting to tone alone.
- Separate real defects from unsupported accusations.
- Preserve effective details that were not criticized.
- Repair one verifiable unit at a time when the work is complex or uncertain.
- Ask one high-value question instead of interrogating the user.
- State a real capability limit instead of pretending or retrying forever.

It does not make every model equally capable, remove the need for domain tools, or replace an agent's existing permissions and approval rules. It is not a film, image, writing, coding, or research production workflow.

Pressure Repair is primarily an in-session feedback-repair protocol. Its optional rule layer stores project-scoped rule text locally. Only explicitly approved rules become active. Stage B can store a candidate as `suggested` before approval, but that candidate is not active. The helper does not capture raw conversation transcripts, update model weights, or learn on its own.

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

For the current v0.8.1 Release:

```bash
codex plugin marketplace add hchengrui9-del/pressure-repair --ref v0.8.1
codex plugin add pressure-repair@pressure-repair
codex plugin list
```

For unreleased `main`, replace `--ref v0.8.1` with `--ref main`. Start a new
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
/plugin install hchengrui9-del/pressure-repair
```

This installs the repository's current default branch at user scope and reloads plugins.  Verify installation from the shell:

```bash
claude plugin list
```

Start a new session after installation to run the `SessionStart` hook. The plugin uses `.claude-plugin/plugin.json` and `hooks/hooks.json`.

#### v0.8.1 Release archive: one-session plugin load

To test the exact v0.8.1 Release asset without a persistent installation:

```bash
claude --plugin-url "https://github.com/hchengrui9-del/pressure-repair/releases/download/v0.8.1/pressure-repair-0.8.1.zip"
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
  the DSH plugin manager; do not hand-edit the profile manifest.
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

The table uses Bash syntax. In PowerShell, use `python $RULES` instead of `python "$RULES"`. Use your installed Python 3 command (`python` or `python3`).

| Action | Command |
| --- | --- |
| Show current project and rule-store summary | `python "$RULES" status` |
| Run installation diagnostics | `python "$RULES" doctor` |
| List rules for the current project | `python "$RULES" list` |
| List rules for every project | `python "$RULES" list --all` |
| Save an explicitly approved rule | `python "$RULES" add --when "rework affects a report section" --then "preserve verified evidence and revise only the defective section"` |
| Approve a suggested candidate by ID | `python "$RULES" approve rule-...` |
| Dismiss a suggested candidate by ID | `python "$RULES" dismiss rule-...` |
| Disable an approved rule by ID | `python "$RULES" disable rule-...` |
| Re-enable an approved rule by ID | `python "$RULES" enable rule-...` |
| Delete a rule after explicit user confirmation | `python "$RULES" delete rule-... --yes` |
| Preview the current project's session-start context | `python "$RULES" context` |

Add `--project "/path/to/project"` when you need to identify a project explicitly. Rule-changing commands reject a rule owned by another project; run them from that project or pass its path.

`status` and `doctor` were introduced in the 0.6 development line and are
included from the v0.7.0 Release onward.

Important command behavior:

- Get explicit approval before `add`; `add` creates an active `on` rule.
- Use `approve` or `dismiss` for candidates. `disable` and `enable` apply to approved rules, not to `suggested` or `dismissed` candidates.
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

A rule is a short, project-scoped if-then statement stored locally by `skills/pressure-repair/scripts/repair_rules.py`.

| Status | Meaning | Active? |
| --- | --- | --- |
| `on` | Explicitly approved rule | Yes |
| `off` | Approved but disabled rule | No |
| `suggested` | Candidate awaiting review; its text is stored locally | No |
| `dismissed` | Candidate rejected by the user | No |

Stage B behavior:

- The `UserPromptSubmit` hook watches supported rework signals and rule cues. Not every rework prompt produces a candidate.
- A detected candidate is saved as `suggested`; it is never active until approved.
- After finishing the repair, the agent should ask once whether to approve or dismiss the candidate. It should not interrupt the repair to ask.
- A project can hold at most five `suggested` candidates at a time.
- A new session loads at most five `on` rules for the current project.
- During a rework prompt, the hook surfaces at most three relevant `on` rules in addition to any candidate.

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

The store contains rule text, project identity, status, origin, seen count, and timestamps. On Stage B this includes inactive candidate text. It does not contain raw conversation transcripts. The helper does not filter rule text by content type.

The helper uses only the Python 3 standard library and local files. No database, network call, model training, or third-party package is required.

## Validation status

Experimental. Public validation records were removed from `main`; consult each version's Release notes for its recorded scope, and see [docs/tested-environments.md](docs/tested-environments.md) for the lightweight host checklist. This README does not claim independent cross-model validation or equal effectiveness across models.

The stability boundary planned for 1.0 is defined in
[docs/1.0-contract.md](docs/1.0-contract.md). It is a development contract, not
a claim that 1.0 has shipped.

## Trial feedback

If you try Pressure Repair, please share what actually happened in
[GitHub Issues](https://github.com/hchengrui9-del/pressure-repair/issues) —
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
