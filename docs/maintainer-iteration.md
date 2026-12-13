# Pressure Repair Maintenance and Release Guide

## Source of truth

`skills/pressure-repair/SKILL.md` is the only executable behavior source.

- Core includes `SKILL.md` and `agents/`.
- Plus includes the complete `skills/pressure-repair/` folder, including
  `references/`.
- Pressure Repair is a recovery layer; domain skills and tools own production
  mechanics.
- Do not create a second language variant or a separate Plus protocol.
- Keep the Core entry short. Move conditional judgment aids to `references/`.

## Collect a real failure

Record only observed behavior:

- Date and Skill commit.
- Host application and model identifier.
- Model tier: Frontier, Mid-tier, Low-cost or small, or Unknown.
- Core or Plus.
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
4. Keep the Core entry concise; prefer a conditional reference for specialized
   detail.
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
python "C:\Users\Arthur\.codex\skills\.system\skill-creator\scripts\quick_validate.py" "skills/pressure-repair"
git diff --check
```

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

## Build Core and Plus assets

Generate release assets from the single source under `dist/`, which is ignored by
Git. Do not commit copied Skill folders.

For version `0.2.0`:

1. Create a temporary Core directory containing only:
   - `SKILL.md`
   - `agents/`
2. Create a Plus directory from the complete `skills/pressure-repair/` folder.
3. Confirm both packages contain the same `SKILL.md`.
4. Zip the directories with the version in each filename.
5. Confirm neither archive includes `evaluations/` or repository-only docs.
6. Attach the two archives to the same release.

Record the SHA-256 of each release asset in the GitHub release notes.

Current commands can be adapted to the release host:

```powershell
$version = "0.2.0"
$source = Resolve-Path "skills/pressure-repair"
$stage = Join-Path (Resolve-Path ".") "dist/release-$version"
$core = Join-Path $stage "core/pressure-repair"
$plus = Join-Path $stage "plus/pressure-repair"
New-Item -ItemType Directory -Path $core, $plus -Force | Out-Null
Copy-Item (Join-Path $source "SKILL.md") $core
Copy-Item (Join-Path $source "agents") $core -Recurse
Copy-Item (Join-Path $source "*") $plus -Recurse
```

Compare the two `SKILL.md` files before creating archives. If they differ, stop
the release.

## Update public documentation

Keep `README.md` and `README.zh-CN.md` equivalent:

- Core and Plus descriptions.
- The requirement to install only one edition.
- The AI installation prompt.
- Actual validation coverage.
- MIT licensing.

Do not claim cross-model validation in one language while the other language or
the validation record says otherwise.

## Plugin timing

Do not package a plugin until:

- E1-E9 pass all hard gates on the intended supported models.
- The experimental or validated status is accurately documented.
- Direct Skill installation remains available.
- Core and Plus remain one internal behavior identity.

The plugin, when added, is a distribution container only. It must not fork the
instructions or become the only supported install path.
