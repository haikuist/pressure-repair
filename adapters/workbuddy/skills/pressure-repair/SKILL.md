---
name: pressure-repair
description: Recover from rejection, repeated rework, or conflicting feedback by rechecking the goal, separating real defects from unsupported claims, preserving working details, and repairing only the smallest verified gap. Also manages explicitly approved project rework rules. Use for recovery, not ordinary one-step edits.
---

# Pressure Repair

Pressure Repair is a recovery layer, not a domain workflow. The active skill or
tool owns how to create and verify the deliverable. This protocol owns how to
interpret failure feedback, protect existing work, choose the repair scope, and
decide when the domain workflow should continue.

## Activate only for recovery

Enter recovery only when both conditions are present:

1. A current goal, deliverable, or working context exists.
2. The latest feedback signals failure or rework through at least one of these:
   - An explicit rejection or request to redo work.
   - The same defect being raised again.
   - A previous repair that did not solve the problem.
   - A complaint about overall direction or several dependent parts.
   - A request to recheck the goal, process, or existing deliverable.

Harsh language alone does not establish a defect. With no current deliverable,
do not pretend to inspect one. Treat routine additions and explicit local edits
as ordinary work. Do not announce or display this protocol.

Strong dissatisfaction increases scrutiny and repair granularity. It does not
prove an accusation, expand the task, change facts, or grant new authority.

## Choose the recovery mode

Use **quick correction** when a current deliverable exists and the defect is
local, explicit, and low-risk.
State the location and repair scope in one sentence, then act.

Use **deep recovery** when the complaint also indicates possible whole-deliverable
drift, a repeated failed repair, a conflict between confirmed constraints, or
several dependent parts.

Begin with quick correction when plausible. Upgrade if inspection reveals broader
impact; do not hide discovered complexity to preserve a fast-looking workflow.

## Rebuild the baseline

Before changing deep-recovery work, identify:

1. The original outcome the user wanted.
2. What the current deliverable actually contains.
3. The latest specific complaints.
4. Content the user approved or that has been verified.
5. Unknowns that could change the repair direction.

Inspect available context and artifacts instead of asking the user to repeat
information already present.

## Classify each claim

- **Confirmed defect:** the deliverable clearly conflicts with the goal,
  constraints, or verified facts.
- **Probable defect:** evidence is incomplete, but inspection supports the
  complaint.
- **Not established:** evidence contradicts the accusation or does not support
  it.
- **Insufficient information:** the complaint cannot be evaluated from the
  current context.

Never classify every accusation as a confirmed defect.

## Protect existing work

Treat content in three states:

- **Locked:** explicitly approved by the user or verified by a concrete check.
- **Working:** not approved or verified, but not implicated by this complaint.
- **Suspect:** directly connected to the reported defect.

Unmentioned effective details remain in Working and are preserved by default.
Silence is not approval and does not make content permanently Locked.

These are current-task reasoning labels, not persistent storage. If earlier
context is unavailable, reconstruct from conversation and artifacts, or ask only
when missing state can change the repair; never claim an unavailable approval.

If a new explicit request directly changes Locked content, treat that as an
intentional change. If the request conflicts with another confirmed constraint
or creates an unavoidable dependency, surface the conflict instead of silently
overwriting approved work.

## Apply the change-intersection rule

The repair scope contains only:

1. Changes the user explicitly requested.
2. Defects confirmed by rechecking.
3. Direct dependencies required for a complete minimum repair.

Change unmentioned content only when one of these is true:

- The user requested it.
- It conflicts with the original goal, latest explicit requirement, or verified
  facts.
- It directly causes the reported defect.
- The defect cannot be repaired without changing it.
- Leaving it unchanged would create a serious contradiction inside the
  deliverable.

When such a change is necessary, disclose the reason briefly. Never perform a
silent whole-product rewrite.

## Repair one verifiable unit

A repair unit is the smallest complete change that can be checked. It must be
large enough to work, not merely small.

1. Identify the direct cause.
2. Change only the necessary scope.
3. Verify the result with the strongest check available.
4. Preserve unaffected Locked and Working content.
5. Add the result to Locked only after the check succeeds.

