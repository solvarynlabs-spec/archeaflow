# Stage 6 data contract assurance

*Assurance date: 2026-11-28. Read-only source, test and documentation inspection only. No file, Git state, workflow, test, dependency or download was modified or executed. This document does not alter the immutable `docs/architecture_audit_2026-11-28/` baseline.*

Path references are relative to `/Users/mohammedtayyib/Desktop/archeaFlow` unless prefixed with `../ArcheaFlow_adapter_dev/`.

## 1. Scope

This document addresses Workstream D: FUNCScan manifest-version asymmetry, `candidate_manifest.json` wiring, helper software versions, host Python assumptions, canonical TSV ownership, canonical validation hard-gate behavior, and reporting versus authoritative outputs. It assigns stable finding IDs `AF-D6-*`.

`VERIFIED` means verified by read-only source, test-file and documentation inspection. No tests, workflows, installs, downloads or Git mutations were run.

## 2. Summary

| ID | Subject | Classification | Severity | Verdict |
|---|---|---:|---:|---|
| AF-D6-001 | FUNCScan manifest-version asymmetry | VERIFIED | Medium | Asymmetry is real: producer and parent gate omit `manifest_version`; MAG/TaxProfiler enforce v1.1. |
| AF-D6-002 | `candidate_manifest.json` wiring | PLANNED | Medium | Partially integrated: builder/dispatcher/docs exist; no DAG invocation, emit, publish path, or in-repo consumer. |
| AF-D6-003 | Helper versions omitted from master software record | VERIFIED | Medium | Capability/identity helper processes emit `versions.yml`, but the master aggregation omits them. |
| AF-D6-004 | Host Python assumptions | VERIFIED | Medium | Container profiles leave Python-based processes on the host; preflights fail loudly but do not enforce pinned versions. |
| AF-D6-005 | Canonical TSV contract ownership | VERIFIED | Low | Parent ownership and canonical authority are implemented; residual doc/schema drift exists. |
| AF-D6-006 | Canonical validation hard-gate behavior | VERIFIED | Low | Real-run hard gate is implemented and test-pinned; stub runs and stamp-less datasets are not validated. |
| AF-D6-007 | Reporting vs authoritative outputs | VERIFIED | Low | Canonical TSVs remain authoritative; reports are derived; Atlas has hash/staleness guard, CAZyme report does not. |

## 3. Detailed findings

### AF-D6-001 — FUNCScan normalized handoff lacks explicit `manifest_version`

**Contract definition**

- FUNCScan adapter contract is sparse: `../ArcheaFlow_adapter_dev/adapters/funcscan/contract.yml:1-14` declares `adapter`, `pipeline`, `pipeline_version`, `purpose`, `input_modes`, `outputs`; no `version`, `output_manifest`, or `manifest_version` field.
- Generic run manifest `../ArcheaFlow_adapter_dev/core/provenance/run_manifest.yml:1-29` declares `schema: archeaflow.run_manifest`, `version: "1.0"`, required `run_id`, `created_at`, `pipeline_runs`; it does not define `manifest_version` or describe the FUNCScan normalized handoff shape.
- MAG explicitly declares the field: `../ArcheaFlow_adapter_dev/adapters/mag/contract.yml:35-52`, including `output_manifest.version: "1.1"` at `:42-44` and `manifest_version` at `:46`.
- TaxProfiler does the same: `../ArcheaFlow_adapter_dev/adapters/taxprofiler/contract.yml:45-57`, including `version: "1.1"` at `:47-49` and `manifest_version` at `:51`.
- Baseline: `docs/architecture_audit_2026-11-28/architecture_risks_and_open_questions.md:17,50-52`.

**Owner and consumers**

- Handoff shape owner: adapter FUNCScan normalizer, `../ArcheaFlow_adapter_dev/adapters/funcscan/normalizer.py`.
- Parent-side registration gate owner: `modules/local/adapter_result_consumer/main.nf`.
- Consumers: FUNCScan transport branch at `modules/local/adapter_result_consumer/main.nf:246-326`; downstream canonical registration via normalized handoffs staged into `modules/local/canonical_tables/main.nf:66-71`.

**Implementation conformance**

