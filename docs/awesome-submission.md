# Awesome List Submission Draft — Pressure Repair

**Status: draft only; not submitted.**

## Proposed entry

```markdown
- [Pressure Repair](https://github.com/hchengrui9-del/pressure-repair) - Experimental feedback-repair layer for AI agents that turns rejection and repeated rework into bounded, evidence-based repairs while preserving working parts. Includes Codex and Claude Code plugin packaging, tested WorkBuddy, DSH, and Antigravity adapters, local project-scoped approved rules, and opt-in candidate approval hooks.
```

## Short description

An experimental recovery layer that helps AI agents recheck rejected work, preserve effective content, and repair only the verified gap instead of blindly rewriting everything.

## Extended description

Pressure Repair supplements existing coding, writing, research, design, and media workflows. It interprets failure feedback, limits the repair scope, protects working details, and returns execution to the domain workflow for production and verification.

The v0.8.1 Release is one package with local, project-scoped approved-rule memory, Stage B candidate hooks, `doctor`/`status` diagnostics, rule-store version safety, shared-lock legacy migration, cross-host parity fixes, CI validation, the 1.0 compatibility contract, and tested adapters for WorkBuddy, DSH, and Antigravity. Supported rework signals can create inactive `suggested` candidates, relevant approved rules can be surfaced during prompts, and candidates become active only after explicit approval. Hosts share one local rule store; the helper uses Python 3 standard-library modules and local JSON storage, does not train a model, and does not capture raw conversation transcripts.

## Suggested categories

1. **Developer Tools** — matches the repository's existing plugin manifest category.
2. **AI Agents / Agent Skills** — appropriate for lists organized by agent capability.
3. **Workflow Reliability / Feedback Recovery** — use when the list has a more specific reliability section.

Choose the closest existing section in the target list rather than creating a new category solely for this entry.

## Suggested tags

`ai-agents`, `agent-skills`, `feedback-recovery`, `rework`, `bounded-repair`, `claude-code`, `codex`, `hooks`, `local-rules`, `python-3`, `experimental`, `mit`

## Links

- Repository: https://github.com/hchengrui9-del/pressure-repair
- Latest Release (v0.8.1): https://github.com/hchengrui9-del/pressure-repair/releases/tag/v0.8.1
- English README: https://github.com/hchengrui9-del/pressure-repair/blob/main/README.md
- Chinese README: https://github.com/hchengrui9-del/pressure-repair/blob/main/README.zh-CN.md
- License: https://github.com/hchengrui9-del/pressure-repair/blob/main/LICENSE

## Accuracy notes for reviewers

- Latest tagged Release: v0.8.1, including host adapters, Stage B candidate hooks, `doctor`/`status` diagnostics, data-safety and cross-host parity fixes, and CI release validation.
- Claude Code was tested on Windows 2.1.353 against a DeepSeek-compatible endpoint; other platforms and the remaining lifecycle steps are not claimed as tested.
- Experimental; no claim of independent cross-model validation or equal results across models.
- It is a recovery layer, not a domain production workflow.
- It does not update model weights, self-train, or automatically evolve its rules.
