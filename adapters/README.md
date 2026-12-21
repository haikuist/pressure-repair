# Host adapters

The skill layer (`skills/pressure-repair/`) is portable. Automatic rule
injection and rework listening need host events, so each host gets a thin
adapter. All adapters share one local rule store:
`~/.pressure-repair/rules.json`.

| Host | Adapter | Status |
| --- | --- | --- |
| Codex | repository root (`.codex-plugin/`, `hooks/codex-hooks.json`) | Tested on a real host |
| WorkBuddy | [`workbuddy/`](workbuddy/README.md) | Tested on a real host (5.13.2) |
| DeepSeek Harness (DSH) | [`dsh/`](dsh/README.md) | Tested on a real host (0.3.0-rc.4) |
| Antigravity | [`antigravity/`](antigravity/README.md) | Tested on a real host (2.41.3); enabled by default |
| Claude Code | repository root (`.claude-plugin/`, `hooks/hooks.json`) | Tested on Windows 2.1.353 with a DeepSeek-compatible endpoint; other platforms untested |

Install only one form per host. Do not combine an adapter with a manual
skill copy on the same host.

Host not listed? See [ADAPTING.md](../ADAPTING.md): the contract an agent
needs to adapt Pressure Repair to a new host by itself, and how to verify
the result. If the host has no hook/event mechanism, fall back to the
skill layer only — the protocol and manual rule management still work,
automatic injection and candidate extraction do not.
