# Skill Directory Submission Draft — Pressure Repair

**Status: draft only; not submitted. Adapt field names to the target directory's actual form.**

## Identity

| Field | Draft value |
| --- | --- |
| Display name | Pressure Repair |
| Slug / package name | `pressure-repair` |
| Tagline | Repair the verified gap, not the whole deliverable. |
| Current Release | v0.3.0 |
| Development status | Experimental; Stage B candidate hooks are on `main` after v0.3.0 |
| License | MIT |
| Author / publisher | `hchengrui9-del` |

## Directory summary

An agent feedback-repair layer for rejected or repeatedly failing work. Pressure Repair rechecks the goal and deliverable, separates confirmed defects from unsupported claims, preserves working details, and bounds the repair to the smallest verifiable scope.

## Full description

Pressure Repair is a recovery layer that works alongside domain skills rather than replacing them. Use it when a current deliverable is rejected, the same defect returns, a previous repair fails, or the user asks to recheck the work. Ordinary local edits remain ordinary edits.

Key behavior:

- Rebuild the original goal, current deliverable, latest feedback, approved content, and unknowns before deep recovery.
- Preserve unaffected approved and working content.
- Repair one verifiable unit and return production and verification to the domain workflow.
- Ask at most one focused question when missing information could change the repair direction.
- At a capability boundary, state the limit and deliver the strongest usable slice without claiming an unavailable result.

Rule layer:

- v0.3.0 provides local, project-scoped approved rules and session-start loading through plugin hooks.
- Stage B on `main` adds rework-prompt detection, inactive `suggested` candidates, explicit `approve` / `dismiss` management, and prompt-time surfacing of relevant approved rules.
- Only `on` rules are active. Current user instructions always override stored rules.
- Storage is local JSON; the helper uses only the Python 3 standard library and makes no network calls.

## Suggested category

**Developer Tools → Agent Skills / Workflow Reliability**

If the target directory uses a flat taxonomy, select **Developer Tools** or **AI Agents**. Do not classify it as a coding, writing, research, or media production suite; those remain domain-workflow responsibilities.

## Suggested tags

`agent-skills`, `ai-agents`, `feedback`, `rework`, `error-recovery`, `scope-protection`, `claude-code`, `codex`, `hooks`, `local-storage`, `python-3`, `experimental`

## Compatibility and requirements

- Codex: plugin marketplace and CLI plugin browser; manual user or repository skill placement is also documented in the proposed README.
- Claude Code: direct Git plugin installation on supported versions; manual user or project skill placement is also documented.
- Python 3 is required for the local rule helper and hooks.
- No runtime service, database, third-party Python package, model training, or network-backed memory is required.

## Links

| Field | URL |
| --- | --- |
| Homepage / repository | https://github.com/hchengrui9-del/pressure-repair |
| Release | https://github.com/hchengrui9-del/pressure-repair/releases/tag/v0.3.0 |
| Installation (English) | https://github.com/hchengrui9-del/pressure-repair/blob/main/README.md#install |
| 安装说明（中文） | https://github.com/hchengrui9-del/pressure-repair/blob/main/README.zh-CN.md#安装 |
| Rule helper source | https://github.com/hchengrui9-del/pressure-repair/blob/main/skills/pressure-repair/scripts/repair_rules.py |
| License | https://github.com/hchengrui9-del/pressure-repair/blob/main/LICENSE |

## Review notes

- Do not describe the project as self-improving, self-training, or automatically evolving.
- Do not claim candidate rules are active before approval.
- Do not merge the v0.3.0 Release and post-release Stage B `main` changes into one version number.
- No independent cross-model validation claim is made in this draft.
