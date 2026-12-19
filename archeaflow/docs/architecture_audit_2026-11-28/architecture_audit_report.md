# ArcheaFlow architecture integrity audit report

**Audit date:** 2026-11-28  
**Mode:** high-priority, read-only architecture audit  
**Authoritative parent tree:** `/Users/mohammedtayyib/Desktop/archeaFlow`  
**Adjacent adapter tree:** `/Users/mohammedtayyib/Desktop/ArcheaFlow_adapter_dev`

## 1. Executive summary

This audit produced an evidence-backed model of ArcheaFlow before proposing or making any changes. The current parent working tree was treated as authoritative, including the documented uncommitted Phase 4 wiring. Generated DAGs and the untracked `archeaflow-source/` snapshot were explicitly excluded as complete architecture sources.

The resulting inventory contains **112 components**, **125 connections**, **14 external dependencies**, and **12 output contracts**. Every component and connection carries at least one source reference; every edge uses one of the eight required relationship kinds and one of the required status values. The three maps were generated from the inventory, not hand-populated from assumptions.

The architecture is coherent at the boundary level: input validation gates all scientific routes, the adapter seam is opt-in and file-only, identity publication is isolated under an authoritative identity root, and the canonical TSV family is a hard-gated authoritative dataset with reports derived from it. The largest open risks are operational rather than structural: conflicting Nextflow version declarations, unproven real nf-core child execution, unverified external database/image contents, stale documentation, and an uncommitted working tree that differs from a clean checkout.

**No production source code was modified during this audit.** Only new documentation artifacts were created under `docs/architecture_audit_2026-11-28/`.

## 2. Scope, authority, and method

### 2.1 Authority

- Parent branch: `feature/taxprofiler-mvp`
- Parent HEAD before and after: `ecf0004cc9f14651c5d50a1c5f64d4c6e6f0d45c`
- Adapter branch: `feature/taxprofiler-mvp`
- Adapter HEAD before and after: `7ca6f3ca84a3482867765ac4fb4dc8b6bcf04dc8`
- Current parent working tree is authoritative.
- `archeaflow-source/`, `archeaflow-source.zip`, generated DAG exports, and stale historical docs are comparison-only.
- Stale docs/comments were retained as evidence of intent, not treated as current behavior.

### 2.2 Read-only constraints honored

No `.nf`, `.py`, `.config`, schema, or test file was changed. No workflow was re-run. No Git index change, commit, branch change, stash, reset, checkout, clean, or worktree operation occurred. No existing file was removed, overwritten, or renamed.

### 2.3 Evidence method

- Source files were read directly with line-numbered references.
- Written tests and handoff notes were read as evidence; test-pass claims are attributed to those records and were not independently reproduced in this audit.
- Parent/adapter boundary evidence included request construction, dispatch, CLI/registry lifecycle, result consumption, handoff contracts, failure propagation, and adapter-owned provenance.
- A validator in `generate_architecture_artifacts.mjs` checks unique IDs, known relationship/status vocabularies, valid endpoint references, and non-empty evidence arrays before emitting the evidence matrix and maps.

## 3. Repository integrity: before and after

| Check | Parent before | Parent after | Adapter before | Adapter after |
|---|---:|---:|---:|---:|
| Branch | `feature/taxprofiler-mvp` | `feature/taxprofiler-mvp` | `feature/taxprofiler-mvp` | `feature/taxprofiler-mvp` |
| HEAD | `ecf0004cc9f14651c5d50a1c5f64d4c6e6f0d45c` | unchanged | `7ca6f3ca84a3482867765ac4fb4dc8b6bcf04dc8` | unchanged |
| Staged entries | 0 | 0 | 0 | 0 |
| `git diff --check` | clean | clean | clean | clean |
| Modified tracked paths | 20 | 20 | 0 | 0 |
| Untracked paths (`-uall`) | 95 | 107 | 2 | 2 |
| Total status entries | 115 | 127 | 2 | 2 |

### Unexpected differences

**None.** The only status difference in the parent repository is the addition of the 12 expected documentation artifacts under `docs/architecture_audit_2026-11-28/`. The adapter repository status is byte-for-byte identical to its baseline. Branch, HEAD, staging, and whitespace checks are unchanged in both repositories.

