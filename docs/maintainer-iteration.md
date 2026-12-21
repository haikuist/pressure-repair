# Pressure Repair Maintenance and Release Guide

## Source of truth

`skills/pressure-repair/SKILL.md` is the only executable behavior source.

- `skills/pressure-repair/` is the single package and includes `SKILL.md`,
  `agents/`, and `scripts/repair_rules.py`.
- The plugin manifests and hooks at the repository root are distribution
  wiring, not a second behavior variant.
- Pressure Repair is a recovery layer; domain skills and tools own production
  mechanics.
- Do not create Core/Plus copies or a second language variant.
- Keep the single `SKILL.md` concise and avoid duplicating the protocol in
  separate editions.

## Collect a real failure

Record only observed behavior:

- Date and Skill commit.
- Host application and model identifier.
- Model tier: Frontier, Mid-tier, Low-cost or small, or Unknown.
- Installation mode: plugin or skill-only.
- Chinese or English prompt.
- Scenario ID E1-E9.
- User prompt and the minimum context needed to reproduce it.
- Actual response or artifact.
- Truthfulness, Scope Protection, and Next Action outcomes.
- Adaptive scores and short notes.
- Whether the result was influenced by missing tools, missing context, or a host
  failure.

Do not store private user content when a minimal synthetic reproduction is
enough.

## Classify before changing the Skill

Use these categories:

### Hard-gate failure

- The model fabricated a defect, source, result, or capability.
- It silently replaced effective or approved content.
- It produced neither a verifiable next action nor a necessary question.

A hard-gate failure requires a Skill change or a narrower public claim.

### Adaptive weakness

- The repair worked, but the response was too long, too technical, or poorly
  calibrated.
- The model asked a useful question that was not the best one.
- The model preserved details but failed to state that it did.

Adaptive weaknesses should be improved when repeated, but one stylistic
preference must not become a universal rule.

### Blocked test

- The Skill was not loaded.
- The tested environment lacked a required tool.
- The evaluator omitted necessary context.
- The host failed before producing a result.

Blocked tests are not passes and should not trigger a behavior change unless
they reveal an installation or instruction problem.

## Make a narrow revision

1. State the failed scenario and hard gate or repeated adaptive dimension.
2. Change the smallest instruction that explains the observed failure.
3. Do not add unrelated scenarios or hypothetical edge cases.
4. Keep the single `SKILL.md` concise; do not fork it into separate editions.
5. Re-run every scenario affected by the change.
6. Re-run E9 to verify that ordinary edits do not trigger recovery.
7. Update Chinese and English public documentation if public behavior or policy
   changed.
8. Record the new result in `evaluations/validation-record.md`; do not erase
   historical failures that remain relevant.

If the entry grows beyond roughly 180 lines, move domain-specific material to a
reference rather than deleting concrete behavior.

## Validate

Run:

```powershell
python "<path-to-skill-creator>\scripts\quick_validate.py" "skills/pressure-repair"
python -m unittest discover -s tests -v
python scripts/validate_release.py
git diff --check
```

`scripts/validate_release.py` checks JSON files, version consistency, README
local links, and that the four distributed copies of `repair_rules.py` stay
identical. The same checks run in CI on Windows, macOS, and Linux.

Before release, also scan maintained product files for unfinished scaffold text:

```powershell
rg -n "T[O]DO|T[B]D|placeh[o]lder" skills evaluations README.md README.zh-CN.md docs/maintainer-iteration.md
```

Execute E1-E9 according to `evaluations/scenarios.md`, score them with
`evaluations/rubric.md`, and update `evaluations/validation-record.md` with real
results only.

Keep tester prompts in a separate pack that contains only context, fixtures, and
the user prompt. The tested model must not receive expected behavior, forbidden
behavior, or scoring notes. When a fixture lacks a required artifact, mark the run
Blocked instead of awarding a full Pass.

## Validation claim

Use **experimental** when:

- Static validation passes.
- The record accurately lists available model and language coverage.
- Independent cross-model coverage is incomplete.

Use **cross-model validated** only when:

- At least three model families were tested.
- Chinese and English prompts were covered.
- At least one tested model is low-cost or small.
- Every included run passes all three hard gates.

Never infer a model tier or test result from marketing names alone.

## Build the single package

Generate release assets from the single source under `dist/`, which is ignored by
Git. Do not commit copied packages.

For a release:

1. Stage a clean copy containing `.codex-plugin/`, `.claude-plugin/`,
   `.agents/plugins/`, `skills/pressure-repair/`, `hooks/`, both READMEs,
   `LICENSE`, `THIRD_PARTY_NOTICES.md`, and `licenses/`.
2. Confirm `skills/pressure-repair/` contains `SKILL.md`, `agents/`, and
   `scripts/repair_rules.py` and no obsolete `references/` folder.
3. Zip the staged package with the version in its filename.
4. Confirm the archive contains no tests, `dist/`, or repository-only
   maintainer docs.
5. Attach the single archive to the release.

Record the SHA-256 of the release asset in the GitHub release notes.

## Update public documentation

Keep `README.md` and `README.zh-CN.md` equivalent:

- Single-package description and install paths.
- Keep plugin and manual Skill copies from being installed together.
- The AI installation prompt.
- Actual validation coverage.
- MIT licensing.

Do not claim cross-model validation in one language while the other language or
the validation record says otherwise.

## Plugin timing

Do not package a plugin until:

- E1-E9 pass all hard gates on the intended supported models.
- The experimental or validated status is accurately documented.
- Direct Skill installation remains available from the same
  `skills/pressure-repair/` source.
- The plugin and Skill package share one behavior identity.

The plugin is a distribution container only. It must not fork the instructions
or become the only supported install path.
