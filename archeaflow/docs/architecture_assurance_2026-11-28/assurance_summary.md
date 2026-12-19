# Stage 6 architecture assurance summary

**Assurance date:** 2026-11-28  
**Mode:** read-only architecture assurance; no remediation applied  
**Authoritative parent tree:** `/Users/mohammedtayyib/Desktop/archeaFlow`  
**Adjacent adapter tree:** `/Users/mohammedtayyib/Desktop/ArcheaFlow_adapter_dev`  
**Immutable baseline:** `docs/architecture_audit_2026-11-28/` (not modified)

## 1. Executive assurance verdict

**STAGE 6 CONDITIONAL — Approval blocked by identified conditions.**

Stage 6 produced sufficient evidence to make an assurance determination. The architecture is structurally coherent at the entry, validation, identity, adapter-seam, canonical-data and reporting boundaries. No CRITICAL architectural integrity issue was identified: no path was found that silently rewrites existing Phase 3 records, corrupts the Phase 4 `CURRENT` pointer on validation failure, or triggers child execution by default.

Architecture approval is nevertheless blocked by unresolved HIGH conditions in Phase 4 mixed-batch semantics, pre-publisher side effects, Nextflow runtime declarations, Python runtime consistency, container/database reproducibility and effective-configuration identity. These are conditions for approval, not proof that the current implementation is unsafe for every use.

## 2. Authority and method

- Parent working tree is authoritative; generated DAGs, `archeaflow-source/`, `archeaflow-source.zip`, and stale docs remain comparison-only.
- Prior audit documentation is immutable; Stage 6 artifacts exist only in `docs/architecture_assurance_2026-11-28/`.
- Parent branch/HEAD at snapshot: `feature/taxprofiler-mvp` / `ecf0004cc9f14651c5d50a1c5f64d4c6e6f0d45c`.
- Adapter branch/HEAD at snapshot: `feature/taxprofiler-mvp` / `7ca6f3ca84a3482867765ac4fb4dc8b6bcf04dc8`.
- Source, test, docs and pre-existing result artifacts were read directly. No workflow, test, container pull, database read, install, download, Git mutation, or source edit was performed.

Evidence classifications: **VERIFIED**, **IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED**, **UNRESOLVED**, **PLANNED**, **LEGACY**, **NOT_APPLICABLE**.

## 3. Workstream outcomes

| Workstream | Result | Key evidence | Deliverable |
|---|---|---|---|
| A — Phase 4 identity/compatibility | Supported canonical-only and legacy-only paths are source-consistent. Mixed-batch policy remains unresolved and parent+publisher path is not end-to-end atomic for heterogeneous candidates. | `workflows/archeaflow.nf:548-557`; `bin/identity/phase4_parent.py:660-696`; `bin/identity/phase4_publisher.py:171,183,392,1266-1423` | `phase4_compatibility_matrix.md` |
| B — Adapter/real execution | Opt-in seam, dispatch guards, registry pins and result validation are verified. Historical real parent→adapter→nf-core execution is PROVEN. Current-HEAD delta lacks real artifacts. | `nextflow.config:87-92`; `adapter_integration/main.nf:34-56,76-131`; R18 stdout/trace/result bundles; RV3 TaxProfiler artifacts | `adapter_execution_assurance.md` |
| C — Reproducibility | Multiple unresolved HIGH gaps: conflicting Nextflow runtime, Python pins, unpinned containers, missing image identity, incomplete database release/checksum, no run-time fingerprint verification, no effective-config identity. | `nextflow.config:15,701`; `bin/collate_versions.py:128-136`; `bin/fingerprint_database.py`; `docs/DATABASE_SETUP.md` | `reproducibility_matrix.md` |
| D — Data contracts | FUNCScan version asymmetry and unwired candidate manifest confirmed. Canonical ownership/hard gate/report boundary are implemented. Helper versions omitted and host Python assumptions remain. | `funcscan/normalizer.py:630-672`; `build_candidate_manifest.py`; `canonical_tables/main.nf:434-489` | `data_contract_assurance.md` |
| E — Configuration/docs integrity | Nextflow declarations conflict; Docker selector dead; lifecycle/provenance docs stale; several parameters inactive/redundant; schema omits used adapter params. | `nextflow.config:15,701,659-662`; stale adapter docs; `nextflow_schema.json` gaps | `configuration_documentation_assurance.md` |

