# Stage 6 architecture findings register

*Assurance date: 2026-11-28. Read-only assurance only. No source, config, schema, test, workflow, Git state, dependency, database, container, or worktree modification was made. The immutable `docs/architecture_audit_2026-11-28/` baseline was not altered.*

This register is the stable index for all Stage 6 findings. IDs remain fixed across `assurance_summary.md`, `stage6_assurance_report.md`, workstream reports, and change recommendations.

## 1. Classification and severity vocabulary

Evidence classifications: **VERIFIED**, **IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED**, **UNRESOLVED**, **PLANNED**, **LEGACY**, **NOT_APPLICABLE**.

Severity is assigned by failure scenario and impact:

- **CRITICAL:** demonstrated authoritative corruption, silent fabrication of scientific/identity results, or unsafe execution by default.
- **HIGH:** plausible failure that can invalidate comparability, reproducibility, batch semantics, or authoritative side effects.
- **MEDIUM:** plausible failure with bounded impact, misleading contract, or missing evidence that can degrade trust.
- **LOW:** cosmetic, documentation-only, redundant, or explicitly documented no-op with no current scientific impact.

No CRITICAL finding was identified in this Stage 6 scope.

## 2. Consolidated findings

### Workstream A — Phase 4 identity/compatibility (`phase4_compatibility_matrix.md`)

| ID | Subject | Status | Severity | Evidence anchor | Baseline map |
|---|---|---|---|---|---|
| AF-A6-001 | Mixed-batch Phase 4 behavior explicitly unresolved; baseline evidence contradictory | UNRESOLVED | HIGH | `architecture_audit_report.md:152`; `architecture_boundaries.md:53`; risks `:42-44`; evidence matrix `:210`; `workflows/archeaflow.nf:548-557` | R07 |
| AF-A6-002 | Parent registers heterogeneous candidate bytes into Phase 3 before publisher validation | UNRESOLVED (source behavior VERIFIED) | HIGH | `bin/identity/phase4_parent.py:660-696`; `bin/identity/phase4_publisher.py:171,183,392` | R07 / positive mitigation nuance |
| AF-A6-003 | Empty candidate sets publish header-only generation without explicit contract | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | MEDIUM | `phase4_parent.py:384-446`; `phase4_publisher.py:765-795,905-960,1324-1387`; `identity_publish_phase4.nf.test:292-331` | R07 extension |
| AF-A6-004 | Gate identity regex and publisher identity contract duplicated and can diverge | VERIFIED / policy UNRESOLVED | MEDIUM | `workflows/archeaflow.nf:553-555`; `phase4_publisher.py:171,183,392`; `phase4_identity.py:315-319` | R07 |
| AF-A6-005 | Process nf-tests do not cover gate boundary or mixed/legacy/empty gate cases | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | MEDIUM | `tests/identity/identity_publish_phase4.nf.test:227,272,317,359,416,472` | R07 coverage gap |
| AF-A6-006 | Adapter/normalized handoff validates identity later than canonical identity | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | MEDIUM | `../ArcheaFlow_adapter_dev/adapters/mag/normalizer.py:411-445`; `adapter_result_consumer/main.nf:327-360`; `phase4_identity.py:315-319` | R07/R09 boundary |

### Workstream B — Adapter and real execution (`adapter_execution_assurance.md`)

