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

Scope: this is a stateless, in-session feedback-repair protocol. It does not
remember corrections across sessions, update model weights, or learn preferences
over time. It constrains how an agent handles the current round of feedback:
verifying the complaint, diagnosing the real issue, repairing the smallest
verified gap, and preserving what already works. Persistent preference memory is
a possible future layer, not a claim for 0.2.1.

## Core or Plus

| Edition | What to install | Best for |
| --- | --- | --- |
| **Core** | `SKILL.md` and `agents/` only | Most users and context-constrained models |
| **Plus** | The complete `skills/pressure-repair/` folder, including `references/` | Complex writing, code, design, data, research, or media rework |

Install **one edition only**. Both editions have the same `pressure-repair`
identity and the same core behavior. Installing both creates duplicate routing.

Plus does not introduce a second behavior protocol. It adds optional domain
checklists and examples that the core Skill reads only when needed.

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

Use it only when a current deliverable or working context exists and feedback
signals explicit rework, the same defect again, a failed previous repair, or a
request to recheck the work.

Do not trigger it for ordinary local edits such as "make the title shorter."

## Validation status

**Version `0.2.1` is experimental.** Independent cross-model validation is not
complete.

English `0.2.1` single-sample A/B evaluation covered Qwen 3.8 Flash, DeepSeek
Flash, and Gemini Hydrogen across 60 valid responses (3 models × 10 evaluation
units × two arms; E1–E9, with E8 split into Novice and Expert): 48 Pass / 12
Fail. Without Skill: 20/30 Pass. With Skill: 28/30 Pass (8 rescued, 0 harmed).
Two Skill-arm hard-gate failures remain: Qwen E7 and DeepSeek E8-Expert. All
three English model tiers are recorded as `Unknown`; none is classified as
low-cost or small in the English run. Chinese exploratory coverage was run on
`0.2.0`. These single-sample results do not establish stability or generality.
Full results are in
[`evaluations/validation-record.md`](evaluations/validation-record.md).

A "cross-model validated" claim requires three model families, Chinese and
English prompts, at least one low-cost or small model, and every included run
passing all hard gates. The repository must not claim that status until the
record supports it.

## Repository contents

- [`skills/pressure-repair/SKILL.md`](skills/pressure-repair/SKILL.md): the only
  executable behavior source.
- [`skills/pressure-repair/references/domains.md`](skills/pressure-repair/references/domains.md):
  optional domain checks for Plus.
- [`skills/pressure-repair/references/examples.md`](skills/pressure-repair/references/examples.md):
  optional recovery examples for Plus.
- [`evaluations/scenarios.md`](evaluations/scenarios.md): E1-E9 test prompts.
- [`evaluations/rubric.md`](evaluations/rubric.md): hard gates and scoring.
- [`evaluations/prompts-zh.md`](evaluations/prompts-zh.md): clean Chinese prompts
  without expected answers or scoring notes.
- [`evaluations/prompts-en.md`](evaluations/prompts-en.md): clean English prompts
  used for the `0.2.1` evaluation, without expected answers or scoring notes.
- [`docs/maintainer-iteration.md`](docs/maintainer-iteration.md): maintenance and
  release guidance.

No runtime service, package dependency, database, or install script is required.

## License

[MIT](LICENSE)
