# Stage 6 change recommendations

*Assurance date: 2026-11-28. Recommendations only — no remediation was applied. No source, config, schema, test, workflow, Git state, dependency, database, container, or worktree modification was made.*

These recommendations are for architecture-lead authorization. They are derived from `architecture_findings_register.md` and the five workstream deliverables. Line references are to current authoritative working trees and may drift after edits.

## 1. Architecture-lead decisions required before implementation

| Decision | Finding IDs | Decision needed | Compatibility consequence |
|---|---|---|---|
| Mixed-batch Phase 4 policy | AF-A6-001, AF-A6-002, AF-A6-004, AF-A6-005 | Choose: fail whole batch, per-sample publication, or explicit mixed-mode generation. Recommended: keep upstream canonical/legacy consistency rule and make Phase 4 all-or-none on validated canonical mode. | Changing empty/mixed behavior affects receipts, `CURRENT`, and Phase 3 side effects. Legacy-only must remain untouched. |
| Empty-candidate policy | AF-A6-003 | Decide whether header-only generations are valid or whether zero eligible candidates must fail closed. | Reads-only canonical runs currently publish an empty generation; changing this requires fixture and operator review. |
| Supported Nextflow runtime | AF-C6-001, AF-E6-001, AF-B6-07, AF-C6-002 | Choose one parent manifest floor and whether TaxProfiler remains an exception. Recommended: one declared floor covering TaxProfiler or one documented exception with early gate. | Raising the floor drops 25.04.x; retaining it requiresTaxProfiler gate. CI matrix must be re-baselined. |
| Reproducibility acceptance bar | AF-C6-006 through AF-C6-011 | Decide whether production approval requires container digests, DB release/checksum fields, run-time fingerprint verification, and effective-config hashing. | Stricter controls may reject mutable mirrors or manually stamped databases. |
| `candidate_manifest.json` contract status | AF-D6-002 | Decide whether it is a current production handoff or deferred/planned. | Wiring adds artifact; deferring requires correcting current-tense docs and `PASS` claims. |
| FUNCScan handoff version policy | AF-D6-001 | Decide whether `manifest_version` becomes mandatory, optional with legacy mode, or remains intentionally absent. | Immediate mandatory enforcement breaks current fixtures/manifests. |
| Helper-version artifact model | AF-C6-005, AF-E6-007, AF-D6-003 | Decide whether helper versions join master `software_versions.yml` or a separate `helper_versions.yml`. | Additive either way; separate file avoids potential cycle/consumer concerns. |
| Effective-config/provenance schema | AF-C6-011, AF-C6-012, AF-C6-013 | Decide which resolved config, host paths, env vars and source digest are required in every run record. | Additive fields; may expose host-specific data requiring redaction policy. |

## 2. Priority 1 — conditions blocking architecture approval

### R1.1 Decide and enforce mixed-batch Phase 4 semantics
- **Findings:** AF-A6-001, AF-A6-002, AF-A6-004, AF-A6-005.
- **Proposed change:** Derive `ch_phase4_enabled` from validated identity mode or canonical sample membership rather than a standalone lowercase 64-hex regex. Require all envelope samples canonical before enabling. Validate all candidates against Phase 2/3 evidence before writing any Phase 3 object or row, or defer TSV upserts until after successful `publish_generation`.
- **Compatibility:** Preserve legacy-only no-op, canonical-only byte stability, Phase 3 append-only semantics, and retry/idempotency.
- **Tests:** Workflow cases for canonical-only, legacy-only, mixed samplesheet, mixed envelopes reaching Phase 4, invalid handoff; Phase 3 snapshot assertion; gate false/true process tests.

