# `docs/RELEASES/` — dated records

Everything in this directory is a **dated record**: an audit, a validation
report, or a freeze. Each states what was known and verified on its own date.

## The rule

**Files here are never back-edited.**

An audit's entire value is that it is evidence of what was true at a moment. A
back-edited audit is no longer evidence of anything — it cannot be cited, it
cannot be compared against a later one, and it quietly rewrites the project's
own account of how it learned what it knows.

When a finding is superseded, the audit gets a correction header at the top
pointing forward. The body stays as written.

## Why this directory exists at all

Dated audits and current-state documents used to live together in a flat
`docs/`. That is how `ARCHITECTURE.md` came to state that QC gating was
"reported, not enforced" while `usage.md`, two files away, documented the
`hard_gate` mode that enforces it. Neither author was careless; the directory
simply gave no signal about which files decay and which do not.

They decay differently, so they are stored differently.

| | `docs/*.md` | `docs/RELEASES/*.md` |
|---|---|---|
| Describes | current state | a specific date |
| When reality changes | **must be corrected** | gets a forward-pointing header |
| Authority on a conflict | **wins** | is history |
| Reader should act on it | yes | only for provenance |

## Contents

| File | Date | Subject |
|---|---|---|
| `AUDIT_REPORT.md` | Aug 2026 | Canonical data contract and builder layer |
| `FINAL_DEBUG_AUDIT.md` | Aug 2026 | Core release-candidate debugging audit |
| `FINAL_CORE_RELEASE_AUDIT.md` | Aug 2026 | Core release gate, blockers B1–B5 |
| `LAUNCH_READINESS_AUDIT.md` | 2026-08-11 | Distribution readiness and launch blockers |
| `ARCHAEAFLOW4_CORE_DATABASE_VALIDATION.md` | Aug 2026 | Database layer, gaps G1–G3 |
| `ARCHAEAFLOW4_TIA_INTEGRATION_AUDIT.md` | Aug 2026 | Core↔TIA integration, NOT_READY verdict |

`TIA_FREEZE.md` also belongs here if it is not already present — a freeze is a
dated decision, and the rule above is exactly what makes a freeze binding.

## Adding one

Date it in the header, state its scope, and state what it did **not** validate.
The last part is what makes an audit usable later: a reader six months on needs
to know the edge of what was checked, not only the centre.