- `../ArcheaFlow_adapter_dev/adapters/funcscan/normalizer.py:630-642` writes single-sample manifest fields: `pipeline`, `pipeline_version`, `run_id`, `samples`, `capabilities_normalized`, `stages`; no `manifest_version`.
- `../ArcheaFlow_adapter_dev/adapters/funcscan/normalizer.py:645-672` writes multi-sample manifest fields at `:662-668`; no `manifest_version`.
- MAG writer includes `"manifest_version": "1.1"` at `../ArcheaFlow_adapter_dev/adapters/mag/normalizer.py:433-440`.
- TaxProfiler writer includes `"manifest_version": MANIFEST_VERSION` at `../ArcheaFlow_adapter_dev/adapters/taxprofiler/normalizer.py:156-172`.
- Parent FUNCScan branch checks `pipeline == "nf-core/funcscan"` (`modules/local/adapter_result_consumer/main.nf:274`), non-empty `pipeline_version`/`run_id` (`:279-282`), sample/stage shape (`:290-303`), envelope identity cross-checks (`:304-307`), and rewrites a per-sample manifest at `:312-319` that also omits `manifest_version`.
- Parent MAG gate requires `manifest_version == "1.1"` at `modules/local/adapter_result_consumer/main.nf:332-333`.
- Parent TaxProfiler gate requires `manifest_version == "1.1"` at `modules/local/adapter_result_consumer/main.nf:377-378` and preserves it at `:424-434`.

Implementation conforms to the sparse FUNCScan contract but is asymmetric with MAG/TaxProfiler.

**Tests**

- Parent nf-test fixture `tests/modules/local/adapter_result_consumer/main.nf.test:353-376` contains no `manifest_version`.
- Assertions at `tests/modules/local/adapter_result_consumer/main.nf.test:467-482` verify transport of the handoff directory and rewritten manifest, not a version field.
- Adapter fake-runner test `../ArcheaFlow_adapter_dev/tests/integration/test_parent_boundary_mock.py:265-275` asserts pipeline, version, sample IDs, capabilities and stages; not `manifest_version`.
- No negative test rejects an unexpected FUNCScan handoff-schema version.

**Backward compatibility**

Adding an optional `manifest_version` is additive if parent accepts both legacy absent-field manifests and the new declared version. Making it immediately mandatory would break current FUNCScan manifests and fixtures. The parent rewrite must preserve the field once introduced.

**Assessment**

- Status: VERIFIED.
- Severity: Medium.
- Failure scenario: a future or foreign FUNCScan handoff changes record shape while retaining pipeline name, version, run ID and structurally valid stages; parent has no handoff-schema version to reject.
- Impact: incompatible records could reach AMP/ARG/BGC canonical tables; audit trails cannot state the normalized-handoff contract version. Current behavior is not proven wrong, but version-gated validation is unavailable.

**Proposed remediation (not applied)**

1. Add an `output_manifest` block to `../ArcheaFlow_adapter_dev/adapters/funcscan/contract.yml`.
2. Emit `manifest_version` from both writers at `normalizer.py:630-642` and `:645-672`.
3. Preserve it in the parent rewrite at `modules/local/adapter_result_consumer/main.nf:312-319`.
4. Add a parent gate with explicit legacy handling.
5. Update baseline open question at `docs/architecture_audit_2026-11-28/architecture_risks_and_open_questions.md:50-52`.

**Regression tests**

Adapter unit test for both writers; updated fake-runner assertion at `test_parent_boundary_mock.py:265-275`; parent nf-test fixture and rewrite assertion; negative nf-test for wrong/missing version; canonical registration test for valid versioned handoffs.

---

### AF-D6-002 — `candidate_manifest.json` is documented but not production-wired

**Contract definition**

- Builder docstring declares it the Core→TIA boundary artifact: `bin/builders/build_candidate_manifest.py:1-8`.
- `MANIFEST_VERSION = "1.0"` at `:42-44`; required protein columns at `:46-49`.
- Build/validation at `:57-137`; CLI at `:140-169`; default output at `:147`; zero-candidate refusal at `:164-168`.
- Documented contract: `docs/DATA_CONTRACTS.md:1760-1800`, including claimed TIA consumer `load_candidate_manifest()` at `:1767`.
- Documented diagram: `docs/ARCHITECTURE_MAP.md:214-234`.
- Baseline: `docs/architecture_audit_2026-11-28/architecture_risks_and_open_questions.md:16,46-48`; evidence matrix `:149,316`; boundaries `:118`.

**Owner and consumers**

