# Stage 6 adapter and real-execution assurance

*Assurance date: 2026-11-28. Read-only source, test, documentation and pre-existing artifact inspection only. No workflow, child pipeline, test, container pull, database read, install, download, Git mutation, or file modification was performed. The immutable `docs/architecture_audit_2026-11-28/` baseline was not modified.*

Path references are relative to `/Users/mohammedtayyib/Desktop/archeaFlow` unless prefixed with `../ArcheaFlow_adapter_dev/`.

## 1. Scope and outcome

This document addresses Workstream B: capability selection, request construction, adapter dispatch, native child launchers, result consumption, provenance, and version/config integrity. It answers B1–B8 and assigns stable finding IDs `AF-B6-01` through `AF-B6-08`.

**Real child execution classification: PROVEN for historical real artifacts; current-HEAD delta IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED.** This is a scope-limited finding: pre-existing real parent→adapter→nf-core artifacts were independently inspected, but no workflow was executed during Stage 6 and no real artifact proves the post-2026-11-19 changes at current HEAD.

## 2. Explicit answers B1–B8

### B1 — Contract sufficiency for actual execution (opt-in default)

The seam is opt-in and default DAG remains adapter-free.

- `nextflow.config:87-92`: `adapter_root=null`, `skip_adapters=true`.
- `workflows/archeaflow.nf:328-336`: normalizes String/Boolean flag and instantiates seam only when `!skip_adapters`.
- `:342-369`: planner and request producers inside the gate.
- `../ArcheaFlow_adapter_dev/runs/parent_combined_2M/params_v18.yml:1-5`: real run explicitly set `skip_adapters: false` and `adapter_root`.
- `tests/workflow/main.nf.test:497-509,513-557,787-830,831-881`: default and strict-parser String-form tests.

Status: VERIFIED. Severity: Low. The key control is that the default still excludes child execution.

### B2 — Path resolution consistency / capability routing

Capability planning and ownership routing feed adapter requests.

- `bin/capability_planner.py:139-152`: owners include `archeaflow`, `funcscan`, `mag`, `taxprofiler`, `input`.
- `:414-517`: `REUSE_PARENT`, `DEFER`, `DISPATCH_ADAPTER` decisions.
- `subworkflows/local/capability_planning/main.nf:82-100`: request built from `params.funcscan_screening` and `params.taxprofiler_profiling`.
- `subworkflows/local/taxprofiler_request/main.nf:49-58`: deterministic request-derived `run_id`.
- `:61-125`: TaxProfiler-specific `>=25.10.4` orchestration gate.
- `runs/parent_combined_2M/results_v18/pipeline_info/capability_plan.json:2-45`: real plan dispatches MAG and TaxProfiler, defers raw-read-only FUNCScan, records `funcscan_from_mag`.

Status: VERIFIED. Severity: Medium for duplicate/dispatch risk; controls implemented. Gap: no direct TaxProfiler planner decision test in `tests/bin/test_capability_planner.py` or `tests/subworkflows/local/capability_planning/main.nf.test`.

### B3 — Subprocess failure propagation / no false success

Dispatch identity, staging and pre-dispatch guards are implemented before child scheduling.

- `subworkflows/local/adapter_integration/main.nf:34-56`: rejects empty `run_id` and duplicate `(adapter, run_id)`.
- `:76-131`: staged basename collision guard.
- `workflows/archeaflow.nf:378-405`: requires `--identity_python` and `--adapter_python`.
- `:396-435`: identity-root preflight and real channel gate.
- `:477-506`: exactly one identity envelope per `(adapter, run_id)` before `ADAPTER_INTEGRATION`.
- `modules/local/adapter_dispatch/main.nf:247-279`: writes `execution_request.yml`, invokes `python -m core.cli run`, copies request/result, propagates CLI return code.

Status: VERIFIED. Severity: High for failure mode, but control is present and test-covered. Tests: `tests/subworkflows/local/adapter_integration/main.nf.test:10,57,99,146,177,222`; `tests/identity/adapter_dispatch_metadata.nf.test:16`; `tests/workflow/main.nf.test:417-450`; `tests/bin/test_adapter_dispatch_paths.py:12-79`.

### B4 — Partial output handling / registry and native launchers

Registry selection and native child launchers are contract-bearing.

