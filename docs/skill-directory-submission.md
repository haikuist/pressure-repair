# Skill Directory Submission Draft — Pressure Repair

**Status: draft only; not submitted. Adapt field names to the target directory's actual form.**

## Identity

| Field | Draft value |
| --- | --- |
| Display name | Pressure Repair |
| Slug / package name | `pressure-repair` |
| Tagline | Repair the verified gap, not the whole deliverable. |
| Current Release | v0.8.1 |
| Development status | Experimental; host adapters, Stage B candidate hooks, `doctor`/`status` diagnostics, data-safety and parity fixes, and CI included in v0.8.1 |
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

- v0.8.1 provides local, project-scoped approved rules, session-start loading, candidate hooks, `doctor`/`status` diagnostics, version-safe rule storage, shared-lock legacy migration, cross-host parity fixes, CI release validation, and shared-store adapters for WorkBuddy, DSH, and Antigravity.
- Stage B is included: rework-prompt detection, inactive `suggested` candidates, explicit `approve` / `dismiss` management, and prompt-time surfacing of relevant approved rules.
- Only `on` rules are active. Current user instructions always override stored rules.
- Storage is local JSON; the helper uses only the Python 3 standard library and makes no network calls.

## Suggested category

**Developer Tools → Agent Skills / Workflow Reliability**

If the target directory uses a flat taxonomy, select **Developer Tools** or **AI Agents**. Do not classify it as a coding, writing, research, or media production suite; those remain domain-workflow responsibilities.

## Suggested tags

`agent-skills`, `ai-agents`, `feedback`, `rework`, `error-recovery`, `scope-protection`, `claude-code`, `codex`, `hooks`, `local-storage`, `python-3`, `experimental`

## Compatibility and requirements

- Codex: plugin marketplace and CLI plugin browser tested on a real host; manual user or repository skill placement is also documented.
- WorkBuddy 5.13.2, DSH 0.3.0-rc.4, and Antigravity 2.41.3: adapters tested on real hosts.
- Claude Code: tested on Windows 2.1.353 against a DeepSeek-compatible endpoint; other platforms and the remaining lifecycle steps are not claimed as tested.
- Python 3 is required for the local rule helper and hooks.
- No runtime service, database, third-party Python package, model training, or network-backed memory is required.

## Links

| Field | URL |
| --- | --- |
| Homepage / repository | https://github.com/hchengrui9-del/pressure-repair |
| Release | https://github.com/hchengrui9-del/pressure-repair/releases/tag/v0.8.1 |
| Installation (English) | https://github.com/hchengrui9-del/pressure-repair/blob/main/README.md#install |
| 安装说明（中文） | https://github.com/hchengrui9-del/pressure-repair/blob/main/README.zh-CN.md#安装 |
| Rule helper source | https://github.com/hchengrui9-del/pressure-repair/blob/main/skills/pressure-repair/scripts/repair_rules.py |
| License | https://github.com/hchengrui9-del/pressure-repair/blob/main/LICENSE |

## Review notes

- Do not describe the project as self-improving, self-training, or automatically evolving.
- Do not claim candidate rules are active before approval.
- Stage B candidate hooks, host adapters, `doctor`/`status` diagnostics, data-safety and parity fixes, and CI release validation are part of the v0.8.1 Release.
- Claude Code was tested on Windows against a DeepSeek-compatible endpoint; other platforms and the remaining lifecycle steps are not claimed as tested.
- No independent cross-model validation claim is made in this draft.
