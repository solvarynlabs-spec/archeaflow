# ArcheaFlow architecture risks and open questions

*Audit date: 2026-11-28. Derived from the verified inventory and evidence matrix. This document records risks; it does not implement changes.*

## 1. Risk summary

| ID | Severity | Risk / open question | Current evidence | Impact if unresolved |
|---|---|---|---|---|
| R01 | High | Authoritative working tree is substantially uncommitted | Parent branch `feature/taxprofiler-mvp`, HEAD `ecf0004cc9f14651c5d50a1c5f64d4c6e6f0d45c`, staged diff empty, 20 modified tracked paths and 95 untracked paths before audit; adapter branch same name, HEAD `7ca6f3ca84a3482867765ac4fb4dc8b6bcf04dc8`, 2 untracked paths | A clean checkout of either branch may not match the architecture described here; audit line references can drift |
| R02 | High | Native nf-core child execution is constructed but not independently proven | `../ArcheaFlow_adapter_dev/adapters/mag/executor.py:83-204`; `../ArcheaFlow_adapter_dev/adapters/funcscan/executor.py:103-157`; `../ArcheaFlow_adapter_dev/adapters/taxprofiler/executor.py:150-224` | Real container availability, database usability, resource caps, and pipeline compatibility remain unverified |
| R03 | High | Nextflow version declarations conflict | `nextflow.config:15` (`>=26.04.0`) vs `nextflow.config:695-703` (`!>=25.04.0`) vs TaxProfiler gate `>=25.10.4` at `subworkflows/local/taxprofiler_request/main.nf:61-125` | Operators cannot infer one supported runtime from the config; child launch may fail on version-dependent behavior |
| R04 | High | Reference databases and container images are externally owned and unverified | `nextflow.config:250-340`; `main.nf:44-62`; `modules/local/checkm2/main.nf:5-10`; `modules/local/kraken2/main.nf:5-10` | Scientific reproducibility depends on database fingerprints and image contents not present in source |
| R05 | Medium | TaxProfiler parent-boundary evidence is weaker than MAG/FUNCScan | Registry fake-runner and executor tests exist, but no observed CLI-level parent-boundary fake test analogous to `tests/integration/test_parent_boundary_mock.py` for MAG/FUNCScan | Parent-side dispatch/result failures for TaxProfiler may be under-covered |
| R06 | Medium | Several documents/comments are stale | `docs/ADAPTER_INTEGRATION_ARCHITECTURE.md:3` says no production wiring; `../ArcheaFlow_adapter_dev/core/contracts/adapter_contract.yml:4-13` lists `validate_outputs` before `normalize_outputs`; `modules/local/adapter_result_consumer/main.nf:94-105,446-452` and `bin/adapter_provenance.py:4-11` say MAG/FUNCScan provenance is `NOT_IMPLEMENTED` | Readers may trust superseded contracts/comments over code; audit intent may be misread |
| R07 | Medium | Phase 4 legacy gate is ambiguous for mixed batches | `workflows/archeaflow.nf:545-557`; `modules/local/identity_publish_phase4/main.nf:38-39` | Mixed canonical/legacy sample labels may publish Phase 4 for canonical labels only, with no explicit whole-batch rule |
| R08 | Medium | `candidate_manifest.json` is documented but not wired into the current DAG | `docs/DATA_CONTRACTS.md:1760-1768`; `bin/builders/build_candidate_manifest.py:1-44` | A documented TIA handoff may be absent from real runs; consumers expecting it will fail or silently miss evidence |
| R09 | Medium | FUNCScan normalized handoff lacks explicit `manifest_version` | `../ArcheaFlow_adapter_dev/adapters/funcscan/normalizer.py:662-671`; compare MAG/TaxProfiler v1.1 rules at `modules/local/adapter_result_consumer/main.nf:246-438` | Versioned handoff validation is asymmetric across adapters; future schema changes may be hard to gate |
| R10 | Medium | Host Python assumptions under container profiles | `modules/local/canonical_tables/main.nf:161-184`; `modules/local/merge_qc/main.nf:45-65` | Container-profile runs may fail if Python 3.11, pandas 2.2, or PyYAML 6.0 are not present on the host |
| R11 | Medium | Dead configuration selector | `nextflow.config:659-662` (`withName:'docker'`) | Configuration appears to apply a resource rule that never matches any process |
| R12 | Medium | Network analysis is planned only | `--skip_network` handling at `workflows/archeaflow.nf:1367-1382`; no network subworkflow found | A documented parameter may be mistaken for an implemented analysis line |
| R13 | Medium | Identity/version receipts are not mixed into master software versions | `modules/local/capability_planner/main.nf:38-47`; `modules/local/identity_request_digest/main.nf:23-25`; `modules/local/identity_finalize_submission/main.nf:24-28`; `workflows/archeaflow.nf:596-601` | `software_versions.yml` may omit helper/identity tooling versions even though those processes emit `versions.yml` |
| R14 | Medium | Generated DAG artifacts are not authoritative architecture | Untracked `workflows/archeaflow.html`, `archeaflow-source/`, and `archeaflow-source.zip` exist in the parent tree; stale DAG lacks Phase 4 wiring | Reviewers may use a stale visualization as proof of current behavior |
| R15 | Low | Handoff claims are not independent proof | `../ArcheaFlow_adapter_dev/TAXPROFILER_IMPLEMENTATION_HANDOFF.md:1-5` claims green tests and complete implementation, but work is uncommitted and this audit did not execute tests | Operational readiness may be overstated if read without test artifacts |
| R16 | Low | Mermaid maps are large and require wide rendering | Master SVG viewBox `8244×3675`; identity `4323×4244`; scientific `4531×4751` | In-browser readability is reduced; the evidence matrix is the authoritative text companion |
| R17 | Low | Explicit self-edge in master view | `E054` records `C_ARCHEAFLOW_WORKFLOW → C_ARCHEAFLOW_WORKFLOW` for channel duplication/splitting at `workflows/archeaflow.nf:532-543` | Could be misread as a runtime loop rather than a channel fan-out guard |
| R18 | Low | Schema coverage is limited | Adapter request/result/run-manifest schemas are present but only small YAML mappings are copied by `bin/adapter_provenance.py:1-287`; `bin/adapter_dispatch_paths.py:8-67` caps path components at 200 chars | Malformed-but-parseable documents may pass beyond the narrow validated subset |