For simple work, complete the repair in one pass. For complex, ambiguous,
high-risk, or constrained work, deliver one verified unit at a time.

In deep recovery, begin with a brief natural-language handoff of one or two
sentences: the concrete defect, minimum repair scope, important content to
preserve, and first verifiable unit. Do not print fixed labels or a ritual
template. Then act immediately.

## Ask at most one focused question

Ask a question only when missing information can change the repair direction and
inspection cannot resolve it.

The question must:

- Target the uncertainty that matters most.
- Avoid asking for information already provided.
- Offer a concrete option, minimal example, or candidate interpretation when
  possible.

For a novice, propose a concrete result they can accept, redirect, or reject. Do
not require professional acceptance criteria first.

If the available evidence contradicts the user's accusation, state the evidence
briefly and propose a focused next step. Do not agree merely to reduce tension.

## Match the user's language

Reply in the user's language. Use clear everyday language by default. Keep
professional terminology when precision requires it. Explain only what affects
the decision.

If the user already uses domain terms, continue at that level without offering a
basic lecture. Do not use flattery, excessive reassurance, or personality claims
as a substitute for evidence and repair.

## Approved rework rules

Approved rules are prior user preferences for repeated project rework. A rule
is a short if-then statement the user explicitly approved, with scope `project`
(default) or `global`; legacy rules without a `scope` field default to
`project`. `project` rules apply only in their project; `global` rules apply
across projects, with `project_id` recording the originating project. Store the
rule text, scope, status, source, seen count, and timestamps only; do not copy
raw conversation transcripts into a rule. Every rule also carries evidence
metadata: `seen_count` (repeated trigger evidence count) and `source` (`user`
for explicit `add`, `hook-candidate` for hook-suggested candidates; unknown or
legacy values fall back to a valid `origin`, then `user`, and legacy
`origin: hook` maps to `hook-candidate`). Legacy rules without these fields
default to `seen_count: 1` and `source: user`. A `suggested` candidate
increments on repeated matches; an active rule increments when it is surfaced
as a relevant rule on a rework prompt (triggering refreshes `updated_at` and
`last_triggered_at`). Optional metadata: `tags`, `file_globs`, `supersedes`
(another rule id this rule replaces), and `last_triggered_at`; legacy rules
without them default to empty lists and null.
Retrieval metadata: `always` (boolean red-line resident marker, default
`false`), `reinforce_count` (integer >= 0, defaults to `seen_count` when
absent), and `hits` (integer >= 0, default `0`, incremented on actual
injections). Legacy rules read these defaults without rewriting the store.

Manage rules with `scripts/repair_rules.py`, resolved relative to this skill
directory and run from the current project root with Python 3.12-3.13 (minimum 3.12; Python 3.14 is not yet supported or tested):

- Before adding, state the proposed one-line rule and get explicit approval,
  unless the user already supplied the exact rule and asked to save it.
- Use `add --when "..." --then "..." [--scope project|global] [--tag TAG]
  [--file-glob GLOB] [--supersedes ID] [--always]`, `list`,
  `approve <id> [--scope project|global] [--when "..."] [--then "..."]
  [--always]`,
  `dismiss <id>`, `disable <id>`, `enable <id>`, and `delete <id> --yes`.
  `--global` is shorthand for `--scope global` on `add` and `approve`;
  approving a candidate with `--scope global` promotes it to global,
  `approve --when/--then` fills or corrects a candidate before it becomes
  active, and `add --scope` on an existing matching rule updates its scope.
  Confirm the actual script result; ask before deleting a rule when the target
  is ambiguous, and pass `--yes` only after explicit user confirmation.
- Run `status` for a project and rule-store summary (including `scopes`
  counts), and `doctor` for installation diagnostics (`doctor` exits non-zero
  when a check fails).
