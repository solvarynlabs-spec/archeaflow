# Stage 6 architecture assurance report

**Assurance date:** 2026-11-28  
**Mode:** read-only architecture assurance; no remediation applied  
**Authoritative parent tree:** `/Users/mohammedtayyib/Desktop/archeaFlow`  
**Adjacent adapter tree:** `/Users/mohammedtayyib/Desktop/ArcheaFlow_adapter_dev`  
**Immutable baseline:** `docs/architecture_audit_2026-11-28/`

## 1. Executive assurance verdict

Stage 6 produced sufficient evidence for an assurance determination. The architecture is structurally coherent at the entry, validation, identity, adapter-seam, canonical-data and reporting boundaries. No CRITICAL architectural integrity issue was identified: no path was found that silently rewrites existing Phase 3 records, corrupts Phase 4 `CURRENT` on validation failure, or launches nf-core children by default.

Approval is blocked by unresolved HIGH conditions in Phase 4 mixed-batch semantics and pre-publisher side effects, Nextflow runtime declarations, Python runtime consistency, container/database reproducibility, and effective-configuration identity. The verdict is therefore CONDITIONAL, not PASS. It is not INCOMPLETE because evidence was sufficient, and not FAIL because no critical integrity issue was demonstrated.

The verdict concerns architecture approval only. It is not a production-readiness or implementation-authorization statement.

## 2. Repository integrity

Before Stage 6: parent branch `feature/taxprofiler-mvp`, HEAD `ecf0004cc9f14651c5d50a1c5f64d4c6e6f0d45c`, staged 0, `git diff --check` clean, 20 modified tracked and 107 untracked paths. Adapter branch `feature/taxprofiler-mvp`, HEAD `7ca6f3ca84a3482867765ac4fb4dc8b6bcf04dc8`, staged 0, clean diff check, 2 untracked paths.

After Stage 6: branch, HEAD, staging, whitespace checks, modified tracked paths and adapter status are unchanged. Parent untracked paths increased from 107 to 117 solely because of the ten Stage 6 documentation artifacts. The immutable baseline hash set over 12 files is byte-identical before and after. Full evidence: `repository_integrity_before_after.md`.

## 3. Workstream A findings — Phase 4 identity/compatibility

Supported canonical-only and legacy-only paths are source-consistent. The gate is submission-level (`workflows/archeaflow.nf:548-557`), one process publishes one generation (`modules/local/identity_publish_phase4/main.nf:38-39`), and the publisher transaction is locked and idempotent (`bin/identity/phase4_publisher.py:1295-1423`).

Unresolved conditions:

- **AF-A6-001 (HIGH, UNRESOLVED):** mixed-batch behavior has no explicit contract; baseline `architecture_evidence_matrix.md:210` contradicts the source `any` gate.
- **AF-A6-002 (HIGH, UNRESOLVED):** parent registers candidate bytes into Phase 3 (`phase4_parent.py:660-686`) before publisher validation (`phase4_publisher.py:171,183,392`), so an invalid heterogeneous batch can additively change Phase 3 while Phase 4 fails.
- **AF-A6-003 (MEDIUM):** empty candidates can publish a header-only generation and advance `CURRENT`.
- **AF-A6-004 (MEDIUM):** gate regex and publisher canonical identity rules are duplicated.
- **AF-A6-005 (MEDIUM):** nf-tests cover only gate-true cases.
- **AF-A6-006 (MEDIUM):** adapter handoff identity validation occurs late.

Full matrix: `phase4_compatibility_matrix.md`.

## 4. Workstream B findings — adapter and real execution

The adapter seam is opt-in (`nextflow.config:87-92`), pre-dispatch guards fail before scheduling (`adapter_integration/main.nf:34-56,76-131`), registry pins and native launchers are enforced (`../ArcheaFlow_adapter_dev/core/registry.py:980-1042`), and result envelopes fail closed (`adapter_result_consumer/main.nf:156-244,263-494`). These are verified controls (AF-B6-01 through AF-B6-05).

Real child execution is **PROVEN for historical artifacts**. Independently inspected evidence includes:

- `../ArcheaFlow_adapter_dev/runs/parent_combined_2M/params_v18.yml:1-5` (`skip_adapters: false`, adapter root);
- `../ArcheaFlow_adapter_dev/runs/parent_combined_2M/nextflow_v18.stdout.log:14-29,41-49` (adapter dispatch and `Status: SUCCESS`, `Exit status: 0`);
- `results_v18/pipeline_info/execution_trace_2026-11-19_02-22-14.txt:2-7,12,15,23` (adapter dispatch/consumer/canonical tasks `COMPLETED` exit 0);
- three real native `adapter_result.yml` bundles with `nextflow run nf-core/mag:5.5.0`, `nf-core/funcscan:4.0.0`, and `nf-core/taxprofiler:2.0.1`, each `adapter_status: OK`, `execution_status: SUCCESS`, `exit_code: 0`;
- `../ArcheaFlow_adapter_dev/runs/taxprofiler_real_2M_guerrero_v3/results/normalized/run_manifest.yml:1-31` with v1.1 handoff and successful Kraken2/Bracken stages.

Current-HEAD behavior remains IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED (AF-B6-06, AF-B6-08) because R18 predates parent HEAD `ecf0004` (2026-11-27) and adapter HEAD `7ca6f3c` (2026-11-26). AF-B6-07 records the runtime/config conflict and stale lifecycle docs. Full report: `adapter_execution_assurance.md`.

## 5. Workstream C findings — reproducibility

Reproducibility has the largest concentration of unresolved HIGH conditions:

- **AF-C6-001 (HIGH):** `nextflow.config:15` (`>=26.04.0`), `nextflow.config:701` (`!>=25.04.0`), and TaxProfiler `>=25.10.4` conflict.
- **AF-C6-003 (HIGH):** identity `==3.12.4`, CI `3.11`, module conda `3.10/3.11/3.12` and host `python3` assumptions conflict.
- **AF-C6-006 (HIGH):** all declared container images use mutable tags; no digest pinning found.
- **AF-C6-007 (HIGH):** reports/trace record `container_engine` only, not image identity.
- **AF-C6-008 (HIGH):** database fingerprints exist but lack version/release/provider checksum.
- **AF-C6-009 (HIGH):** fingerprint stamps are read, never recomputed at run time.
- **AF-C6-011 (HIGH):** profile name and command line do not identify effective resolved config.

Medium/low items cover CI matrix, labels vs executable versions, omitted helper versions, fingerprint doc drift, host dependencies, source-label identity and PLANNED/LEGACY exclusions. Full matrix: `reproducibility_matrix.md`.

## 6. Workstream D findings — data contracts

- **AF-D6-001 (MEDIUM, VERIFIED):** FUNCScan handoff producer and parent gate omit `manifest_version`; MAG/TaxProfiler enforce v1.1.
- **AF-D6-002 (MEDIUM, PLANNED):** `candidate_manifest.json` has a builder/docs/dispatcher reachability but no DAG invocation, emit, publish path, or in-repo consumer.
- **AF-D6-003 (MEDIUM, VERIFIED):** helper versions are emitted but omitted from master `software_versions.yml`.
- **AF-D6-004 (MEDIUM, VERIFIED):** host Python fallback is fail-loud but does not enforce pinned versions under container profiles.
- **AF-D6-005/006/007 (LOW, VERIFIED):** canonical ownership, validation hard gate, and derived-report boundary are implemented; residual doc/schema drift and absent CAZyme source manifest remain.

Full report: `data_contract_assurance.md`.

## 7. Workstream E findings — configuration/documentation integrity

- **AF-E6-001 (HIGH, UNRESOLVED):** no developer can infer one supported Nextflow runtime without reconciling conflicting docs/config/CI.
- **AF-E6-002 (MEDIUM):** `withName:'docker'` at `nextflow.config:659-662` is genuinely dead.
- **AF-E6-003 through AF-E6-006 (MEDIUM, LEGACY):** lifecycle order, adapter-wiring, lifecycle-readiness and provenance comments/docs contradict current code.
- **AF-E6-007 (MEDIUM):** helper/identity versions absent from master record.
- **AF-E6-008 through AF-E6-015 (MEDIUM/LOW):** inactive no-ops, unused parameters, redundant aliases, stale schema decision, and omitted adapter schema params.

Full report: `configuration_documentation_assurance.md`.

## 8. Critical and high-risk issues

### Critical

None identified.

### High unresolved approval conditions

AF-A6-001, AF-A6-002, AF-C6-001/AF-E6-001, AF-C6-003, AF-C6-006, AF-C6-007, AF-C6-008, AF-C6-009, AF-C6-011.

### High verified controls

AF-B6-03 (dispatch identity/path guards), AF-B6-04 (registry/launchers), AF-B6-05 (envelope validation). These are high-severity failure domains with verified controls, not unresolved blockers.

The complete 50-finding index is in `architecture_findings_register.md`.

## 9. Recommended remediation sequence

1. Obtain architecture-lead decisions on mixed/empty Phase 4 policy, supported Nextflow runtime, reproducibility acceptance bar, candidate manifest status, FUNCScan version policy, helper-version artifact model, and effective-config schema.
2. Resolve high unresolved conditions: AF-A6-001/002, AF-C6-001/003/006/007/008/009/011, AF-E6-001.
3. Capture current-HEAD real execution evidence under separate authorization (AF-B6-06/08).
4. Close medium contract/config gaps: helper versions, candidate manifest, FUNCScan version, dead selectors, schema coverage, stale docs.
5. Apply low-severity hygiene only after contract decisions are fixed.

Detailed proposed changes, compatibility notes and regression requirements are in `stage6_change_recommendations.md`. No recommendation was applied.

## 10. Items requiring architecture-lead decisions

| Area | Finding IDs | Decision |
|---|---|---|
| Phase 4 mixed/empty batches | AF-A6-001/002/003/004/005 | Fail whole batch, per-sample publication, or explicit mixed-mode; header-only generation policy. |
| Nextflow runtime | AF-C6-001, AF-E6-001, AF-B6-07, AF-C6-002 | One manifest floor plus TaxProfiler exception policy; CI pinning. |
| Reproducibility bar | AF-C6-006 through AF-C6-011 | Require container digests, DB release/checksum, run-time verification, effective-config hash. |
| Candidate manifest | AF-D6-002 | Current production handoff or formally deferred. |
| FUNCScan handoff version | AF-D6-001 | Mandatory, optional with legacy mode, or intentionally absent. |
| Helper version record | AF-C6-005, AF-E6-007, AF-D6-003 | Master `software_versions.yml` or separate helper artifact. |
| Provenance schema | AF-C6-011/012/013 | Which resolved config, host paths, env vars and source digest are mandatory. |

## 11. Explicit source-code modification statement

No source code was modified during Stage 6. Specifically, no `.nf`, `.py`, `.config`, schema, test or workflow file was changed; no workflow was executed; no Git index, branch, commit, stash, reset, checkout, clean, or worktree operation occurred; no dependency, container, or database was installed, pulled, upgraded, or downloaded. The immutable architecture audit baseline was not altered. The only repository additions are the ten Stage 6 documentation artifacts under `docs/architecture_assurance_2026-11-28/`.

STAGE 6 CONDITIONAL — Approval blocked by identified conditions.
