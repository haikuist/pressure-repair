# README Badge Suggestions

## Recommended block

Insert after the title and language-switch links, before the one-line product description:

```markdown
[![Latest release](https://img.shields.io/github/v/release/haikuist/pressure-repair?display_name=tag)](https://github.com/haikuist/pressure-repair/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.12-3.13](https://img.shields.io/badge/python-3.12--3.13-blue.svg)](skills/pressure-repair/scripts/repair_rules.py)
[![Status: experimental](https://img.shields.io/badge/status-experimental-orange.svg)](https://github.com/haikuist/pressure-repair)
```

## Rationale

| Badge | Why it fits | Source behavior |
| --- | --- | --- |
| Latest release | Points users to the actual tagged Release | Dynamically reads the repository's latest Release; currently v0.8.5 |
| MIT | Matches the repository's `LICENSE` | Static label linked to the local license file |
| Python 3.12-3.13 | Matches the supported Python range of the local rule helper and hooks (minimum 3.12; 3.14 not yet supported) | Static label linked to `skills/pressure-repair/scripts/repair_rules.py` |
| Experimental | Matches the repository description and avoids overstating maturity | Static status label linked to the repository |

## Presentation notes

- Keep the badge row to these four items; additional badges would add noise without explaining the recovery behavior.
- Add a nearby version note when documenting `main`: **“Latest Release: v0.8.5, including host adapters, candidate hooks, diagnostics, data-safety and parity fixes, CI, and regression tests.”** The dynamic release badge alone cannot communicate that distinction.
- Use the same badge order in `README.md` and `README.zh-CN.md`; translate only the alt text if desired.

## Badges not recommended now

- **CI/build passing:** `.github/workflows/ci.yml` runs unit tests and release validation on Windows, macOS, and Linux; add this badge after a verified public run.
- **Cross-model validated:** the current source does not support that claim.
- **Downloads or stars:** popularity counts do not explain fitness or reliability.
- **Self-improving / autonomous learning:** these capabilities are not implemented and would be misleading.
