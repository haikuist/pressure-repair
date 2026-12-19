# Pressure Repair

[中文](README.zh-CN.md) · [English](README.md)

**An agent feedback-repair layer for any AI workflow.**

Turn user dissatisfaction into one evidence-based, minimal-scope repair —
instead of digging in, or throwing away the parts that already work.

When an agent is rejected, it should not rewrite everything, and it should not
keep defending the same output. It should find the real problem first, fix only
what needs fixing, and keep what was already right.

## The behavior change

**Before:** A user says section 3 of a report is off topic. The model apologizes,
rewrites the whole report, and accidentally removes its strongest verified
evidence.

**After:**

```text
The mismatch is in section 3, not the evidence table or section 2. I will revise
only section 3, preserve the verified data, and deliver the revised section first.
```

Pressure Repair is designed to make models:

- Inspect the original goal and current deliverable instead of reacting to tone
  alone.
- Separate real defects from unsupported accusations.
- Preserve effective details that were not criticized.
- Repair one verifiable unit at a time when the work is complex or uncertain.
- Ask one high-value question instead of interrogating the user.
- State a real capability limit instead of pretending or retrying forever.

It does not make every model equally capable, remove the need for domain tools,
or replace an agent's existing permissions and approval rules. It is not a film,
image, writing, coding, or research production workflow.

Scope: Pressure Repair is primarily an in-session feedback-repair protocol. Its
optional approved-rule layer can remember explicitly approved, project-scoped
rework rules locally across sessions. It stores only the approved rule text,
project tag, status, and timestamps; it does not capture raw conversation
transcripts, update model weights, or learn on its own.

## One package

Pressure Repair ships as one package:

- The complete `skills/pressure-repair/` folder contains the recovery protocol,
  domain checks, and the local rule helper.
- The plugin manifests and SessionStart hook under `.codex-plugin/`,
  `.claude-plugin/`, and `hooks/` enable approved-rule loading in new sessions.

The old Core/Plus split is retired: there is one package and one behavior
identity. Skill-only hosts can copy the complete `skills/pressure-repair/`
folder; plugin-capable hosts should install the plugin so approved rules load
automatically. Do not install both the plugin and a manual copy of the same
skill.

## Use it with another workflow

Pressure Repair is designed to supplement domain-specific skills:

```text
Domain workflow creates or edits
→ user reports failure
→ Pressure Repair defines the bounded repair
→ domain workflow executes and verifies it
```

The domain skill continues to own technical production, rendering, tests, source
checks, and other required steps. Pressure Repair only decides what the failure
means, what may change, what must be preserved, and when the work should return
to the domain workflow.

Example instruction:

```text
Use my writing workflow to make the document. When I reject the result or report a
repeated failure, apply pressure-repair to determine the minimum repair scope,
then return to the writing workflow to execute and verify it.
```

## Ask your AI to install it

Give your AI the GitHub URL for this repository, then paste:

```text
Read the pressure-repair repository and its README. Install the single
pressure-repair package: use the plugin and its SessionStart hook on
plugin-capable hosts, or copy the complete skills/pressure-repair folder on
skill-only hosts. Keep approved rules local.
```

If your agent supports plugins, add this repository as a plugin marketplace and
install `pressure-repair`. If it only supports skills, copy the complete
`skills/pressure-repair/` folder into the agent's skills directory and preserve
the `pressure-repair` folder name. Plugin installation is required for
cross-session approved-rule loading.

## When it activates

Use it only when a current deliverable or working context exists and feedback
signals explicit rework, the same defect again, a failed previous repair, or a
request to recheck the work.

Do not trigger it for ordinary local edits such as "make the title shorter."

## Approved rework rules

Only explicitly approved rules become active. The plugin's prompt hook watches
rework signals, saves a `suggested` candidate for review, and surfaces relevant
approved rules during rework prompts. Suggested candidates are never active
until the user approves them; after finishing a repair, the agent can ask once
whether to approve or dismiss the candidate.

A rule is a short, project-scoped if-then sentence stored locally by
`skills/pressure-repair/scripts/repair_rules.py`. New sessions load at most five
active rules for the current project. Users can ask to list rules, approve or
dismiss candidates, disable or enable approved rules, or delete rules. The
current user instruction always overrides stored rules; if a stored rule
conflicts with it, the conflict is disclosed and the user is asked whether to
disable the old rule. Disabled, dismissed, and deleted rules are not reactivated
automatically. Only rule text, project tag, status, seen count, and timestamps
are stored; raw conversation transcripts are not captured, and the helper does
not filter rule text by content type.

The bundled helper supports `add`, `list`, `approve`, `dismiss`, `disable`,
`enable`, `delete`, and `context`; it uses only the Python 3 standard library.

## Validation status

Tested: installing it makes rework more stable.

## Repository contents

- [`skills/pressure-repair/SKILL.md`](skills/pressure-repair/SKILL.md): recovery
  protocol, domain checks, and approved-rule behavior.
- [`skills/pressure-repair/scripts/repair_rules.py`](skills/pressure-repair/scripts/repair_rules.py):
  local rule storage, file locking, and SessionStart context.
- [`skills/pressure-repair/agents/openai.yaml`](skills/pressure-repair/agents/openai.yaml):
  Skill UI metadata.
- [`.codex-plugin/plugin.json`](.codex-plugin/plugin.json),
  [`.claude-plugin/plugin.json`](.claude-plugin/plugin.json), and
  [`hooks/codex-hooks.json`](hooks/codex-hooks.json): plugin packaging and hooks.
- [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md): third-party notices and
  license references.
- [`docs/maintainer-iteration.md`](docs/maintainer-iteration.md): maintenance and
  release guidance.

The recovery protocol has no runtime service or third-party package dependency.
Approved-rule memory uses only the Python 3 standard library and local files; no
database or network call is required.

## License

[MIT](LICENSE)