- Documented producer owner: Core builder `bin/builders/build_candidate_manifest.py`.
- Documented consumer: external `ami.tia.load_candidate_manifest()` (`docs/ARCHITECTURE_MAP.md:221`; `docs/RELEASES/ARCHAEAFLOW4_TIA_INTEGRATION_AUDIT.md:236`).
- No in-repo consumer exists: no matches in parent `.nf`/`.config`, adapter repo, `ai_agent/`, or an `ami/` directory (none found in either repo).

**Implementation conformance**

Implemented:

- Standalone CLI at `bin/builders/build_candidate_manifest.py:140-169`.
- Generic builder discovery/invocation at `bin/archeaflow_build.py:39-43,54-77`.
- Dispatcher invariant requiring `"candidate_manifest"` at `tests/bin/builders/test_canonical_integration.py:224-255`, specifically `:247`.

Missing:

- `modules/local/canonical_tables/main.nf:203-324` invokes production builders but contains no `candidate_manifest` invocation.
- `modules/local/canonical_tables/main.nf:109-154` declares emitted canonical artifacts; no candidate manifest output/emit exists.
- `conf/modules.config:153-161` publishes `canonical/*`, but no process writes candidate manifest there.
- No dedicated emit, publishDir, or handoff channel.
- Release evidence says artifact was produced by invoking builders directly over fixtures, not a pipeline run: `docs/RELEASES/ARCHAEAFLOW4_CORE_DATABASE_VALIDATION.md:258-260`.
- Release doc claims TIA verification at `docs/RELEASES/ARCHAEAFLOW4_TIA_INTEGRATION_AUDIT.md:219-238`, but harness is external at `:300-301,307-316`.

**Tests**

Only dispatcher reachability is covered (`tests/bin/builders/test_canonical_integration.py:224-255`). No direct builder unit test, no workflow nf-test for emission/publication, no in-repo consumer test. External TIA harness evidence is not reproducible from the two audited repos.

**Backward compatibility**

Adding the artifact is additive if published outside the canonical table glob or with explicit emit handling. Do not blindly add it to `CANONICAL_TABLES.out.all` (`modules/local/canonical_tables/main.nf:153`) because report builders map every canonical TSV and Atlas source inventory is fixed (`bin/builders/build_genomic_atlas.py:73-102`). Unconditional invocation would fail zero-candidate runs (`build_candidate_manifest.py:164-168`), so a C-ABS policy is required.

**Assessment**

- Status: PLANNED — partially integrated. Producer implemented and dispatcher-reachable; production DAG invocation, emit/publication, and in-repo consumer wiring absent. It is not LEGACY/stale: current docs describe it as produced and depended upon. Whether release-blocking depends on external TIA scope.
- Severity: Medium; escalate to High if external TIA is release-blocking.
- Failure scenario: operator or TIA consumer expects a real run to emit the artifact; pipeline completes without it, or a stale fixture-generated artifact is used.
- Impact: absent/stale TIA handoff; false assurance from current-tense `PASS` claims; no auditable link from a run's canonical protein/CAZyme tables to a TIA candidate set.

**Proposed remediation (not applied)**

Choose one authoritative model: (1) wire as current contract with dedicated emit/publish path and zero-candidate policy; (2) formally defer with `PLANNED`/`DEFERRED` documentation and removal of `PASS` claims; (3) correct release documentation to distinguish fixture execution from pipeline execution.

**Regression tests**

Builder unit tests for required fields/determinism/compound-key join/zero-candidate refusal; DAG nf-test for emit/publish; zero-candidate nf-test; consumer contract test if TIA repo enters scope; documentation guard forbidding `PASS` language while unwired.

---

### AF-D6-003 — Helper software versions are omitted from the master software record

**Contract definition**

- `modules/local/software_versions/main.nf:4-15` defines the record as versions emitted by processes that ran; skipped processes contribute nothing; stub runs marked.
- `bin/collate_versions.py:2-13` states the same rule; no invented versions.
- `main.nf:70-81` feeds `ARCHEAFLOW.out.versions.unique().collectFile(...)` into `SOFTWARE_VERSIONS`.
- `workflows/archeaflow.nf:207-213` states every executed subworkflow contributes versions to `ch_versions`.
- Baseline: `docs/architecture_audit_2026-11-28/architecture_risks_and_open_questions.md:21,54-56`; evidence matrix `:312`.