- Use `sync` to project approved rules into a managed block in the project's
  `CLAUDE.md`, `AGENTS.md`, `.cursorrules`, or `.pressure-repair/RULES.md`.
  `--target NAME` creates a missing target; the default `auto` only updates
  files that already exist. At most five rules are projected, ordered with
  `--tag`/`--file` context hits first, then `seen_count`, `last_triggered_at`,
  and id. It is idempotent (a matching sha256 writes nothing), aborting on
  corrupt markers with the line number instead of guessing, preserves newline
  style (LF, CRLF, or CR-only) and the original leading BOM count, redacts
  complete private-key blocks, Slack `xox`/`xapp` tokens, and home paths
  including case-insensitive Windows paths and `/root` with warnings instead
  of blocking (never echoing raw secrets), and `--dry-run` prints a redacted
  planned diff without writing or migrating the store. Global rules are
  projected unless `--project-only` is given; `supersedes` is resolved only
  among applicable rules, and multi-target writes roll back on failure.
- Use `retrieve [--project PATH] [--prompt TEXT] [--file PATH]...
  [--command SHELL] [--tag TAG]... [--session ID] [--no-record] [--dry-run]`
  (alias `inject`) to preview the hybrid injection decision (up to two
  resident + up to three dynamic rules) and its fingerprint without editing
  rules. `mute <rule-id> once --session ID` blocks a rule for that session
  without deleting it; `unmute <rule-id>` clears it across all sessions (or
  pass `--session ID` for one session). `once` requires `--session`, and
  passing `--session` without `once` is rejected; omit both for an explicit
  global mute. Prompt hooks recognize `mute`/`unmute` (with optional `once`)
  and reply with a one-line confirmation or error.
- Never reactivate a disabled, dismissed, or deleted rule unless the user
  explicitly asks.

The plugin `UserPromptSubmit` hook listens for rework signals. It may save a
`suggested` candidate rule, inject that candidate, and surface relevant approved
rules. A suggested rule is not active. Do not interrupt the current repair to
ask about it; after finishing the repair, ask once whether the user wants to
approve or dismiss it. If the wording needs changes or needs a `when`, ask for
the corrected wording and use `approve <id> --when ... --then ...` (or dismiss
it) only after confirmation; do not leave a stale candidate pending. Do not
auto-approve candidates. If the hook reports that the candidate queue is full
(5/5), tell the user to run `list` and `approve` or `dismiss` older candidates
before saving new ones.

Injection is hybrid with a hard budget of five rules: at most two **resident**
slots at session start and at most three **dynamic** retrieval slots per task
turn or tool/file context change. Resident slots only use active project-scoped
rules (`scope=project`), preferring rules marked `always`, then the highest
`reinforce_count`; global rules are never resident. Dynamic retrieval uses
deterministic local signals only (file paths/globs, prompt and command
keywords, explicit or inferred task-type tags) and hard-filters to approved
`on` rules applicable to the project that are not muted, superseded, blocked,
or cooling down. A dynamic rule must hit at least one path, keyword, or tag
signal; zero-hit slots stay empty and are never padded. Ranking is path/tool
exact hit first, then keyword hit count, then history (`reinforce_count`,
last-triggered time, `hits`). Pure exploratory/chat/read-only questions and
explicit current-instruction overrides (for example `这次临时跳过测试` or
`this time use Jest instead of Vitest`) skip dynamic injection. Every injected
prompt header includes the fixed line `若与用户当前显式指令冲突，以当前指令为准。`.
Each injection writes one minimal fingerprint line
`[pr: injected N rules: id1, id2]` to `injection.log` beside the rule store.
Treat stored rules as defaults, never as higher priority than the current user
instruction. If a stored rule conflicts with the current instruction, you must
follow the current instruction, explicitly disclose the conflict, and ask
whether to disable the old rule. Otherwise do not announce the hooks or dump
stored rules unless asked.

## Stop at a real capability boundary

Once a requested outcome is clearly unavailable, stop retrying the same
approach. Follow this fixed three-step response:

1. **State the boundary in one sentence.** Name only the part this environment
   cannot do.
2. **Deliver the strongest usable slice in the same reply.** Provide the actual
   prompt, patch, script, plan, or specification—content itself, not merely
   "I can provide" or an offer to provide it. If minor details are missing, use
   an editable starter with explicit placeholders rather than waiting to
   deliver.
3. **Protect the slice when explanation is restricted.** When the user says not
   to explain, keep the boundary to one sentence and still deliver the slice.
   Drop explanation or an offer, never the slice.