- `../ArcheaFlow_adapter_dev/core/cli.py:373-381`: only `native` and `fake` runners accepted.
- `:397,405-420`: `run_adapter`, envelope write, `ERROR -> exit 1`.
- `../ArcheaFlow_adapter_dev/core/registry.py:980-1042`: pins MAG `nf-core/mag 5.5.0`, FUNCScan `nf-core/funcscan 4.0.0`, TaxProfiler `nf-core/taxprofiler 2.0.1`.
- `../ArcheaFlow_adapter_dev/adapters/mag/executor.py:83-121`: MAG command construction with executor-controlled `--input`/`--outdir`.
- `../ArcheaFlow_adapter_dev/adapters/funcscan/executor.py:103-137`: FUNCScan typed params file.
- `../ArcheaFlow_adapter_dev/adapters/taxprofiler/executor.py:36-41,86-197,204-392`: pin, `>=25.10.4` preflight, command execution.
- Real success envelopes: `runs/parent_combined_2M/results_v18/adapter/mag/mag-Guerrero_A5_2M-ea249c1525f5-20fd1346/adapter_result.yml:1-24`; `adapter/funcscan/funcscan-mag-ce7deb748dd5-60619a4c/adapter_result.yml:1-24`; `adapter/taxprofiler/taxprofiler-091e90454633-158cfc42/adapter_result.yml:1-27`.

Status: VERIFIED. Severity: High for failure mode, control present. Synthetic coverage: `tests/adapters/mag/test_executor.py:50-290`; `tests/adapters/funcscan/test_executor.py:25-138`; `tests/adapters/taxprofiler/test_executor.py:28-270`; `tests/integration/test_parent_boundary_mock.py:73-492`; `tests/adapters/taxprofiler/test_integration.py:89-169`.

### B5 — Request IDs/source IDs/execution identities preserved

Result-envelope validation and canonical handoff transport are implemented.

- `modules/local/adapter_result_consumer/main.nf:156-209`: required fields, status enum, `exit_code == 0`, artifact-root checks.
- `:210-244`: normalized-root containment and record-file checks.
- `:263-436`: FUNCScan multi-sample splitting and identity cross-checks.
- `:438-494`: writes `adapter_result_validated.yml`, `artifacts.yml`, copies normalized handoffs.
- Real validated bundles: `runs/parent_combined_2M/results_v18/adapter/*/*/adapter_result_validated.yml` and `artifacts.yml`, e.g. taxprofiler `artifacts.yml:1-28` with `validated_status: SUCCESS`, `exit_code: 0`, provenance `status: PUBLISHED`, `identity: copied_verbatim`.
- Real canonical registration: `runs/parent_combined_2M/results_v18/canonical/mag_table.tsv:2-3`, `arg_table.tsv:2-6`, `taxonomic_profile_status.tsv:2-3`.

Status: VERIFIED. Severity: High for failure mode, control present. FUNCScan manifest-version asymmetry remains mapped to AF-D6-001 / AF-B6-08 and baseline R09.

### B6 — Real child params/output paths compatible with contract; provenance

Provenance and identity evidence publication status is mixed.

- TaxProfiler provenance: VERIFIED by real artifact.
- MAG/FUNCScan current provenance implementation: IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED; synthetic tests exist, real artifacts predate current implementation.
- Stale comments/docs claiming `NOT_IMPLEMENTED`: LEGACY.

Evidence:

- `../ArcheaFlow_adapter_dev/core/registry.py:126-144`: current lifecycles append `register_provenance` for all three adapters.
- `:998,1018,1039`: provenance bridges registered.
- `:1175-1176,1248-1251,1264-1273`: provenance execution, metadata path/status, Phase 3 identity evidence.
- `adapters/taxprofiler/provenance.py:153-173,209`; `adapters/mag/provenance.py:313-372`; `adapters/funcscan/provenance.py:255-322`: child identity evidence separates adapter `run_id` from Nextflow session/run name.
- `modules/local/adapter_provenance.py:1-18`: verbatim YAML copy with separate envelope `run_id`.
- `modules/local/adapter_result_consumer/main.nf:446-458`: publication call site.
- `runs/parent_combined_2M/results_v18/adapter/taxprofiler/taxprofiler-091e90454633-158cfc42/artifacts.yml:17-27`: `status: PUBLISHED`, sha256, `identity: copied_verbatim`.
- `runs/parent_combined_2M/results_v18/adapter/taxprofiler/taxprofiler-091e90454633-158cfc42/provenance/taxprofiler_provenance.yml:23-35,70,78-97`: child session/run identity and Nextflow `26.10.5`.
- Historical `NOT_IMPLEMENTED`: MAG/FUNCScan `artifacts.yml:16-27` and `:17-28`; older `runs/taxprofiler_real_2M_guerrero_v3/adapter_result.yml:54900-54904,109766-109775`.

Status: IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED. Severity: Medium.

### B7 — Adapter runtime/resource support; version declarations and stale config

Status: VERIFIED for conflict and stale config; UNRESOLVED for single supported runtime.

