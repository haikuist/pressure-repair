# Third-Party Notices

Pressure Repair is released under the MIT License (see `LICENSE`). The
implementation adapts small mechanisms from the projects below. None of these
projects is bundled as a runtime dependency.

## claude-mem

- Repository: https://github.com/thedotmack/claude-mem
- License: Apache-2.0
- Copyright: Copyright 2026 Alex Newman
- Referenced upstream files: `src/services/work-view/my-rules.mjs` and
  `src/services/work-view/my-rules.d.mts`.
- How used: the rule model in `skills/pressure-repair/scripts/repair_rules.py`
  adapts if-then rule fields, status handling, bilingual rule similarity, and
  negation/quantity/path constraint guards.
- License text: `licenses/Apache-2.0.txt`
- Upstream notice: `licenses/NOTICE-claude-mem.txt`

## obra/superpowers

- Repository: https://github.com/obra/superpowers
- License: MIT
- Copyright: Copyright (c) 2025 Jesse Vincent
- Referenced upstream files: `.codex-plugin/plugin.json`,
  `.claude-plugin/plugin.json`, `.agents/plugins/marketplace.json`, and
  `hooks/hooks.json`.
- How used: the multi-host plugin manifest/marketplace layout and SessionStart
  hook response convention.
- License text: `licenses/MIT-superpowers.txt`

## mem0

- Repository: https://github.com/mem0ai/mem0
- License: Apache-2.0
- Referenced upstream files: `integrations/codex-plugin/hooks/hooks.json` and
  `integrations/codex-plugin/skills/{remember,forget,search}/SKILL.md`.
- How used: explicit user-invoked management boundaries, prompt-time context
  injection, and confirmation/delete behavior for saved memory entries.
- License text: `licenses/Apache-2.0.txt`
- No separate root `NOTICE` file was present in the upstream repository when
  checked on 2026-12-19.

## modelcontextprotocol/servers

- Repository: https://github.com/modelcontextprotocol/servers
- License: MIT-to-Apache-2.0 transition (see upstream `src/memory/LICENSE`)
- Referenced upstream files: `src/memory/index.ts` and
  `src/memory/__tests__/{atomic-save,file-lock,win32-file-path}.test.ts`.
- How used: the local JSON persistence, temp-file plus atomic replace, and
  lock-file pattern in `skills/pressure-repair/scripts/repair_rules.py`.
- License and transition text: `licenses/MCP-memory-LICENSE.txt`

## mcp-memory-service

- Repository: https://github.com/doobidoo/mcp-memory-service
- License: Apache-2.0
- Copyright: Copyright 2024 Heinrich Krupp
- Referenced upstream files: `claude-hooks/utilities/auto-capture-patterns.js`,
  `claude-hooks/core/auto-capture-hook.js`, and `codex/memory-hook.js`.
- How used: the prompt-level rework signal detection and candidate-capture
  pattern in `skills/pressure-repair/scripts/repair_rules.py`.
- License text: `licenses/Apache-2.0.txt`
- Upstream notice: `licenses/NOTICE-mcp-memory-service.txt`

## License texts

- `licenses/Apache-2.0.txt`: Apache License 2.0, applicable to Apache-2.0
  material above.
- `licenses/MIT-superpowers.txt`: MIT license and copyright notice for
  obra/superpowers.
- `licenses/NOTICE-claude-mem.txt`: upstream NOTICE for claude-mem.
- `licenses/NOTICE-mcp-memory-service.txt`: upstream NOTICE for
  mcp-memory-service.
- `licenses/MCP-memory-LICENSE.txt`: upstream transition notice and license for
  modelcontextprotocol/servers/src/memory.