| ID | Subject | Status | Severity | Evidence anchor | Baseline map |
|---|---|---|---|---|---|
| AF-B6-01 | Adapter seam opt-in default keeps default DAG adapter-free | VERIFIED | LOW | `nextflow.config:87-92`; `workflows/archeaflow.nf:328-336` | Positive mitigation |
| AF-B6-02 | Capability routing feeds adapter requests; TaxProfiler direct planner tests absent | VERIFIED | MEDIUM | `bin/capability_planner.py:139-152,414-517`; `capability_plan.json:2-45` | R05 adjacent |
| AF-B6-03 | Dispatch identity/staging guards prevent duplicate identity and path collisions | VERIFIED | HIGH | `adapter_integration/main.nf:34-56,76-131`; `tests/bin/test_adapter_dispatch_paths.py:12-79` | Positive mitigation |
| AF-B6-04 | Registry selection and native launchers pinned; duplicated child config remains | VERIFIED | HIGH | `../ArcheaFlow_adapter_dev/core/registry.py:980-1042`; executor files | R02/R03 |
| AF-B6-05 | Result envelope validation and canonical handoff transport fail closed | VERIFIED | HIGH | `adapter_result_consumer/main.nf:156-244,263-494`; R18 artifacts | Positive mitigation / R09 |
| AF-B6-06 | Provenance/identity publication partly real-verified, partly not at current HEAD | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | MEDIUM | `core/registry.py:126-144`; TaxProfiler real artifacts; stale MAG/FUNCScan artifacts | R02/R06 |
| AF-B6-07 | Nextflow declarations conflict; duplicated pins and stale lifecycle docs | VERIFIED / UNRESOLVED / LEGACY | MEDIUM | `nextflow.config:15,701`; `external_pipelines.yml:1-11`; `adapter_contract.yml:4-13`; `ADAPTER_INTEGRATION_ARCHITECTURE.md:3` | R03/R06 |
| AF-B6-08 | Historical real execution proven; current-HEAD delta not real-verified | VERIFIED historical / current-HEAD IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | MEDIUM | `runs/parent_combined_2M/params_v18.yml:1-5`; stdout `:41-49`; trace `:2-7,12,15,23`; three `adapter_result.yml` bundles | R02 |

### Workstream C — Reproducibility (`reproducibility_matrix.md`)

| ID | Subject | Status | Severity | Evidence anchor | Baseline map |
|---|---|---|---|---|---|
| AF-C6-001 | Conflicting Nextflow version declarations | UNRESOLVED | HIGH | `nextflow.config:15,701`; `subworkflows/local/taxprofiler_request/main.nf:73` | R03 |
| AF-C6-002 | CI matrix cannot prove a supported runtime | UNRESOLVED | MEDIUM | `.github/workflows/ci.yml:71-104` | R03 |
| AF-C6-003 | Mutually inconsistent Python pins across parent, adapter, modules, CI | UNRESOLVED | HIGH | `identity/pyproject.toml:9`; `ci.yml:27,48`; module `environment.yml` vs `versions.yml` | R10 |
| AF-C6-004 | Child/adapter version labels are configured labels, not executable evidence | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | MEDIUM | adapter `mapper.py` version literals; `identity_request_digest/main.nf:48` | R04/R13 |
| AF-C6-005 | Helper/identity `versions.yml` silently dropped from master record | UNRESOLVED | MEDIUM | helper module emits vs `workflows/archeaflow.nf:596-601`; `main.nf:54-81` | R13 |
| AF-C6-006 | Container images unpinned by digest | UNRESOLVED | HIGH | 24 module container directives; `docs/usage.md:125-127` | R04 |
| AF-C6-007 | Container identity absent from run reports and trace | UNRESOLVED | HIGH | `bin/collate_versions.py:128-136`; execution trace header `results/announcement_test/...:1` | R04 |
| AF-C6-008 | Database identifiers lack version/release and full checksum | UNRESOLVED | HIGH | `bin/fingerprint_database.py:48-103`; `docs/DATABASE_SETUP.md:346-356,409-420,545-552` | R04 |
| AF-C6-009 | Fingerprint stamp trusted, never recomputed at run time | UNRESOLVED | HIGH | `bin/build_provenance.py:78-120`; `bin/fingerprint_database.py:107-120,135-154` | R04 |
| AF-C6-010 | Documentation drift on fingerprint contract | LEGACY / UNRESOLVED | MEDIUM | `docs/DATABASE_SETUP.md:490,500-511,527-528,538` vs actual CLI | R04 |
| AF-C6-011 | Profile name does not identify effective configuration | UNRESOLVED | HIGH | `nextflow.config:364-486`; `provenance.yml:9-10`; `conf/base.config:45-60` | R01/R04 |
| AF-C6-012 | External host dependencies incompletely declared | UNRESOLVED | MEDIUM | `provenance/main.nf:63`; adapter executors `nextflow_bin="nextflow"`; `install_shared_wheel.py:66` | R10 |
| AF-C6-013 | `pipeline_version: 0.1.0-dev` is a label, not content identity | UNRESOLVED | MEDIUM | `nextflow.config:702`; `main.nf:56`; baseline report `:49-57` | R01 |
| AF-C6-014 | LEGACY/PLANNED items excluded from reproducibility claims | PLANNED / LEGACY | LOW | `workflows/archeaflow.nf:1367-1382`; stale `ADAPTER_INTEGRATION_ARCHITECTURE.md:3` | R12/R06 |