- `nextflow.config:15`: `>=26.04.0`.
- `nextflow.config:701`: `!>=25.04.0`.
- `conf/base.config:15`: `>=25.04.0`.
- `nextflow.config:310-312` and `subworkflows/local/taxprofiler_request/main.nf:61-99`: TaxProfiler `>=25.10.4`.
- `../ArcheaFlow_adapter_dev/adapters/taxprofiler/executor.py:36-41`: runtime preflight minimum `25.10.4`.
- `../ArcheaFlow_adapter_dev/configs/external_pipelines.yml:1-11`: duplicated pins; no code consumer found.
- `../ArcheaFlow_adapter_dev/core/contracts/adapter_contract.yml:4-13` lists `validate_outputs` before `normalize_outputs`; `core/registry.py:134-144` documents stage-keyed inversion for TaxProfiler.
- `docs/ADAPTER_INTEGRATION_ARCHITECTURE.md:3`: "No production wiring yet" is superseded by current code and real artifacts.

Severity: Medium. Mapped to AF-C6-001, AF-E6-001, AF-E6-003, AF-E6-004.

### B8 — Parent ability to distinguish native execution from parsing; real evidence boundary

Status: VERIFIED for historical evidence; current-HEAD delta IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED.

Real end-to-end parent→adapter→child evidence:

- `../ArcheaFlow_adapter_dev/runs/parent_combined_2M/params_v18.yml:1-23`: `skip_adapters: false`, adapter root, TaxProfiler DBs, MAG/FUNCScan settings.
- `../ArcheaFlow_adapter_dev/runs/parent_combined_2M/nextflow_v18.stdout.log:1-8,14-29,41-49`: `profile=real`, adapter process submissions, `Status: SUCCESS`, `Exit status: 0`, `completed=25 failed=0`.
- `runs/parent_combined_2M/results_v18/pipeline_info/execution_trace_2026-11-19_02-22-14.txt:2-7,12,15,23`: CAPABILITY_PLANNER, MAG/TaxProfiler/FUNCScan ADAPTER_DISPATCH, ADAPTER_RESULT_CONSUMER and CANONICAL_TABLES all `COMPLETED` exit `0`.
- `runs/parent_combined_2M/results_v18/adapter/mag/.../adapter_result.yml:1-24`: native `nextflow run nf-core/mag -r 5.5.0 -profile docker`, `adapter_status: OK`, `execution_status: SUCCESS`, `exit_code: 0`.
- `runs/parent_combined_2M/results_v18/adapter/funcscan/.../adapter_result.yml:1-24`: native FUNCScan command and success envelope.
- `runs/parent_combined_2M/results_v18/adapter/taxprofiler/.../adapter_result.yml:1-27`: native `nextflow run nf-core/taxprofiler -r 2.0.1 -profile docker`, success envelope.
- `runs/taxprofiler_real_2M_guerrero_v3/adapter_result.yml:1-30`: adapter-side native TaxProfiler 2.0.1 command.
- `runs/taxprofiler_real_2M_guerrero_v3/results/normalized/run_manifest.yml:1-31`: `manifest_version: '1.1'`, `bracken: SUCCESS`, `kraken2: SUCCESS`.
- `runs/taxprofiler_real_2M_guerrero_v3/work/execution/logs/nextflow.stdout.log:8,46,56` and `results/pipeline_info/execution_trace_2026-11-14_22-11-33.txt:1-9`: nf-core/TaxProfiler completion evidence.

Current HEAD provenance:

- Parent HEAD `ecf0004cc9f14651c5d50a1c5f64d4c6e6f0d45c`, dated `2026-11-27T22:28:59+01:00`, "feat(identity): add canonical genome registry publisher".
- Adapter HEAD `7ca6f3ca84a3482867765ac4fb4dc8b6bcf04dc8`, dated `2026-11-26T02:25:52+01:00`, "feat(adapter): publish MAG execution identity evidence".
- R18 execution trace is dated `2026-11-19`; no real artifact proves the current-HEAD canonical genome registry publisher or current MAG/FUNCScan provenance.

## 3. Boundary status table

| Boundary | Status | Severity | Evidence anchor |
|---|---|---|---|
| Opt-in default gate | VERIFIED | Low | `nextflow.config:87-92`; `workflows/archeaflow.nf:328-336` |
| Capability selection/routing | VERIFIED | Medium | `bin/capability_planner.py:139-152,414-517`; `capability_plan.json:2-45` |
| Dispatch identity/path guards | VERIFIED | High | `adapter_integration/main.nf:34-56,76-131`; `adapter_dispatch_paths.py:12-79` |
| Registry/native launchers | VERIFIED | High | `core/registry.py:980-1042`; executor paths in B4 |
| Result envelope validation | VERIFIED | High | `adapter_result_consumer/main.nf:156-244,263-494` |
| Provenance/identity publication | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | Medium | `core/registry.py:126-144`; taxprofiler real artifact; MAG/FUNCScan stale real artifacts |
| Version/config integrity | UNRESOLVED | Medium | `nextflow.config:15,701`; `external_pipelines.yml:1-11`; stale docs |
| Real child execution | PROVEN historical / current-HEAD IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | Medium for current delta | B8 artifacts above |