## 2. Detailed open questions

### 2.1 What runtime is actually supported?

The config contains three different version constraints. The parent gives one value for Nextflow compatibility, the manifest gives another, and TaxProfiler imposes a third minimum that the global manifest excludes. The adapter executor also rechecks the child runtime on the real launch path (`../ArcheaFlow_adapter_dev/adapters/taxprofiler/executor.py:150-224`). **Open question:** which declaration is authoritative for a production release, and should the global manifest be updated to include the TaxProfiler minimum?

### 2.2 Has any real native child pipeline succeeded end-to-end?

Evidence shows command construction and fake-runner wire tests. It does not show a real nf-core/MAG, FUNCScan, or TaxProfiler run with the configured images, databases, and resource caps. **Open question:** can the operations team provide one successful real child run per adapter, with provenance and result envelope retained?

### 2.3 Are database fingerprints and container digests pinned anywhere authoritative?

The parent records database specs in run provenance and validates path structure, but database contents, versions, and checksums are external facts. BioContainers tags are declared in modules but not verified here. **Open question:** where are the authoritative database manifests and image digests, and are they checked against the run provenance?

### 2.4 How should mixed legacy/canonical batches behave?

Phase 4 is enabled when any envelope sample ID matches lowercase 64-hex canonical form; non-matching labels are skipped without rewriting legacy outputs. Mixed batches therefore produce a partial Phase 4 publication. **Open question:** should a mixed batch fail closed, publish per-sample, or continue with explicit mixed-mode reporting?

### 2.5 Is `candidate_manifest.json` part of the current contract?

A builder and documentation exist, but the current DAG does not invoke or publish it. **Open question:** is this intentionally deferred to a TIA-specific caller, or is the documented handoff currently missing from production runs?

### 2.6 Is FUNCScan v1.1 identity fully explicit?

MAG and TaxProfiler handoffs enforce `manifest_version: "1.1"`; FUNCScan normalization does not show an explicit `manifest_version` field in the examined writer. Parent consumer logic splits FUNCScan per sample but does not apply the same v1.1 gate. **Open question:** should FUNCScan manifests be upgraded to carry the same explicit version marker?

### 2.7 Are helper versions expected in the master software record?

Capability, identity digest, and submission finalization modules emit `versions.yml`, but the master version collection does not include them. **Open question:** is omission intentional to keep the master record tool-only, or should these helper versions be recorded separately?

### 2.8 Should stale documents be corrected before release?

The adapter architecture document, lifecycle contract, and provenance comments contradict implemented code. **Open question:** can these be corrected in a docs-only change without altering the architecture described by this audit?

## 3. Positive mitigations already present

These controls reduce the likelihood that the risks above become silent failures:

- Adapter seam is opt-in and path components are sanitized (`nextflow.config:87-97`; `bin/adapter_dispatch_paths.py:8-67`).
- Identity preflight is a real channel dependency, not a decorative optional step (`workflows/archeaflow.nf:396-448`).
- Basename collisions and duplicate dispatch identities fail before scheduling (`subworkflows/local/adapter_integration/main.nf:24-90`).
- Adapter lifecycle exceptions mark stage `FAILED`, later stages `NOT_REACHED`, and do not fabricate outputs (`../ArcheaFlow_adapter_dev/core/registry.py:1050-1302`).
- Adapter result consumer validates envelope status, lifecycle vocabulary, exit code, artifact containment, and handoff records (`modules/local/adapter_result_consumer/main.nf:141-224,246-438`).
- Provenance copy is containment-checked, size-limited, atomic, and does not fabricate documents (`bin/adapter_provenance.py:1-287`).
- Canonical validation is a hard gate and excludes adapter sub-run IDs intentionally (`modules/local/canonical_tables/main.nf:434-489`; `tests/contracts/validate_canonical.py:132-133`).
- Phase 4 publication is a single locked, idempotent, all-or-none transaction under the identity root (`bin/identity/phase4_publisher.py:1266-1423`).

## 4. Audit limitations

- This audit did not execute Nextflow, Docker, pytest, nf-test, or any production workflow.
- Test files and handoff notes were read as evidence; test-pass claims are attributed to those records, not independently reproduced here.
- Source references are line numbers in the current uncommitted working trees and may shift after further edits.
- No generated DAG or `archeaflow-source/` snapshot was treated as complete architecture.
- No `.nf`, `.py`, `.config`, schema, test, workflow, Git index, branch, commit, or worktree was modified during this audit.