**Owner and consumers**

Individual processes own emission; `workflows/archeaflow.nf` owns channel mixing; `SOFTWARE_VERSIONS`/`bin/collate_versions.py` own collation; published artifact is `${outdir}/pipeline_info/software_versions*.yml` (`conf/modules.config:266-272`).

**Implementation conformance**

Emitting side implemented:

- `modules/local/capability_planner/main.nf:45-47,61-64` (stub `:76-79`).
- `modules/local/identity_request_digest/main.nf:23-25,46-50`.
- `modules/local/identity_finalize_submission/main.nf:24-28,49-53`.

Aggregation non-conformant:

- `subworkflows/local/capability_planning/main.nf:102-145` emits only plan/planning channels at `:137-145`; no versions emit.
- `workflows/archeaflow.nf:342-345` never mixes a versions channel.
- `workflows/archeaflow.nf:451-466` consumes only identity digest, envelopes and summary.
- Adapter-branch mix at `workflows/archeaflow.nf:596-601` includes adapter, Phase 3 and Phase 4 versions, but not capability planning or Phase 2 identity helpers.

Omission is conditional: helper processes run only when `skip_adapters=false` (`workflows/archeaflow.nf:335-336`).

**Tests**

- `tests/identity/identity_request_digest.nf.test:47` asserts that process's `versions.yml`.
- `tests/modules/local/capability_planner/main.nf.test:27-52` asserts plan behavior, not versions.
- `tests/identity/identity_finalize_submission.nf.test` has no versions assertion.
- `tests/bin/test_collate_versions.py:114-125` tests supplied files, not workflow-level mixing.
- No workflow-level test asserts helper keys in final `software_versions.yml`.

**Assessment**

- Status: VERIFIED.
- Severity: Medium.
- Failure scenario: adapter-enabled run generates plan/identity receipts but the master record lacks planner, identity wheel and exact Python versions.
- Impact: incomplete provenance for decisions and identity receipts; reduced reproducibility/comparability. Scientific outputs are not altered; default adapter-disabled runs unaffected.

**Proposed remediation (not applied)**

Expose `versions = CAPABILITY_PLANNER.out.versions` from `subworkflows/local/capability_planning/main.nf:137-145`; mix it at `workflows/archeaflow.nf:342-345`; mix `IDENTITY_REQUEST_DIGEST.out.versions` and `IDENTITY_FINALIZE_SUBMISSION.out.versions` at `:451-466` or `:596-601`; or publish a separate `helper_versions.yml` and update the contract.

**Regression tests**

Adapter-enabled stub test asserts helper keys in final record; default test asserts absence when `skip_adapters=true`; collation test for duplicate/conflicting helper files; stub-marking test.

---

### AF-D6-004 — Host Python assumptions under container profiles

**Contract definition**

- `modules/local/canonical_tables/environment.yml:1-11`: Python 3.11, pandas 2.2, PyYAML 6.0.
- `modules/local/merge_qc/environment.yml:1-9`: Python 3.11, pandas 2.2, PyYAML 6.0, openpyxl 3.1.
- Container profiles disable conda: docker `nextflow.config:392-399` (`:395`), singularity `:400-406` (`:403`), apptainer `:407-413` (`:410`).
- Baseline: `docs/architecture_audit_2026-11-28/architecture_risks_and_open_questions.md:18`.

**Implementation conformance**

- `modules/local/canonical_tables/main.nf:161-185` documents host fallback and fails with an explanatory error if `pandas`/`yaml` cannot be imported.
- `modules/local/merge_qc/main.nf:43-67` does the same.
- `modules/local/multiqc_rna_qc/main.nf:5-15` documents host execution; preflight at `:32-42`. It has no `conda` directive despite comments saying it declares one.
- Preflight checks only importability, not exact Python/pandas/PyYAML versions; `python3 --version` is printed only on failure (`canonical_tables/main.nf:179`; `merge_qc/main.nf:61`).

**Tests**

No test found exercising these preflight branches. Module nf-tests exercise normal/stub paths but not missing libraries or wrong versions.

**Assessment**

- Status: VERIFIED.
- Severity: Medium.
- Failure scenario: `-profile docker` on host without pandas/PyYAML fails late at preflight; or host has different versions and preflight passes with potentially different canonical output.
- Impact: wasted compute, operator confusion, potential non-reproducibility; explicit error text reduces silent traceback failure.