### R1.2 Reconcile supported runtime declarations and CI
- **Findings:** AF-C6-001, AF-E6-001, AF-B6-07, AF-C6-002.
- **Proposed change:** Choose one authoritative Nextflow floor; align `nextflow.config:15`, `nextflow.config:701`, `conf/base.config:15`, `README.md:5,65`, `docs/output.md:195`, and `.github/workflows/ci.yml:77`. Keep the TaxProfiler-specific gate only if explicitly documented as an exception. Replace mutable `latest-everything` with pinned validated versions.
- **Compatibility:** 25.10.4 satisfies the existing manifest; CI 25.04 stub jobs require re-baselining. Do not remove `!` from the manifest.
- **Tests:** Static docs/config consistency test; early gate failure test; pinned CI versions; fake-runner TaxProfiler dispatch assertion.

### R1.3 Pin and report container identity
- **Findings:** AF-C6-006, AF-C6-007.
- **Proposed change:** Add a per-image digest map under `conf/`, resolve production directives to `image@sha256:...`, record resolved container identifier in each task's `versions.yml` and/or Nextflow trace, and provide a local-mirror override.
- **Compatibility:** Verify tag-to-digest equivalence before pinning. Galaxy Depot singularity URLs and InterProScan container paths need separate digest syntax. No container content was inspected in Stage 6.
- **Tests:** CI digest resolution for all declared images; assert no bare tags in production config; assert report and trace contain resolved image identity.

### R1.4 Strengthen database identity and verification
- **Findings:** AF-C6-008, AF-C6-009, AF-C6-010.
- **Proposed change:** Add additive stamp fields for `version`/`release`/`source_url`/`provider_sha256`; copy them into parent and adapter provenance; add a run-time `--verify` mode that recomputes the manifest and fails closed on mismatch; correct `docs/DATABASE_SETUP.md` CLI/status literals.
- **Compatibility:** Keep existing `fingerprint` for compatibility. Verify once at launch, not per task, to avoid multi-GB reads.
- **Tests:** Equal fingerprint/different release test; mutate-file failure test; unchanged-database reproducibility; doc-contract test.

### R1.5 Record effective configuration and source identity
- **Findings:** AF-C6-011, AF-C6-012, AF-C6-013.
- **Proposed change:** Publish a normalized effective-config artifact containing resolved params, selected profiles, config file hashes, DB paths/fingerprints, absolute paths/versions of host tools, relevant env vars, and a source-tree digest alongside `pipeline_version: 0.1.0-dev`.
- **Compatibility:** Additive. Define redaction for host paths/env values. Keep raw command line for human readability.
- **Tests:** Two `$HOME` values produce different config fingerprint; repeated runs identical; source digest changes when `.nf` changes.

### R1.6 Reconcile Python runtime matrix
- **Findings:** AF-C6-003, AF-D6-004, AF-C6-012.
- **Proposed change:** Publish one runtime matrix document. Reconcile module `environment.yml` pins with emitted `versions.yml` labels and container tags. Pin host interpreter paths explicitly for Python-only modules or provide containers containing Python 3.11 + pandas 2.2 + PyYAML 6.0. Preserve exact `==3.12.4` for identity and make CI test both that and the host runtime.
- **Compatibility:** Do not relax the exact identity wheel requirement without updating the wheel contract. Container changes alter execution semantics and require image availability.
- **Tests:** Environment/label equality test; identity preflight fail-closed on wrong Python; module nf-tests for missing/wrong host libraries.

## 3. Priority 2 — medium conditions and contract cleanup

### R2.1 Capture current-HEAD real execution evidence
- **Findings:** AF-B6-06, AF-B6-08.
- **Proposed change:** Preserve historical R18/RV3 artifacts, then add a repeatable recipe and one current-HEAD native parent dispatch capturing trace, request/result bundles, validated bundle, provenance, and canonical rows.
- **Compatibility:** No runtime change. Requires separate authorization and existing local database/images.
- **Tests:** Fake-runner current-HEAD wiring first; then one native single-sample dispatch.

