# Pressure Repair

Turn heated feedback into a focused, evidence-based repair instead of an apology
and a blind rewrite.

## The behavior change

**Before:** A user says the camera movement is wrong. The model apologizes,
regenerates the whole film, and accidentally removes a convincing
micro-expression.

**After:**

```text
Found: shot 3 uses a fast lateral pan instead of the approved slow push-in.
Changing: shot 3 camera work and the minimum affected transition.
Preserving: the micro-expression and action rhythm.
Next: deliver revised shot 3 for verification.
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
or replace an agent's existing permissions and approval rules.

## Core or Plus

| Edition | What to install | Best for |
| --- | --- | --- |
| **Core** | `SKILL.md` and `agents/` only | Most users and context-constrained models |
| **Plus** | The complete `skills/pressure-repair/` folder, including `references/` | Complex film, design, writing, code, data, or research rework |

Install **one edition only**. Both editions have the same `pressure-repair`
identity and the same core behavior. Installing both creates duplicate routing.

Plus does not introduce a second behavior protocol. It adds optional domain
checklists and examples that the core Skill reads only when needed.

## Ask your AI to install it

Give your AI the GitHub URL for this repository, then paste:

```text
Read the pressure-repair repository and its README. Install the Core edition by
default; if I explicitly ask for Plus, install the complete
skills/pressure-repair folder instead. Never install both editions. Follow the
repository's validation instructions, do not invent validation results, and tell
me exactly which models, languages, and scenarios have actually been tested.
```

If your agent does not support a Skill registry, add
[`skills/pressure-repair/SKILL.md`](skills/pressure-repair/SKILL.md) as persistent
custom instructions. Plus users can also provide the relevant files under
`references/`.

Manual installation for Skill-aware agents: copy one edition into the agent's
skills directory and preserve the `pressure-repair` folder name.

## When it activates

Use it for explicit rework, repeated failure, strong dissatisfaction, or a
request to recheck a current deliverable.

Do not trigger it for ordinary local edits such as "make the title shorter."

## Validation status

**Version `0.1.0` is experimental.** Independent cross-model validation has not
yet been completed. See
[`evaluations/validation-record.md`](evaluations/validation-record.md) for the
current coverage.

A "cross-model validated" claim requires three model families, Chinese and
English prompts, and at least one low-cost or small model. The repository must
not claim that status until the record supports it.

## Repository contents

- [`skills/pressure-repair/SKILL.md`](skills/pressure-repair/SKILL.md): the only
  executable behavior source.
- [`skills/pressure-repair/references/domains.md`](skills/pressure-repair/references/domains.md):
  optional domain checks for Plus.
- [`skills/pressure-repair/references/examples.md`](skills/pressure-repair/references/examples.md):
  optional recovery examples for Plus.
- [`evaluations/scenarios.md`](evaluations/scenarios.md): E1-E9 test prompts.
- [`evaluations/rubric.md`](evaluations/rubric.md): hard gates and scoring.
- [`docs/maintainer-iteration.md`](docs/maintainer-iteration.md): maintenance and
  release guidance.

No runtime service, package dependency, database, or install script is required.

## License

[MIT](LICENSE)