## 4. Consolidated approval conditions

### Unresolved HIGH conditions

| Finding(s) | Condition |
|---|---|
| AF-A6-001 | Mixed legacy/canonical Phase 4 policy is explicitly unresolved and baseline evidence contradicts the source gate. |
| AF-A6-002 | Parent registers heterogeneous candidate bytes into Phase 3 before publisher validation; failed Phase 4 can additively change authoritative Phase 3 storage. |
| AF-C6-001 / AF-E6-001 | Nextflow version declarations conflict: `>=26.04.0`, `!>=25.04.0`, and TaxProfiler `>=25.10.4`. |
| AF-C6-003 | Python pins conflict across identity (`==3.12.4`), CI (`3.11`), modules (`3.10/3.11/3.12`) and host paths. |
| AF-C6-006 | All 24 container directives use mutable tags; no digest pinning found. |
| AF-C6-007 | Run reports and trace omit container identity. |
| AF-C6-008 | Database stamps include a content fingerprint but no version/release/provider checksum. |
| AF-C6-009 | Existing fingerprint stamps are trusted and never recomputed at run time. |
| AF-C6-011 | Profile name and command line do not identify effective resolved configuration. |

### HIGH verified controls — not unresolved blockers

| Finding(s) | Control |
|---|---|
| AF-B6-03 | Duplicate dispatch identity, empty `run_id`, and staged basename collisions fail before dispatch. |
| AF-B6-04 | Adapter registry pins and native launchers are enforced; duplicated child pipeline config remains a separate medium issue. |
| AF-B6-05 | Adapter result envelopes fail closed on status, exit code, containment and handoff shape. |

### Real execution nuance

Baseline R02 ("native child execution unverified") is resolved for historical artifacts: R18 proves real parent→adapter→nf-core execution for MAG, FUNCScan and TaxProfiler, and RV3 provides adapter-side TaxProfiler proof. This does **not** prove current-HEAD behavior: parent HEAD `ecf0004` (2026-11-27) and adapter HEAD `7ca6f3c` (2026-11-26) postdate R18 (2026-11-19). The current-HEAD delta remains IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED (AF-B6-06, AF-B6-08).

## 5. Repository integrity

Before assurance: parent branch `feature/taxprofiler-mvp`, HEAD unchanged, staged entries 0, `git diff --check` clean, 20 modified tracked and 107 untracked paths; adapter branch `feature/taxprofiler-mvp`, HEAD unchanged, staged 0, clean diff check, 2 untracked paths. Only expected Stage 6 documentation should be added. Full before/after evidence is in `repository_integrity_before_after.md`.

## 6. Recommended remediation sequence

1. Architecture-lead decisions: mixed/empty Phase 4 policy; supported Nextflow runtime; reproducibility acceptance bar; candidate manifest status; FUNCScan version policy; helper-version model; effective-config schema.
2. Resolve high conditions: AF-A6-001/002, AF-C6-001/003/006/007/008/009/011, AF-E6-001.
3. Capture current-HEAD real execution evidence under separate authorization (AF-B6-06/08).
4. Close medium contract/config gaps: helper versions, candidate manifest, FUNCScan version, dead selectors, schema coverage, stale docs.
5. Apply low-severity hygiene only after contract decisions are fixed.

Detailed proposals are in `stage6_change_recommendations.md`. No recommendation was applied.

## 7. Deliverables

1. `assurance_summary.md` — this document.
2. `phase4_compatibility_matrix.md`
3. `adapter_execution_assurance.md`
4. `reproducibility_matrix.md`
5. `data_contract_assurance.md`
6. `configuration_documentation_assurance.md`
7. `architecture_findings_register.md`
8. `stage6_change_recommendations.md`
9. `repository_integrity_before_after.md`
10. `stage6_assurance_report.md`

## 8. Final statement

Stage 6 was read-only. No `.nf`, `.py`, `.config`, schema, test, workflow, Git index, branch, commit, stash, reset, checkout, clean, worktree, dependency, database, or container state was modified. The only repository additions are the ten Stage 6 documentation artifacts listed above.
