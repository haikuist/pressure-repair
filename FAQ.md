# Pressure Repair FAQ and Rework Examples

[中文](FAQ.zh-CN.md) · [English](FAQ.md)

This document describes the v0.8.4 behavior, including Stage B candidate hooks and the WorkBuddy, DSH, and Antigravity adapters (see `adapters/` and `ADAPTING.md`). Examples illustrate expected behavior; they are not fixed scripts or guaranteed model wording.

## FAQ

### 1. Where are rules stored?

The helper uses the first available location in this order:

| Priority | Environment variable | Rule file |
| --- | --- | --- |
| 1 | `PRESSURE_REPAIR_RULES_FILE` | The exact JSON file path in this variable |
| 2 | Not set | `~/.pressure-repair/rules.json` |

The home store is the only default and every shipped host reads and writes that same file. Host sandbox directories exposed through `PLUGIN_DATA`, `CLAUDE_PLUGIN_DATA`, or `CODEX_HOME` are never used as rule store locations, so a rule written on first run is not stranded in a host-specific directory. The WorkBuddy and Antigravity adapters pin their hooks to the same home path; the DSH adapter uses the same override variable and falls back to the same home path. If a legacy store exists at one of those host sandbox paths and the home store does not, the helper copies it once to the home store; an existing home store is never overwritten.

Rules are project-scoped. The project identity is derived from the nearest Git root when one is found; otherwise it is derived from the current path. On Windows and macOS (default case-insensitive filesystems), the canonical project path is case-folded before the project ID is generated.

### 2. What data does the rule store contain?

It contains rule text, project ID and name, status, scope (`project` or `global`), source (`user` or `hook-candidate`, mirrored in the legacy `origin` alias), seen count (trigger evidence), optional metadata (`tags`, `file_globs`, `supersedes`, `last_triggered_at`), and timestamps. On Stage B, rule text can include an inactive `suggested` candidate before approval.

It does not contain raw conversation transcripts. The helper does not filter rule text by content type. It does not update model weights, train a model, or learn autonomously.

### 3. How do I list rules?

You can ask the agent to list current-project rules or candidates. The direct CLI is available in every installation form.

Set the helper path once in Bash:

```bash
RULES="/absolute/path/to/skills/pressure-repair/scripts/repair_rules.py"
```

Or in PowerShell:

```powershell
$RULES = "C:\absolute\path\to\skills\pressure-repair\scripts\repair_rules.py"
```

Run from the project root. The commands below use Bash syntax; in PowerShell, use `python $RULES`.

```bash
python "$RULES" list
python "$RULES" list --all
```

- `list` shows the current project only.
- `list --all` shows every project in the same store.
- Each result includes the rule ID and status needed by later commands.

### 4. How do I disable and re-enable a rule?

```bash
python "$RULES" disable rule-...
python "$RULES" enable rule-...
```

Replace `rule-...` with the actual ID from `list`.

`disable` changes an approved rule from `on` to `off`; the record remains in the store but is not injected as an active rule. `enable` changes it back to `on`. These commands are only for approved rules. For `suggested` or `dismissed` candidates, use `approve` or `dismiss` as appropriate.

Disabling a rule is different from disabling the whole host plugin. It does not uninstall Pressure Repair or stop its recovery protocol.

### 5. How do I delete a rule?

First list the rule and confirm its ID. After the user explicitly approves deletion:

```bash
python "$RULES" delete rule-... --yes
```

Without `--yes`, the helper refuses deletion. Deleted rules do not reappear automatically. Disable a rule instead when you may want to use it again later.

### 6. How do I approve or dismiss a Stage B candidate?

List current-project rules, find the entry whose status is `suggested`, review its exact text, then run one of:

```bash
python "$RULES" approve rule-...
python "$RULES" dismiss rule-...
```

- `approve` changes the candidate to `on`; only then can it be loaded as an approved rule.
- `dismiss` changes it to `dismissed`; it remains inactive and a matching dismissed candidate is suppressed if detected again.
- A candidate never becomes active merely because the hook detected or repeated it.

If the wording is wrong, provide corrected wording. There is no `edit` subcommand; after explicit confirmation, the agent saves the corrected rule with `add`.

### 7. Why did a rework prompt not create a candidate?

This is normal. Stage B does not turn every complaint into a rule.

Possible reasons:

- The prompt did not match the supported rework signals and rule cues.
- The clause was meta-feedback such as a request not to explain, rather than a reusable rule.
- A matching approved, active, or suggested rule already exists.
- A matching dismissed candidate suppresses the suggestion.
- The project already has five `suggested` candidates.

The current repair should continue regardless of whether a candidate is created.

### 8. What happens when a stored rule conflicts with my current instruction?

Your current instruction wins. The agent must disclose the conflict and ask whether to disable the old rule. It must not silently follow the stored rule or silently overwrite your new requirement.