### Workstream D — Data contracts (`data_contract_assurance.md`)

| ID | Subject | Status | Severity | Evidence anchor | Baseline map |
|---|---|---|---|---|---|
| AF-D6-001 | FUNCScan normalized handoff lacks explicit `manifest_version` | VERIFIED | MEDIUM | `funcscan/normalizer.py:630-672`; `adapter_result_consumer/main.nf:274-319,332-333,377-378` | R09 |
| AF-D6-002 | `candidate_manifest.json` documented but not production-wired | PLANNED | MEDIUM | `build_candidate_manifest.py:1-8,140-169`; `DATA_CONTRACTS.md:1760-1800`; no DAG emit | R08 |
| AF-D6-003 | Helper versions omitted from master software record | VERIFIED | MEDIUM | helper emits; `capability_planning/main.nf:137-145`; `workflows/archeaflow.nf:342,451-466,596-601` | R13 |
| AF-D6-004 | Host Python assumptions under container profiles | VERIFIED | MEDIUM | `canonical_tables/main.nf:161-185`; `merge_qc/main.nf:43-67`; container profiles `nextflow.config:392-413` | R10 |
| AF-D6-005 | Canonical TSV ownership implemented with residual doc/schema drift | VERIFIED | LOW | `DATA_CONTRACTS.md:1-7,1517-1525,1688-1702`; canonical gate `canonical_tables/main.nf:434-489` | Canonical boundary |
| AF-D6-006 | Canonical validation hard gate implemented; stubs/stamp-less datasets unchecked | VERIFIED | LOW | `canonical_tables/main.nf:434-486,490-532`; `validate_canonical.py:60-66` | Positive mitigation |
| AF-D6-007 | Reports are derived; canonical outputs authoritative; CAZyme lacks source manifest | VERIFIED | LOW | `conf/modules.config:279-309`; `build_genomic_atlas.py:73-102,1562-1576` | Canonical/report boundary |

### Workstream E — Configuration/documentation integrity (`configuration_documentation_assurance.md`)

| ID | Subject | Status | Severity | Evidence anchor | Baseline map |
|---|---|---|---|---|---|
| AF-E6-001 | Conflicting Nextflow version declarations | UNRESOLVED | HIGH | `nextflow.config:15,701`; `README.md:5,65`; `ci.yml:77`; TaxProfiler gate | R03 |
| AF-E6-002 | Orphan `withName:'docker'` resource selector | inactive / VERIFIED | MEDIUM | `nextflow.config:659-662`; correct Docker scope `:392-399,442-443` | R11 |
| AF-E6-003 | Lifecycle contract order inverted relative to implementation | stale / LEGACY | MEDIUM | `adapter_contract.yml:11-12`; `core/registry.py:134-144` | R06 |
| AF-E6-004 | Architecture doc claims adapter seam not wired | stale / LEGACY | MEDIUM | `ADAPTER_INTEGRATION_ARCHITECTURE.md:3,50-53,127` vs `workflows/archeaflow.nf` wiring | R06 |
| AF-E6-005 | Architecture doc stale lifecycle readiness claims | stale / LEGACY | MEDIUM | `ADAPTER_INTEGRATION_ARCHITECTURE.md:140-143,202,308` vs `core/registry.py:126-132` | R06 |
| AF-E6-006 | Parent comments claim MAG/FUNCScan provenance `NOT_IMPLEMENTED` | stale / LEGACY | MEDIUM | `adapter_result_consumer/main.nf:94-105,446-452`; `adapter_provenance.py:4-11` | R06 |
| AF-E6-007 | Helper/identity tool versions missing from master software record | active / VERIFIED | MEDIUM | helper emits; `workflows/archeaflow.nf:596-601`; `main.nf:65-81` | R13 |
| AF-E6-008 | `skip_network` declared, schema-exposed no-op | inactive / PLANNED | MEDIUM | `nextflow.config:70,519`; `nextflow_schema.json:165-169`; comment-only `workflows/archeaflow.nf:1367-1382` | R12 |
| AF-E6-009 | `skip_phylogeny` declared no-op | inactive / PLANNED | LOW | `nextflow.config:65,513`; `nextflow_schema.json:159-164` | New |
| AF-E6-010 | `multiqc_title`/`multiqc_logo` unused | inactive / VERIFIED | LOW | `nextflow.config:343-345`; `multiqc/main.nf:22-30` | New |
| AF-E6-011 | `validate_params` declared without validator; schema doc stale | inactive+stale / UNRESOLVED | LOW–MEDIUM | `nextflow.config:350`; no nf-schema plugin; `ARCHITECTURE_DECISIONS.md:486` | New |
| AF-E6-012 | `monochrome_logs` declared but unused | inactive / VERIFIED | LOW | `nextflow.config:349`; `nextflow_schema.json:542-546` | New |
| AF-E6-013 | Unscoped `outputDir` alias inert | redundant / LEGACY | LOW | `nextflow.config:356-358` | New |
| AF-E6-014 | Test-profile metadata unused | redundant / LEGACY | LOW | `conf/test.config:51-52` | New |
| AF-E6-015 | Schema omits declared/used adapter parameters | UNRESOLVED | MEDIUM | `nextflow.config:130-161`; `adapter_dispatch/main.nf:55-56,83-84`; schema `:173-247` | New |