The 20 pre-existing parent modified tracked files and 95 pre-existing untracked paths were preserved exactly as found.

## 4. Components discovered

### 4.1 Inventory totals

| Category | Count |
|---|---:|
| Total components | 112 |
| Entry point | 1 |
| Configuration components | 5 |
| Workflow orchestrator | 1 |
| Subworkflow nodes | 17 |
| Module processes | 38 |
| Helpers | 12 |
| Helper group | 1 |
| Adapter components | 10 |
| Contracts/schemas | 4 |
| Conditions/gates | 8 |
| Artifacts | 14 |
| Planned stage | 1 |

### 4.2 Component status distribution

| Status | Count |
|---|---:|
| implemented+verified | 64 |
| optional-conditional | 41 |
| implemented-not-independently-verified | 3 |
| development-only | 1 |
| legacy | 1 |
| planned | 1 |
| unresolved | 1 |

### 4.3 Connection distribution

| Relationship | Count | Status | Count |
|---|---:|---|---:|
| `CALLS` | 44 | `verified` | 117 |
| `DATA_CHANNEL` | 27 | `planned` | 1 |
| `VALIDATES` | 19 | `unresolved` | 7 |
| `HANDOFF` | 11 | `inferred` | 0 |
| `WRITES_OUTPUT` | 9 |  |  |
| `PUBLISHES` | 8 |  |  |
| `IMPORTS` | 5 |  |  |
| `READS_DATABASE` | 2 |  |  |
| **Total** | **125** | **Total** | **125** |

The `inferred` status is defined in the vocabulary but was not needed; no edge in the verified inventory relies on an inferred relationship.

### 4.4 Eight master lines and interchanges

The master view uses eight required colored lines plus a grey configuration/control line:

1. Input and validation
2. Assembly and MAG generation
3. Quality control
4. Functional annotation
5. Comparative genomics
6. Adapter integration
7. Identity lifecycle
8. Canonical data and reporting

Double-ring interchange nodes mark ownership/control seams such as `main.nf`, `workflows/archeaflow.nf`, `INPUT_VALIDATION`, `QC`, `FUNCTIONAL_ANNOTATION`, `COMPARATIVE_GENOMICS`, `CANONICAL_DATA`, `ADAPTER_INTEGRATION`, `P_CANONICAL_TABLES`, `IDENTITY_PUBLISH_PHASE4`, `ADAPTER_DISPATCH`, `ADAPTER_RESULT_CONSUMER`, and `REPORTING`.

## 5. Verified boundaries

1. **Authority boundary.** The current parent tree wins over generated DAGs and snapshots. Phase 4 remains represented as uncommitted but implemented and test-verified from Stage 5; authoritative Phase 3 records are not rewritten by Phase 4.

2. **Entry/configuration boundary.** `main.nf` initializes, calls the master workflow, aggregates versions, and registers completion; configuration controls behavior but does not execute scientific work (`main.nf:13-85`; `workflows/archeaflow.nf:37-1535`).

3. **Input boundary.** `INPUT_VALIDATION` gates all FASTA/read routes before scientific processes, adapter requests, identity digests, or canonical builders (`subworkflows/local/input_validation.nf:36-115,119-284`).

4. **Parent/adapter boundary.** The seam is opt-in (`skip_adapters=false`) and file-only: `execution_request.yml` → `python -m core.cli run` → `adapter_result.yml` → parent consumer. The parent does not import adapter Python in-process (`nextflow.config:87-97`; `modules/local/adapter_dispatch/main.nf:58-307`).

5. **Ownership boundary.** Parent owns capability decisions, request identity, input roles, canonical registration, and Phase 2/3/4 provenance. Adapter owns parameter validation, native staging, nf-core command construction, output parsing, normalization, `validate_outputs` where implemented, and adapter provenance (`bin/capability_planner.py:139-171`; `../ArcheaFlow_adapter_dev/core/registry.py:1050-1302`).

6. **Identity boundary.** Identity root is isolated and lock-capable; Phase 4 uses one submission-level process, one `publish_generation` call, immutable generations, `CURRENT`, and all-or-none commit. Only receipt/audit JSON leaves the identity root (`workflows/archeaflow.nf:396-448,545-594`; `bin/identity/phase4_publisher.py:1266-1423`; `conf/modules.config:217-227`).