### R2.2 Complete helper/identity version coverage
- **Findings:** AF-C6-005, AF-E6-007, AF-D6-003.
- **Proposed change:** Expose `CAPABILITY_PLANNER.out.versions`; mix planner, request digest, finalize submission, and provenance versions into either `ch_versions` or a dedicated helper version artifact. Derive identity version from installed wheel metadata rather than a literal.
- **Compatibility:** Additive; no cycle for `PROVENANCE`. Stub runs remain marked.
- **Tests:** Adapter-enabled stub asserts helper entries; default run omits adapter-only entries; conflicting helper versions warn.

### R2.3 Resolve `candidate_manifest.json` and FUNCScan handoff contract status
- **Findings:** AF-D6-001, AF-D6-002.
- **Proposed change:** For candidate manifest, either wire a dedicated emit/publish path with zero-candidate policy or formally mark deferred and remove current-tense `PASS` claims. For FUNCScan, add `manifest_version` to producer and rewritten handoff with an explicit legacy policy.
- **Compatibility:** Do not add candidate manifest to `CANONICAL_TABLES.out.all`; use a dedicated channel. Do not make FUNCScan version mandatory without legacy acceptance mode.
- **Tests:** Builder/determinism/zero-candidate tests; DAG emit test; FUNCScan version positive/negative tests; canonical registration unchanged test.

### R2.4 Remove or reconcile dead/inactive configuration
- **Findings:** AF-E6-002, AF-E6-008, AF-E6-009, AF-E6-010, AF-E6-011, AF-E6-012, AF-E6-013, AF-E6-014, AF-E6-015.
- **Proposed change:** Delete orphan `withName:'docker'`; hide/deprecate no-op and unused parameters or wire them deliberately; decide nf-schema adoption; add schema entries for `adapter_docker_dns`, `adapter_dispatch_runner`, and `adapter_fake_runner_module`; remove redundant aliases or mark them no-op.
- **Compatibility:** Removal is behavior-neutral where no consumer exists. Enabling validation first requires schema coverage for all used params.
- **Tests:** Config-lint selector resolution; schema coverage for all `params.*` reads; `--help` assertions; default-output unchanged tests.

### R2.5 Correct stale contracts, docs and comments
- **Findings:** AF-E6-003, AF-E6-004, AF-E6-005, AF-E6-006, AF-B6-07, AF-A6-001 (evidence-matrix row).
- **Proposed change:** Update adapter lifecycle YAML order or declare ordering non-semantic; replace "No production wiring yet"; state precise MAG/FUNCScan/TaxProfiler lifecycle readiness; rewrite provenance comments to be status-driven; reconcile Phase 4 evidence-matrix row `:210`; consume or delete duplicated `external_pipelines.yml`.
- **Compatibility:** Documentation-only except config duplication decision. Preserve envelope stage-key sets and `NOT_IMPLEMENTED` vocabulary where accurate.
- **Tests:** Doc/test parity checks; lifecycle key-set parity; evidence-link existence tests.

### R2.6 TaxProfiler planner coverage
- **Findings:** AF-B6-02.
- **Proposed change:** Add direct planner tests for raw-read presence/absence, parent-result suppression, and `from_mag` not authorizing a second FUNCScan dispatch.
- **Compatibility:** Additive test coverage only.
- **Tests:** Unit/subworkflow nf-tests plus fake-runner parent run inspecting `capability_plan.json`.

## 4. Priority 3 — low-severity hygiene

- Mark network and phylogeny parameters hidden/deprecated in schema and help while PLANNED (AF-E6-008, AF-E6-009, AF-C6-014).
- Add non-authoritative status to report headers/metadata and optionally add CAZyme source manifest parity with Atlas (AF-D6-007).
- Update stale `DATA_CONTRACTS.md` validator claims and implement/replace the cited builder-contract registration test (AF-D6-005).
- Make report consumers distinguish absent `validation_passed.txt` from PASS (AF-D6-006).

## 5. Explicit non-application statement

None of these recommendations was applied in Stage 6. No remediation was implemented in source, config, schema, tests, workflow, Git state, dependencies, containers, or databases. All proposed changes require architecture-lead authorization and a separate implementation change set.