## 3. Critical and high-risk roll-up

### Critical

None identified.

### High — unresolved approval conditions

| ID | Subject | Why it blocks approval |
|---|---|---|
| AF-A6-001 | Mixed-batch Phase 4 policy unresolved | Run semantics are unspecified and baseline evidence contradicts source. |
| AF-A6-002 | Pre-publisher Phase 3 side effects on invalid heterogeneous candidates | Phase 4 failure can still additively modify authoritative Phase 3 storage. |
| AF-C6-001 / AF-E6-001 | Conflicting Nextflow declarations | No single supported runtime can be inferred; TaxProfiler can fail after staging. |
| AF-C6-003 | Inconsistent Python pins | Environment-dependent failures and non-comparable helper/identity behavior. |
| AF-C6-006 | Container images unpinned by digest | Identical config can execute different binaries. |
| AF-C6-007 | Container identity absent from reports/trace | Executed image cannot be reconstructed from run artifacts. |
| AF-C6-008 | Database release/checksum missing | Scientific database changes can be invisible in provenance. |
| AF-C6-009 | Database fingerprint never recomputed at run time | Stale stamps can falsely assert comparability. |
| AF-C6-011 | Profile name does not identify effective configuration | `$HOME`/resource/config drift is not recorded. |

### High — verified controls, not unresolved blockers

| ID | Control | Assurance note |
|---|---|---|
| AF-B6-03 | Dispatch identity/path guards | Verified fail-before-dispatch behavior. |
| AF-B6-04 | Registry/native launcher selection | Verified pins and runner enforcement; duplicated config remains separately tracked. |
| AF-B6-05 | Result envelope validation | Verified structural/containment/status checks; historical real artifacts show success path. |

## 4. Cross-workstream duplicate mapping

| Topic | Primary ID(s) | Related IDs |
|---|---|---|
| Nextflow version conflict | AF-C6-001, AF-E6-001 | AF-B6-07 |
| Helper versions omitted | AF-C6-005, AF-E6-007 | AF-D6-003 |
| Stale lifecycle/provenance docs | AF-E6-003, AF-E6-004, AF-E6-005, AF-E6-006 | AF-B6-07 |
| FUNCScan manifest version | AF-D6-001 | AF-B6-05/AF-B6-08, baseline R09 |
| Real child execution | AF-B6-08 | AF-B6-04, AF-B6-06 |
| Reproducibility of DB/image | AF-C6-006 through AF-C6-011 | AF-E6-001, baseline R04 |

## 5. Final register statement

Stage 6 produced 50 stable findings: 6 Phase 4, 8 adapter/execution, 14 reproducibility, 7 data-contract, and 15 configuration/documentation. No CRITICAL finding was identified. Ten unresolved HIGH items or item groups block architecture approval; three HIGH findings are verified controls rather than unresolved risks.