7. **Canonical/reporting boundary.** Canonical TSVs are authoritative; `validate_canonical.py` is a hard gate; CAZyme/Atlas/MultiQC reports are derived views (`modules/local/canonical_tables/main.nf:42-171,434-489`; `subworkflows/local/reporting/main.nf:34-61`).

8. **Failure/fail-closed boundary.** Missing identity preflight, basename collisions, duplicate dispatch identity, unsafe bundle paths, malformed adapter envelopes, non-zero CLI exits, and canonical contract failures all stop or reject the run rather than silently producing success (`workflows/archeaflow.nf:396-448`; `subworkflows/local/adapter_integration/main.nf:24-90`; `bin/adapter_dispatch_paths.py:8-67`; `modules/local/adapter_result_consumer/main.nf:141-224`; `modules/local/canonical_tables/main.nf:434-489`).

Detailed boundary evidence is in `architecture_boundaries.md`.

## 6. Missing or ambiguous contracts

| Contract / component | Status | Evidence | Finding |
|---|---|---|---|
| Nextflow version contract | unresolved | `nextflow.config:15`; `nextflow.config:695-703`; `subworkflows/local/taxprofiler_request/main.nf:61-125` | `>=26.04.0`, `!>=25.04.0`, and `>=25.10.4` conflict. |
| `withName:'docker'` selector | unresolved | `nextflow.config:659-662` | Dead selector matches no process. |
| Adapter lifecycle order | unresolved/legacy | `../ArcheaFlow_adapter_dev/core/contracts/adapter_contract.yml:4-13`; `../ArcheaFlow_adapter_dev/core/registry.py:134-144` | Contract text lists `validate_outputs` before `normalize_outputs`; registry intentionally validates normalized output. |
| Helper version mixing | unresolved | `modules/local/capability_planner/main.nf:38-47`; `modules/local/identity_request_digest/main.nf:23-25`; `workflows/archeaflow.nf:596-601` | Emitted `versions.yml` is not mixed into the master record. |
| `candidate_manifest.json` | unresolved | `docs/DATA_CONTRACTS.md:1760-1768`; `bin/builders/build_candidate_manifest.py:1-44` | Documented TIA handoff has no current DAG invocation, emit, or publishDir. |
| FUNCScan manifest version | unresolved | `../ArcheaFlow_adapter_dev/adapters/funcscan/normalizer.py:662-671`; `modules/local/adapter_result_consumer/main.nf:246-438` | No explicit `manifest_version` observed, unlike MAG/TaxProfiler v1.1 gates. |
| Phase 4 batch rule | conditional/ambiguous | `workflows/archeaflow.nf:545-557`; `modules/local/identity_publish_phase4/main.nf:38-39` | Mixed legacy/canonical batches are not explicitly resolved. |
| Native child execution | planned/unverified | `../ArcheaFlow_adapter_dev/adapters/*/executor.py` | Commands and fake runner exist; no real nf-core execution was proven here. |
| Database/image fingerprints | unresolved | `nextflow.config:250-340`; `main.nf:44-62` | External database versions/checksums and container digests are not established in source. |
| Host Python wheels/libraries | unresolved | `modules/local/canonical_tables/main.nf:161-184`; `modules/local/merge_qc/main.nf:45-65` | Python-only processes assume host pandas/PyYAML under container profiles. |
| Stale documentation/comments | legacy | `docs/ADAPTER_INTEGRATION_ARCHITECTURE.md:3`; `bin/adapter_provenance.py:4-11`; `modules/local/adapter_result_consumer/main.nf:446-452` | Docs/comments contradict current wiring and provenance implementation. |
| Network analysis | planned | `workflows/archeaflow.nf:1367-1382` | `--skip_network` is forward-compatible, but no network subworkflow exists. |

## 7. Principal risks

High-severity risks are:

- **R01 — uncommitted authoritative tree:** a clean checkout may not reproduce this architecture.
- **R02 — native child execution unverified:** real nf-core/container/database behavior is not proven.
- **R03 — conflicting Nextflow version declarations:** no single supported runtime can be inferred from config.
- **R04 — external database/image provenance:** reproducibility depends on unestablished external facts.