Example: an old rule says to preserve an API response shape, but you explicitly request a breaking response-shape change now. The agent follows the new instruction, identifies the conflict, and asks whether to disable the old rule.

For conflicts between multiple stored rules, Pressure Repair does not claim complete automatic resolution. Inspect them with `list`, then disable or delete the unwanted rule.

### 9. Can I manage a rule from another project?

`list --all` can display it, but status-changing and deletion commands reject a rule owned by another project. Run the command from that project or add its path explicitly:

```bash
python "$RULES" list --project "/path/to/project"
python "$RULES" disable rule-... --project "/path/to/project"
```

### 10. How many rules are loaded?

On Stage B:

- At most two resident project-scoped (`scope=project`) `on` rules load at session start, preferring `always` then the highest `reinforce_count`; global rules are dynamic-only.
- Per task turn or file/tool context change, at most three dynamic `on` rules (project or global) are retrieved using path/glob, keyword, and tag signals. Zero-hit slots stay empty.
- Every injected header includes `若与用户当前显式指令冲突，以当前指令为准。`; each injection writes one minimal `[pr: injected N rules: ...]` line to `injection.log`. `mute <rule-id> once` blocks a rule for the current session without deleting it.
- At most five `suggested` candidates are stored per project at once.

Older active rules beyond the session-start limit remain saved; the helper reports how many were not loaded in the generated context.

### 11. Does a skill-only copy provide automatic cross-session loading?

No. The JSON store and CLI still work when invoked, but a skill-only copy does not install the plugin's `SessionStart` and `UserPromptSubmit` hooks. Install the plugin for automatic session-start loading, candidate detection, and prompt-time rule injection.

### 12. Does Pressure Repair replace my coding, writing, research, or design workflow?

No. It is a recovery layer. It decides what failed, what may change, what must be preserved, and when to return to the domain workflow. The domain workflow still owns production mechanics and verification.

## Rework examples

### Example 1: A report section is wrong, and the user approves a candidate

**Context:** A report contains a verified evidence table, an approved section 2, and a section 3 that drifts from the requested question.

**User feedback:**

```text
This is still wrong. Keep the verified evidence table and section 2; only revise
section 3. Do not rewrite the whole report next time.
```

**Expected repair:**

1. Recheck the original question and section 3 against the evidence.
2. Identify the defect in section 3 rather than treating the whole report as failed.
3. Preserve the evidence table and section 2.
4. Revise section 3 and check its claims against the verified evidence.
5. Return the revised section for verification.

On Stage B, the prompt contains both a rework signal and reusable rule cues. The hook may save text such as “keep the verified evidence table and section 2; only revise section 3” as `suggested`. That candidate is not active during the repair.

After completing the repair, the agent should ask once whether to approve or dismiss it. If the user approves:

```bash
python "$RULES" list
python "$RULES" approve rule-...
```

The second command uses the actual candidate ID from `list`. A later session can then load the rule as `on`, subject to the hybrid budget of two resident rules at session start plus up to three dynamically retrieved rules per task turn.

### Example 2: A new instruction conflicts with an old coding rule

**Context:** An API change already improved query performance. A previously approved project rule says: “When repairing the list API, preserve the existing pagination response shape.” The latest request explicitly requires a pagination contract change because the current contract skips items.

**User feedback:**

```text
The pagination fix did not fix the skipped items. Change the response contract to
include a stable cursor, but keep the query optimization and unrelated endpoints.
```

**Expected repair:**

1. Reproduce the skipped-item behavior and inspect the current cursor/offset logic.
2. State that the new request conflicts with the old “preserve the response shape” rule.
3. Follow the current instruction and ask whether to disable that old rule.
4. Change only the pagination contract and its direct consumers.
5. Preserve the query optimization and unrelated endpoints.
6. Run focused pagination and compatibility checks; do not claim unrun tests passed.

After confirmation, disable the old rule:

```bash
python "$RULES" disable rule-...
```

This is not automatic rule evolution. It is an explicit user-directed rule change after a disclosed conflict.

### Example 3: A mobile layout needs a bounded repair, and the user dismisses a candidate

**Context:** A desktop layout is approved. After a change, the mobile navigation overlaps the page title at a narrow viewport.

**User feedback:**

```text
You broke it again. Keep the desktop layout and colors; only fix the mobile
navigation overlap. Never change the desktop header for this issue.
```

**Expected repair:**

1. Inspect the mobile navigation and title at the affected viewport.
2. Limit the CSS change to the mobile navigation and direct layout dependencies.
3. Preserve the approved desktop layout, colors, and unrelated components.
4. Verify the affected narrow viewport and check that the desktop header did not change.

The hook may suggest “keep the desktop layout and colors; only fix the mobile navigation overlap” or a related extracted clause. If the user considers it too task-specific to reuse, dismiss it after listing the candidate:

```bash
python "$RULES" list
python "$RULES" dismiss rule-...
```

Dismissing affects the candidate record only; it does not undo the completed layout repair.