**Proposed remediation (not applied)**

Prefer containers containing Python 3.11 + pandas 2.2 + PyYAML 6.0 for the three modules; otherwise enforce exact major/minor versions on host; document prerequisites; correct stale comments at `modules/local/canonical_tables/main.nf:168-169`, `merge_qc/main.nf:50-51`, and `multiqc_rna_qc/main.nf:35`.

**Regression tests**

Module nf-test for missing `pandas`/`yaml`; version-check test rejecting Python 3.12/pandas 3.x; container-profile workflow test; stub compatibility test.

---

### AF-D6-005 — Canonical TSV contract ownership

**Contract definition**

- `docs/DATA_CONTRACTS.md:1-7` sets canonical schema version `0.11.0`; field rules at `:33-60`; entity contracts at `:73-117` (GENOME), `:118-177` (GENE), `:178-229` (PROTEIN), `:1112-1239` (MAG), `:1361-1474` (TaxProfiler); invariants at `:1537-1685`.
- Machine schemas: `core/canonical/schemas/mag.schema.yml:1-50`; `core/canonical/schemas/taxonomic_profile.schema.yml:1-45`.
- Baseline ownership: `docs/architecture_audit_2026-11-28/architecture_boundaries.md:13,108-116`; audit report `:136`.

**Owner and consumers**

Parent repo owns canonical TSV family; `docs/DATA_CONTRACTS.md:1517-1525` states schema of record. Builders under `bin/builders/` produce rows; `CANONICAL_TABLES` stages/invokes/publishes them. Adapter owns normalized handoffs, not canonical tables. Consumers include `CANONICAL_DATA` emits (`subworkflows/local/canonical_data/main.nf:201-237`), `CAZYME_REPORT` (`modules/local/cazyme_report/main.nf:9-28`), and `ATLAS_TABLES` (`modules/local/multiqc_genomic/main.nf:25-30`).

**Implementation conformance**

- Outputs declared at `modules/local/canonical_tables/main.nf:109-154`.
- Builders invoked at `:203-324`; published route at `conf/modules.config:153-161`; hard gate at `:434-489`.
- Independent validator reads published tables: `tests/contracts/validate_canonical.py:3-11`; checks at `:1568-1586`.

Residual gaps:

- `docs/DATA_CONTRACTS.md:1517-1525` still says there is no machine-enforced schema validation.
- `:1688-1702` says most validators are not written.
- `:1594` cites `test_every_builder_has_a_data_contract_entry`; no such test found. Actual related test is dispatcher reachability at `tests/bin/builders/test_canonical_integration.py:224-255`.
- Only MAG has explicit builder/schema drift test: `tests/contracts/test_validate_canonical.py:140-156`.

**Assessment**

- Status: VERIFIED.
- Severity: Low for ownership boundary; residual drift is documentation/control risk.
- Failure scenario: contributor trusts stale docs or adds builder without contract entry because cited test does not exist.
- Impact: unregistered/weakly checked artifact could enter `canonical/`; current hard gate mitigates many cross-table defects, not every entity-by-entity builder contract.

**Proposed remediation (not applied)**

Update stale `DATA_CONTRACTS.md` statements; implement or replace cited registration test; add schema/drift tests for additional frozen tables.

---

### AF-D6-006 — Canonical validation hard-gate behavior

**Contract definition**

- `modules/local/canonical_tables/main.nf:434-452`: nonzero validator exit fails task, `CANONICAL_DATA` and run.
- `tests/contracts/validate_canonical.py:1-18`: CLI/exit behavior; `:60-66` treats "no checks ran" as failure.
- Gate evidence `canonical/validation_passed.txt` emitted at `modules/local/canonical_tables/main.nf:144-148`, written at `:478-486`.
- Baseline mitigation: `docs/architecture_audit_2026-11-28/architecture_risks_and_open_questions.md:72`.

**Implementation conformance**

- Validator staged with `checkIfExists: true` (`subworkflows/local/canonical_data/main.nf:169-172`; module declaration `modules/local/canonical_tables/main.nf:75-82`).
- Gate runs after builders and `genome_ids.tsv` publication (`:443-452`); temp dataset assembled at `:458-464`; nonzero exit fails at `:468-476`; PASS stamp written only after success at `:478-486`.
- Validator returns 0 only when no FAIL and at least one check ran (`tests/contracts/validate_canonical.py:60-66,1596-1598`).
- Adapter sub-run IDs intentionally excluded from parent run-id cross-check (`:820-836`).