Medium-severity risks include weaker TaxProfiler parent-boundary coverage, stale documents, mixed-batch Phase 4 ambiguity, absent `candidate_manifest.json` wiring, FUNCScan manifest-version asymmetry, host Python assumptions, dead config selector, planned-only network stage, omitted helper versions, and stale DAG artifacts.

Full risk detail, mitigations, and open questions are in `architecture_risks_and_open_questions.md`.

## 8. Generation and rendering commands

Inventory validator and text/mermaid generator:

```bash
node docs/architecture_audit_2026-11-28/generate_architecture_artifacts.mjs
```

Renderer preparation (already completed in this environment):

```bash
npx -y puppeteer browsers install chrome-headless-shell
```

Verified renderer version: `@mermaid-js/mermaid-cli` 12.2.0. Final successful SVG rendering commands:

```bash
npx -y @mermaid-js/mermaid-cli \
  -i docs/architecture_audit_2026-11-28/archeaflow_master_subway_map.mmd \
  -o docs/architecture_audit_2026-11-28/archeaflow_master_subway_map.svg \
  --size 9000 -b white -s 1

npx -y @mermaid-js/mermaid-cli \
  -i docs/architecture_audit_2026-11-28/archeaflow_identity_adapter_map.mmd \
  -o docs/architecture_audit_2026-11-28/archeaflow_identity_adapter_map.svg \
  --size 5200 -b white -s 1

npx -y @mermaid-js/mermaid-cli \
  -i docs/architecture_audit_2026-11-28/archeaflow_scientific_workflow_map.mmd \
  -o docs/architecture_audit_2026-11-28/archeaflow_scientific_workflow_map.svg \
  --size 5200 -b white -s 1
```

Note: Mermaid CLI 12.2.0 does not support the older `-w` width flag; `--size` was used successfully. Preview PNGs were rendered only to the temporary audit directory and are not repository deliverables.

Rendered SVG viewBoxes:

| Map | ViewBox |
|---|---|
| Master subway | `8244.056640625 × 3675.119140625` |
| Identity/adapter | `4323.22412109375 × 4244.00146484375` |
| Scientific workflow | `4531.0625 × 4751.04296875` |

## 9. Exact artifact list

All paths are relative to `/Users/mohammedtayyib/Desktop/archeaFlow`:

1. `docs/architecture_audit_2026-11-28/architecture_inventory.json`
2. `docs/architecture_audit_2026-11-28/architecture_evidence_matrix.md`
3. `docs/architecture_audit_2026-11-28/archeaflow_master_subway_map.mmd`
4. `docs/architecture_audit_2026-11-28/archeaflow_master_subway_map.svg`
5. `docs/architecture_audit_2026-11-28/archeaflow_identity_adapter_map.svg`
6. `docs/architecture_audit_2026-11-28/archeaflow_scientific_workflow_map.svg`
7. `docs/architecture_audit_2026-11-28/architecture_boundaries.md`
8. `docs/architecture_audit_2026-11-28/architecture_risks_and_open_questions.md`
9. `docs/architecture_audit_2026-11-28/architecture_audit_report.md`
10. `docs/architecture_audit_2026-11-28/generate_architecture_artifacts.mjs`
11. `docs/architecture_audit_2026-11-28/archeaflow_identity_adapter_map.mmd`
12. `docs/architecture_audit_2026-11-28/archeaflow_scientific_workflow_map.mmd`

Required deliverables are items 1–9. Items 10–12 are the inventory-driven generator and its two intermediate Mermaid sources; they are included so the rendered SVGs can be reproduced exactly.

## 10. Final integrity statement

**Source code was not modified.** Specifically, this audit did not modify any `.nf`, `.py`, `.config`, schema, or test file; did not alter workflow wiring, identity formulas, contracts, or branch/commit/worktree state; did not stage, commit, stash, reset, checkout, or clean; and did not re-run any productive workflow. The only repository change is the addition of the 12 documentation artifacts listed above under `docs/architecture_audit_2026-11-28/`.
