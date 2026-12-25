# Adapting Pressure Repair to a new host

[中文](ADAPTING.zh-CN.md) · [English](ADAPTING.md)

Pressure Repair has two layers:

- **Skill layer** — `skills/pressure-repair/` (protocol + rule helper).
  Portable to any host that can load a `SKILL.md`.
- **Hook layer** — automatic injection of approved rules at session start
  and rework listening that extracts candidate rules. This needs host
  events, so it is adapted per host. Tested adapters live in
  [`adapters/`](adapters/README.md); Codex and Claude Code packaging sits
  at the repository root.

If your host is not listed, an agent with file and shell access can adapt
it by following this contract. Read the existing adapters first — copy
their shape instead of inventing a new one.

## The contract

An adapter must provide three things, and must not change core behavior:

1. **Skill loading.** The host loads `skills/pressure-repair/SKILL.md`
   (plus a short host appendix: where the plugin root is, and the exact
   `repair_rules.py` commands for approve/dismiss/list on this host).
2. **Hybrid injection (2 resident + up to 3 dynamic).** At session start
   (or system-prompt assembly), inject at most **2** resident active (`on`)
   project-scoped (`scope=project`) rules, preferring `always` then the
   highest `reinforce_count`; global rules are never resident. On each task
   turn and file/tool context change, retrieve at most **3** dynamic active
   rules (project or global) using only local deterministic signals: file
   paths/globs, prompt/command keywords, and explicit or inferred task-type
   tags. Hard-filter to approved applicable rules that are not muted,
   superseded, blocked, or cooling down, and require at least one path,
   keyword, or tag hit; zero-hit slots stay empty and are never padded.
   Rank by path/tool exact hit, then keyword hit count, then history
   (`reinforce_count`, last-triggered time, `hits`). Skip pure
   exploratory/chat/read-only questions and explicit one-off overrides.
   Every injected header starts with the priority wording from `build_context`
   (`stored rules are prior user-approved defaults; the current user
   instruction always overrides them`) plus the fixed line
   `若与用户当前显式指令冲突，以当前指令为准。`; conflicts must be disclosed
   with an offer to disable the old rule. Each injection appends one minimal
   fingerprint line `[pr: injected N rules: id1, id2]` to `injection.log`
   beside the rule store. `mute <rule-id> once` blocks a rule for the current
   session without deleting it.
3. **Rework listening.** On each user prompt, detect rework signals and
   rule cues. A clear cue becomes a candidate rule with status
   `suggested`. Candidates are **never auto-active**. After finishing the
   repair, the agent asks **once** whether to approve or dismiss the
   candidate; it must not interrupt the repair to ask, and must not ask
   again in later turns. During a rework prompt, surface at most **3**
   relevant active rules (same dynamic budget). At most **5** `suggested`
   candidates per project.

**Dual-implementation parity:** `adapters/dsh/index.js` is an independent
JavaScript rewrite of `repair_rules.py`. Any change to regex, path, or
normalization logic in `repair_rules.py` must be mirrored in `index.js`
in the same commit, with a cross-language parity test case added.

Non-negotiables:

- **Shared rule store.** All hosts read and write the same local file,
  `~/.pressure-repair/rules.json` (override:
  `PRESSURE_REPAIR_RULES_FILE`). If the host sets a per-plugin data
  directory variable that `repair_rules.py` would honor (for example
  `CLAUDE_PLUGIN_DATA`), the adapter must pin the shared path instead —
  silently splitting the store per host is a bug.
- **Reuse the helper.** Prefer calling
  `skills/pressure-repair/scripts/repair_rules.py` (Python 3 standard
  library only) over reimplementing rule logic. Its hook entry points are
  `hook-session-start` and `hook-user-prompt`, emitting
  `hookSpecificOutput.additionalContext` JSON. If the host cannot shell
  out, port the store shape, project identity, candidate extraction, and
  limits faithfully (see the DSH adapter for a JavaScript port).
- **Project identity** is the git root of the session working directory
  (or the directory itself), hashed as in `project_identity`. If the
  host runs sessions in throwaway folders, normalize them to a stable
  project directory so approved rules survive across sessions.
- **Failure isolation.** A broken store, missing Python, or hook error
  must never block the session or the user's prompt. Fail open, log
  locally if useful, never log prompt text.
- **Local only.** No network calls, no telemetry, no raw transcript
  capture. Rule text is stored as approved; do not add content screening
  of user-approved rules.
- **One form per host.** Do not install both an adapter and a manual
  skill copy on the same host.

## Rule store format

`~/.pressure-repair/rules.json`:

```json
{
  "version": 1,
  "rules": [
    {
      "id": "rule-<12 hex chars>",
      "project_id": "proj-<12 hex chars>",
      "project_name": "<folder name>",
      "when": "<trigger situation, may be empty, max 240 chars>",
      "then": "<required action, max 500 chars>",
      "status": "on | off | suggested | dismissed",
      "scope": "project | global",
      "created_at": "<UTC ISO timestamp>",
      "updated_at": "<UTC ISO timestamp>",
      "source": "user | hook-candidate",
      "origin": "user | hook-candidate",
      "seen_count": 1,
      "always": false,
      "reinforce_count": 1,
      "hits": 0,
      "tags": ["optional", "tags"],
      "file_globs": ["docs/**/*.md"],
      "supersedes": "rule-<12 hex chars> | null",
      "last_triggered_at": "<UTC ISO timestamp> | null"
    }
  ]
}
```

`scope` defaults to `project` for legacy rules. `source` is the canonical
evidence marker (`user` for explicit adds, `hook-candidate` for hook-suggested
candidates) and `origin` mirrors it; legacy `origin: "hook"` maps to
`hook-candidate` on read. Legacy rules without these fields read as
`seen_count: 1`, `source: "user"` without rewriting the store. Optional metadata (`tags`, `file_globs`, `supersedes`, `last_triggered_at`) is additive; legacy rules read as empty lists/null.

Statuses: `on` = approved and active; `off` = approved but disabled;
`suggested` = candidate awaiting review, inactive; `dismissed` =
candidate rejected, inactive. Disabled, dismissed, and deleted rules are
never reactivated automatically. Writes must be atomic (temp file +
replace) under a lock file, as in `repair_rules.py`.

Rule management commands (run from the project root, or pass
`--project <path>`):

```text
repair_rules.py list [--all]
repair_rules.py add --when "<situation>" --then "<action>"   # explicit approval only
repair_rules.py add ... --scope project|global --tag TAG --file-glob GLOB --supersedes ID --always
repair_rules.py approve <rule-id>
repair_rules.py dismiss <rule-id>
repair_rules.py disable <rule-id> / enable <rule-id>
repair_rules.py delete <rule-id> --yes                       # after user confirmation
repair_rules.py context                                      # preview session-start context
repair_rules.py retrieve --prompt "<task>" [--file PATH] [--command CMD] [--tag TAG] [--session ID] [--dry-run]
repair_rules.py mute <rule-id> once --session ID             # one-click session mute
repair_rules.py mute <rule-id>                              # explicit global mute
repair_rules.py unmute <rule-id> [--session ID]
```

## Adaptation procedure

1. **Probe the host (read-only first).** Find its skill mechanism,
   hook/event mechanism (session start, user prompt submit, or
   equivalents), plugin manifest format, and install/enable/disable
   flow. Check the install directory, config directory, and bundled
   docs before writing anything.
2. **Judge the three capabilities.** Skill loading, injection, and
   rework listening each end up *native*, *degraded*, or *blocked*.
   If the host has no events, stop at the skill layer and say so —
   do not fake hooks.
3. **Back up host config before modifying it.** Write JSON config as
   UTF-8 **without BOM** and parse it back strictly before restarting
   the host. (A BOM in a hand-written profile manifest once crashed a
   host on launch; prefer the host's own plugin manager over hand-edited
   manifests.)
4. **Build the thinnest adapter** that satisfies the contract: manifest,
   hook registration, a wrapper that normalizes project directory and
   pins the shared store, the skill plus host appendix.
5. **Verify with markers (below).** Self-reported success is not
   verification.
6. **Clean up test rules** and leave the adapter in the state the user
   asked for (enabled or disabled).

## Marker verification

Use a unique marker string that exists nowhere else, for example
`PR-<HOST>-VERIFY-<date>`:

1. **Injection:** approve a rule containing the marker, start a new
   session, ask the model to reply with only the marker string from its
   context. It must reproduce the marker exactly.
2. **Candidate + ask once:** send a rework prompt with a clear rule cue
   (for example: "Wrong again, redo it. From now on always give the
   conclusion before the details."). Check the store: a `suggested`
   candidate exists and is not active. The model finishes the repair
   first, then asks once whether to save the rule.
3. **Approve → next session:** approve the candidate, start another new
   session, confirm both approved rules are injected. A second candidate
   left `suggested` must stay inactive.
4. **Disable check:** disable the adapter, restart, send a message —
   no hook output, no injection, model replies normally.

Delete the marker rules afterwards (`delete <rule-id> --yes`) and confirm
the store count returns to its previous value.

## Degrading to skill-only

If injection or listening is blocked on your host, install only the
skill layer: copy the complete `skills/pressure-repair/` folder into the
host's skill directory. The repair protocol and manual rule management
(`add`/`list`/`approve`/`dismiss`) still work; rules are then applied
when the agent reads them via `context` or `list`, not automatically.
State this limitation plainly wherever you document the install.