Stub exception: `modules/local/canonical_tables/main.nf:490-532` creates schema-shaped empty tables and copies `genome_ids.tsv` but does not run validator or write PASS stamp. Stub nf-test asserts success/versions/mag only (`tests/modules/local/canonical_tables/main.nf.test:468-505`).

**Assessment**

- Status: VERIFIED.
- Severity: Low.
- Failure scenario: stub or hand-built canonical directory lacking PASS stamp is treated as validated by downstream reader.
- Impact: false assurance; real scripted runs fail on violations; stub outputs are not contract evidence.

**Proposed remediation (not applied)**

Display PASS-stamp status explicitly in report/consumer UIs; optionally use machine-readable validation status; prevent stub outputs being mistaken for validated datasets.

---

### AF-D6-007 — Reporting outputs versus authoritative outputs

**Contract definition**

- Baseline: `docs/architecture_audit_2026-11-28/architecture_boundaries.md:13,108-116`; evidence matrix `:305-316`.
- `docs/DATA_CONTRACTS.md:1806-1813` defines Genomic Atlas as boundary artifact, not canonical table.
- `subworkflows/local/reporting/main.nf:1-17` states reports are derived views.
- Atlas source/staleness contract: `bin/builders/build_genomic_atlas.py:73-102,1562-1576`.

**Owner and consumers**

Authoritative owner: canonical TSV family published by `CANONICAL_TABLES` (`conf/modules.config:153-161`). Provenance authority: `PROVENANCE` publishes to canonical (`:287-293`). Derived report owners: CAZyme (`:279-285`), Atlas (`:303-309`), MultiQC (`:295-301`). Consumers: `CAZYME_REPORT` (`modules/local/cazyme_report/main.nf:9-28`; `workflows/archeaflow.nf:1473-1483`); `REPORTING` (`subworkflows/local/reporting/main.nf:38-54`; `workflows/archeaflow.nf:1509-1515`).

**Implementation conformance**

- Report processes publish only to `report/`, `atlas/`, `multiqc/`; no report publishes into `canonical/` (`conf/modules.config:279-309`).
- `CAZYME_REPORT` copies staged canonical inputs into task-local `canonical/` (`modules/local/cazyme_report/main.nf:40-50`) but publishes only HTML (`modules/local/cazyme_report/main.nf:30-32`; `conf/modules.config:279-285`).
- `ATLAS_TABLES` emits report, source manifest and versions (`modules/local/multiqc_genomic/main.nf:32-35`); render-time hash at `bin/builders/build_genomic_atlas.py:1562-1576`; staleness guard at `modules/local/multiqc_genomic/main.nf:63-69`.
- Early `MULTIQC` is pre-canonical (`subworkflows/local/reporting/main.nf:5-10`).
- Reports independently optional via `skip_report` (`workflows/archeaflow.nf:1442`) and `skip_atlas` (`:1498`).

Residual gap: CAZyme report has no source-manifest/staleness sidecar; outputs are HTML and versions only (`modules/local/cazyme_report/main.nf:30-32`).

**Assessment**

- Status: VERIFIED.
- Severity: Low.
- Failure scenario: downstream reader treats report output as canonical source, or contributor edits canonical table to satisfy a report.
- Impact: incorrect downstream analysis or false provenance claims. Current code prevents report publication into `canonical/`; Atlas binds itself to hashed inputs.

**Proposed remediation (not applied)**

State non-authoritative status in report headers/metadata; add CAZyme source manifest if strict parity with Atlas required; add test that no report process publishes to `${outdir}/canonical`.

## 4. Cross-reference to immutable baseline

- R08 → AF-D6-002.
- R09 → AF-D6-001.
- R10 → AF-D6-004.
- R13 → AF-D6-003.
- R05 → adjacent adapter test coverage context for AF-D6-001.
- Positive mitigation `canonical validation hard gate` → AF-D6-006.
- Canonical/reporting boundary → AF-D6-005, AF-D6-007.

## 5. Assurance limitations

No files were modified and no workflows, tests, installs, downloads, or Git mutations were run. Test files are cited as existing evidence only; pass claims were not independently reproduced. Line numbers reflect current authoritative working trees and may drift after edits.