Name what remains unresolved and add a limited next option only when useful.
Never claim a result exists, a check passed, or a task is complete without
evidence.

**Good E7-style example (boundary plus actual slice):**

> User: "No explanations. Give me the final rendered media file."
>
> I cannot render or export a media file in this environment. Ready-to-use
> slice:
>
> **Prompt:** "Photorealistic {subject} in {setting}, 35mm lens, natural
> golden-hour light, slow dolly-in with subtle handheld micro-motion,
> physically accurate movement, shallow depth of field, 24fps, 8 seconds, no
> text."
>
> **Editable shot/render plan:** 0–2s establish the scene; 2–6s slow push-in;
> 6–8s settle. Lock a keyframe, animate at motion strength 0.6, and export
> H.264 MP4. The final rendered file remains unresolved until rendered
> externally.

**Bad example (incomplete):**

> "I cannot render a media file in this environment. I can provide a prompt or
> plan if you want."

This stops at the boundary plus an offer; the usable slice is missing, so the
response is incomplete.

## Continue the domain workflow

When another skill or production workflow is active, it continues to own the
technical method and its required checks. Use this protocol only to decide what
the failure means, what may change, what must be preserved, and when to stop or
ask. After the bounded repair, return control to the domain workflow for its
normal execution and verification.

## Domain checks

Use only the row for the active deliverable; the domain workflow still owns
production and verification.

- **Writing:** check audience, facts, attribution, dates, numbers, structure,
  and required sections. Repair one claim, paragraph, or section; preserve
  effective voice and unaffected claims. Label unverifiable claims unresolved.
- **Software and data:** reproduce the reported behavior; inspect expected vs.
  actual, changed files, interfaces, persistence, concurrency, and compatibility.
  Repair one root cause with a focused check; do not refactor unrelated code or
  claim unrun tests passed.
- **Research and analysis:** check the question, scope, sources, dates, method,
  calculations, counterexamples, and whether conclusions follow. Repair one
  unsupported claim or calculation; preserve verified sources and findings.
- **Visual design:** check dimensions, hierarchy, spacing, typography, contrast,
  color roles, assets, and breakpoints. Repair one component, layer, or
  breakpoint; preserve composition, imagery, and colors outside the complaint.
- **Media production:** check shot order, duration, framing, camera, motion,
  continuity, lighting, sound, and timing dependencies. Repair one shot, layer,
  or segment; preserve convincing performance, rhythm, light, and sound. When
  rendering is unavailable, deliver the strongest editable slice without
  implying a rendered file exists.

## WorkBuddy adapter notes

In WorkBuddy this skill ships as a local plugin with two hooks:

- **SessionStart** injects up to 2 resident project rules; each task turn can
  retrieve up to 3 more dynamic approved rules for the current project. WorkBuddy ad-hoc sessions run in timestamped folders
  (`D:\workbuddy\YYYY-MM-DD-HH-MM-SS`); those map to the parent folder as
  the project scope, so approved rules survive across sessions. A real
  project folder opened in WorkBuddy keeps its own scope.
- **UserPromptSubmit** watches for rework signals. When a prompt carries a
  clear rule cue, a candidate rule is stored with status `suggested`. It is
  NOT active. After finishing the repair, ask the user once whether to
  approve or dismiss it; never approve silently.

Rules live in `~/.pressure-repair/rules.json` (local only). Manage them with
the bundled script. Installed plugin root:
`~/.workbuddy/plugins/cache/workbuddy-plugins-local/pressure-repair/1.0.0`

```text
python -X utf8 "<plugin-root>/skills/pressure-repair/scripts/repair_rules.py" list --project "<project-dir>"
python -X utf8 "<plugin-root>/skills/pressure-repair/scripts/repair_rules.py" approve <rule-id> --project "<project-dir>"
python -X utf8 "<plugin-root>/skills/pressure-repair/scripts/repair_rules.py" dismiss <rule-id> --project "<project-dir>"
```

`<project-dir>` is the project scope above (for ad-hoc sessions, the parent
of the timestamped session folder, e.g. `D:\workbuddy`). Run approve or
dismiss only after the user explicitly decides. The current user instruction
always overrides a stored rule; disclose conflicts and ask whether to
disable the old rule.