## 4. Findings

### AF-B6-01 — Adapter seam opt-in default — Low / VERIFIED
Control verified; no remediation required. Preserve String `"false"` normalization test.

### AF-B6-02 — Capability routing feeds requests — Medium / VERIFIED
Control verified; add direct TaxProfiler planner tests for raw-read presence/absence and parent-result suppression.

### AF-B6-03 — Dispatch identity/staging guards — High / VERIFIED
Control verified; preserve fail-fast ordering before child scheduling.

### AF-B6-04 — Registry and native launchers — High / VERIFIED
Control verified; keep pins authoritative; remove or wire duplicated `external_pipelines.yml` (AF-B6-07).

### AF-B6-05 — Result envelope validation/canonical handoff — High / VERIFIED
Control verified; preserve structural validation and containment; address FUNCScan version asymmetry in AF-D6-001.

### AF-B6-06 — Provenance and identity evidence — Medium / IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED
TaxProfiler real proof exists; current MAG/FUNCScan provenance and current-HEAD Phase 3 publisher lack real artifacts. Update stale comments and capture one current-HEAD native MAG/FUNCScan provenance artifact.

### AF-B6-07 — Version declarations/duplicated pins/stale docs — Medium / VERIFIED with UNRESOLVED parts
Reconcile Nextflow declarations, consume or delete duplicated child pipeline config, update lifecycle docs. Cross-references: AF-C6-001, AF-E6-001, AF-E6-003, AF-E6-004.

### AF-B6-08 — Real execution evidence/residual boundary — Medium for current delta / VERIFIED historical
Historical real execution is PROVEN; current-HEAD delta is not. Preserve R18 and capture a repeatable current-HEAD artifact set.

## 5. Synthetic/mock coverage map

- `tests/workflow/main.nf.test:417-952`: parent workflow/fake boundary wiring.
- `tests/modules/local/adapter_dispatch/main.nf.test:18-402`: dispatch process.
- `tests/modules/local/adapter_result_consumer/main.nf.test:14-1958`: consumer validation and provenance.
- `tests/subworkflows/local/adapter_integration/main.nf.test:10-222`: pre-dispatch guards.
- `../ArcheaFlow_adapter_dev/tests/integration/test_parent_boundary_mock.py:73-492`: MAG/FUNCScan CLI-level parent boundary.
- `../ArcheaFlow_adapter_dev/tests/adapters/taxprofiler/test_integration.py:89-169`: TaxProfiler registry/fake lifecycle.
- `../ArcheaFlow_adapter_dev/tests/adapters/*/test_executor.py`: command construction and runner behavior.

Synthetic tests prove wiring, not real nf-core execution. Real execution proof comes from the pre-existing artifacts in section 2/B8.

## 6. Missing integration evidence and smallest safe future verification

Missing: current-HEAD real artifact for canonical genome registry publisher; current-HEAD native MAG/FUNCScan provenance; real failure/traversal injections; real boundary-version launches; multi-sample TaxProfiler plan.

Smallest safe future verification, requiring separate authorization:

1. Fake-runner parent run at current HEAD for one reads-only and one FASTA-only sample; capture trace, request/result bundles, and assert no child launch.
2. One native parent dispatch of one pre-staged sample with one adapter using existing local database; capture parent trace, `adapter_result.yml`, `adapter_result_validated.yml`, `artifacts.yml`, provenance, and canonical table rows.
3. Do not install dependencies, download databases/images, or execute unmodified production runs without explicit authorization.

## 7. Cross-reference to immutable baseline

- R02 → PROVEN historically by AF-B6-04/AF-B6-08; current-HEAD delta remains open.
- R03 → UNRESOLVED via AF-B6-07 / AF-C6-001 / AF-E6-001.
- R05 → real TaxProfiler execution VERIFIED by R18; synthetic CLI-level asymmetry remains.
- R06 → stale docs/comments mapped to AF-B6-07.
- R09 → FUNCScan manifest-version asymmetry mapped to AF-D6-001.

## 8. Assurance limitations

No workflow, test, container, database or child pipeline was executed or downloaded during Stage 6. Real execution proof is limited to pre-existing artifacts, which predate current HEAD. Test files are cited as existing assertions only; pass claims were not independently reproduced.
