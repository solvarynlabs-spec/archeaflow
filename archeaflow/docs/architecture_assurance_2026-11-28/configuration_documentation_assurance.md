# Stage 6 configuration and documentation assurance

*Assurance date: 2026-11-28. Read-only source, test and documentation inspection only. No files, Git state, workflows, tests, dependencies or downloads were modified or executed. This document does not alter the immutable `docs/architecture_audit_2026-11-28/` baseline.*

Path references are relative to `/Users/mohammedtayyib/Desktop/archeaFlow` unless prefixed with `../ArcheaFlow_adapter_dev/`.

## 1. Scope

This document addresses Workstream E: conflicting Nextflow declarations, the `withName:'docker'` selector, stale lifecycle documentation, stale comments, helper software-version records, and other declarations that appear active but are unreachable or ineffective. It answers E1–E5 and assigns stable finding IDs `AF-E6-*`.

Evidence classifications used: **VERIFIED**, **IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED**, **UNRESOLVED**, **PLANNED**, **LEGACY**, **NOT_APPLICABLE**. A separate state column uses `active`, `inactive`, `redundant`, `stale`, `unresolved` as requested for this workstream.

## 2. Explicit answers E1–E5

### E1 — Authoritative Nextflow version declarations

The only globally enforced declaration is `nextflow.config:701` → `nextflowVersion = '!>=25.04.0'`. In Nextflow manifest semantics, `!` makes the requirement fatal on mismatch. The `>=26.04.0` header at `nextflow.config:15` is stale and not enforced. A second conditional hard floor of `25.10.4` exists only for TaxProfiler.

| Declaration | Exact evidence | State | Evidence classification | Authority |
|---|---|---|---|---|
| Hard global floor `25.04.0` | `nextflow.config:695-703` (`:701`); `conf/base.config:15,48`; `README.md:5,65`; `.github/workflows/ci.yml:77` | active | VERIFIED | Authoritative / enforced at launch |
| Header claim `>=26.04.0` | `nextflow.config:15` | stale | LEGACY | Not authoritative; not enforced |
| Conditional TaxProfiler floor `25.10.4` | `subworkflows/local/taxprofiler_request/main.nf:61-100` (`:73`, `119-125`); `nextflow.config:310-312`; `adapters/taxprofiler/executor.py:12-19,38-41,104-147,297-301` | active, conditional | VERIFIED | Authoritative only when TaxProfiler is dispatched |
| Historical/experiential `25.04.6` | `docs/ARCHITECTURE_DECISIONS.md:245-253` (`:248`) | stale | LEGACY | Historical note, not a contract |
| Example provenance values `25.04.0` / `26.04.6` | `docs/output.md:195`; `tests/ai_agent/fixtures.py:32`; `tests/modules/local/canonical_tables/test_data/provenance.yml:25`; `provenance_mismatched.yml:21` | active as fixtures only | NOT_APPLICABLE | Not declarations |
| Known 26.04 behavior caveat | `conf/base.config:30-34`; `workflows/archeaflow.nf:189` | active | VERIFIED | Explains 26.04 comments; does not change enforced floor |
| Baseline finding | `docs/architecture_audit_2026-11-28/architecture_risks_and_open_questions.md:11,32`; `architecture_evidence_matrix.md:272`; `architecture_audit_report.md:146` | unresolved | UNRESOLVED | Confirms conflict |

Reconciled answer: effective supported runtime is **Nextflow ≥25.04.0 globally**, with **≥25.10.4 required for TaxProfiler dispatch**. `26.04.0` must be described as a tested/known-behavior version, not the declared dependency.

### E2 — Is `withName:'docker'` genuinely dead or conditionally used?

It is genuinely dead in the parent pipeline; it is not conditionally used.

- `nextflow.config:659-662` — `withName: 'docker' { memory = '8G'; cpus = 4 }`, inside `profiles.real` (`nextflow.config:436`) and its `process { }` block (`nextflow.config:564`).
- Nextflow `withName` matches a process name or included alias, not a container engine; `docker { }` would be the config scope form. The block uses process directives (`memory`, `cpus`), so re-scoping to `docker { }` would still be invalid.
- Static enumeration of active `*.nf` process declarations found 40 processes, none named `docker`; every other `withName:` selector in `nextflow.config`, `conf/base.config`, and `conf/modules.config` resolves to a declared process. `'docker'` is the sole orphan selector.
- Real Docker configuration is declared at `nextflow.config:392-399`, `442-443`, `tests/nextflow.config:3-6`, and `modules/local/adapter_dispatch/main.nf:210-230` (generated child config). Child pipelines are separate executions, so the parent selector cannot reach them (`adapters/mag/executor.py:103-121`; `adapters/taxprofiler/executor.py:177-197`).

### E3 — Do stale lifecycle docs contradict implementation?

Yes. Three distinct contradictions exist, with one nuance: `validate_outputs` really is still `NOT_IMPLEMENTED` for MAG/FUNCScan, so not every lifecycle claim is stale.

| Stale claim | Contradicting implementation evidence | State / classification |
|---|---|---|
| `docs/ADAPTER_INTEGRATION_ARCHITECTURE.md:3` "No production workflow wiring yet"; `:50-53` "unwired into the DAG"; `:127` "future DAG gate" | `workflows/archeaflow.nf:73-97`, `336-370`, `504-510`, `637-686`; `nextflow.config:87-92` | stale / LEGACY |
| `docs/ADAPTER_INTEGRATION_ARCHITECTURE.md:140-143` says FUNCScan does not implement `normalize_outputs`; both adapters lack `register_provenance`; repeated at `:202`, `:308` | `../ArcheaFlow_adapter_dev/core/registry.py:126-132`, `997-998`, `1017-1018`, `817-856`; `tests/integration/test_parent_boundary_mock.py:113-115,234-236`; `tests/integration/test_registry_smoke.py:313-319,410-419`; same doc already says resolved at `:306-307` | stale / LEGACY |
| `../ArcheaFlow_adapter_dev/core/contracts/adapter_contract.yml:11-12` lists `validate_outputs` before `normalize_outputs`; also `adapters/mag/contract.yml:25-27`, `adapters/taxprofiler/contract.yml:32-34` | `core/registry.py:93-106` mirrors order but `:134-144` explicitly inverts it for TaxProfiler (`normalize_outputs → validate_outputs → register_provenance`), with comment at `138-139`; execution follows tuple order at `1125-1179`; tests assert stage status, not YAML order | stale / LEGACY |
| Parent comments claiming MAG/FUNCScan provenance `NOT_IMPLEMENTED` | `modules/local/adapter_result_consumer/main.nf:103-105,448-452`; `bin/adapter_provenance.py:4-11` vs `core/registry.py:126,132,998,1018` and tests above | stale / LEGACY |
| `validate_outputs` not implemented for MAG/FUNCScan | `tests/integration/test_parent_boundary_mock.py:114,235`; `tests/integration/test_registry_smoke.py:318,418`; stub-only statuses at `bin/adapter_stub.py:223,232-242` are synthetic | active and correct / VERIFIED |

### E4 — Other declarations with the same problem

Yes. Beyond `withName:'docker'`:

1. `skip_network` — `nextflow.config:70,519`; `nextflow_schema.json:165-169`; comment-only consumer at `workflows/archeaflow.nf:1367-1382`. No network subworkflow/process exists. **inactive / PLANNED**.
2. `skip_phylogeny` — `nextflow.config:65,513`; `nextflow_schema.json:159-164` explicitly calls it a no-op; `README.md:56-58`; `docs/output.md:156`. **inactive / PLANNED**.
3. `multiqc_title` / `multiqc_logo` — `nextflow.config:343-345`; `nextflow_schema.json:516-531`; module uses only config file + `task.ext.args` (`modules/local/multiqc/main.nf:22-30`; `conf/modules.config:295-301`), caller passes only `multiqc_config` (`workflows/archeaflow.nf:839-855`). **inactive / VERIFIED**.
4. `validate_params` — `nextflow.config:350`; `nextflow_schema.json:548-553`; no `nf-schema`/`nf-validation` plugin and no code consumer. `docs/ARCHITECTURE_DECISIONS.md:486` says there is no schema file even though `nextflow_schema.json` exists. **inactive / stale doc / UNRESOLVED**.
5. `monochrome_logs` — `nextflow.config:349`; `nextflow_schema.json:542-546`; no consumer. **inactive / VERIFIED**.
6. `outputDir = params.outdir` — `nextflow.config:356-358`; no production `.nf`/`.py` consumer. `outputDir` in `tests/workflow/main.nf.test` is an nf-test built-in. **redundant / LEGACY**.
7. `config_profile_name` / `config_profile_description` — `conf/test.config:51-52`; no consumer. **redundant / LEGACY**.
8. Schema/config drift in the opposite direction — used/declared adapter params absent from schema: `adapter_docker_dns` (`nextflow.config:130-161`); `adapter_dispatch_runner` / `adapter_fake_runner_module` (`modules/local/adapter_dispatch/main.nf:55-56,83-84`). **unresolved / UNRESOLVED**.

All other `withName:` selectors resolve; `'docker'` is the only orphan.

### E5 — Can a new developer identify the supported runtime without reconciling conflicting docs?

No. A developer reading `nextflow.config:15` sees `>=26.04.0`; `nextflow.config:701` and `README.md:5,65` say `>=25.04.0`; `.github/workflows/ci.yml:77` tests `25.04.0` and `latest-everything`; `subworkflows/local/taxprofiler_request/main.nf:61-100` adds `>=25.10.4` only for TaxProfiler; `conf/base.config:30-34` warns about a 26.04 parser regression. Without reconciling these, the developer cannot tell whether to install 25.04, 25.10, or 26.04, and may misjudge TaxProfiler readiness. The reconciled answer is E1.

## 3. Findings

### AF-E6-001 — Conflicting Nextflow version declarations — HIGH
- **State / classification:** unresolved / UNRESOLVED.
- **Evidence:** `nextflow.config:15`; `nextflow.config:695-703` (`:701`); `conf/base.config:15,30-34,48`; `README.md:5,65`; `.github/workflows/ci.yml:77`; `subworkflows/local/taxprofiler_request/main.nf:61-100` (`:73,119-125`); `nextflow.config:310-312`; `adapters/taxprofiler/executor.py:12-19,38-41,104-147,297-301`; baseline risks `:11,32`; evidence matrix `:272`; audit report `:146`.
- **Failure scenario:** Operator satisfies the header by installing 26.04 and hits the strict-parser caveat (`conf/base.config:30-34`); or installs 25.04 for TaxProfiler and gets a late orchestration failure at `subworkflows/local/taxprofiler_request/main.nf:94-99`.
- **Impact:** Ambiguous supported runtime, avoidable failed runs, inconsistent release docs and CI claims.
- **Proposed remediation:** Keep `!>=25.04.0` as the enforced floor; change `nextflow.config:15` to `Dependencies: Nextflow >= 25.04.0` and add "TaxProfiler dispatch additionally requires >=25.10.4." Mirror in `README.md:63-65`, schema help, and CI documentation. Treat 26.04 as tested, not a dependency.
- **Compatibility:** Do not raise the manifest floor without updating README and CI. Do not remove `!`. Keep the TaxProfiler gate independent.
- **Tests:** Static docs/config consistency test; parent-side gate test proving `<25.10.4` fails only when TaxProfiler is planned; retain adapter tests `tests/adapters/taxprofiler/test_executor.py:24-35,199-218`.

### AF-E6-002 — Orphan `withName:'docker'` resource selector — MEDIUM
- **State / classification:** inactive / VERIFIED.
- **Evidence:** `nextflow.config:436,564,659-662`; correct Docker scope at `nextflow.config:392-399,442-443`, `tests/nextflow.config:3-6`, `modules/local/adapter_dispatch/main.nf:210-230`; child invocations `adapters/mag/executor.py:103-121`, `adapters/taxprofiler/executor.py:177-197`; baseline risks `:19`.
- **Failure scenario:** Operator believes Docker tasks are capped at 8 GB/4 CPUs; actual limits come from other selectors.
- **Impact:** Misleading configuration; no runtime failure attributable to the dead block itself.
- **Remediation:** Delete `nextflow.config:659-662`. If a cap was intended, name the exact process/label deliberately; do not reinterpret as `docker { memory/cpus }`.
- **Compatibility:** Removal is behavior-neutral. Child caps travel via `ADAPTER_MAX_CPUS`/`ADAPTER_MAX_MEMORY` at `modules/local/adapter_dispatch/main.nf:200-230`.
- **Tests:** Config-lint test that every `withName:` selector resolves; assert resolved config no longer contains `'docker'` process selector.

### AF-E6-003 — Lifecycle contract order inverted relative to implementation — MEDIUM
- **State / classification:** stale / LEGACY.
- **Evidence:** `../ArcheaFlow_adapter_dev/core/contracts/adapter_contract.yml:1,4-13` (`:11`, `:12`); `adapters/mag/contract.yml:18-27`; `adapters/taxprofiler/contract.yml:25-34`; `core/registry.py:93-106,113-144,1125-1179`; tests `tests/adapters/taxprofiler/test_integration.py:96-98,109-111`, `tests/integration/test_registry_smoke.py:309`; baseline risks `:14`.
- **Failure scenario:** New adapter validates raw native outputs before normalization; TaxProfiler validation actually consumes normalized records.
- **Impact:** Contract drift, inconsistent adapter behavior, misleading implementation guidance.
- **Remediation:** Update YAML stage lists to `normalize_outputs → validate_outputs → register_provenance`, or declare lifecycle a stage-keyed map with non-semantic ordering. Bump contract versions. Mark `validate_outputs` intentionally absent for MAG/FUNCScan.
- **Compatibility:** Runtime lifecycle is keyed; consumers do not depend on list order. Do not remove stage keys from envelopes.
- **Tests:** Parity test comparing YAML lifecycle to `LIFECYCLE_STAGES` and each `AdapterDef.lifecycle`; assert TaxProfiler ordering.

### AF-E6-004 — Architecture doc claims adapter seam is not wired — MEDIUM
- **State / classification:** stale / LEGACY.
- **Evidence:** `docs/ADAPTER_INTEGRATION_ARCHITECTURE.md:3,50-53,127` vs `workflows/archeaflow.nf:73-97,285-335,336-370,504-510,637-686`; `nextflow.config:87-92`; same doc `:268-275,291-298`; baseline risks `:14`.
- **Failure scenario:** Developer treats boundary as future work, re-wires `ADAPTER_INTEGRATION`, or omits adapter-enabled paths from regression coverage.
- **Impact:** Incorrect mental model, duplicated work, missed test scope.
- **Remediation:** Replace "No production workflow wiring yet" with implemented-but-opt-in wording; update `:50-53` and `:127`.
- **Compatibility:** Documentation-only; preserve default `skip_adapters=true`.
- **Tests:** Doc-evidence check that cited wiring lines exist; retain stub-run DAG parity expectation.

### AF-E6-005 — Architecture doc stale lifecycle readiness claims — MEDIUM
- **State / classification:** stale / LEGACY.
- **Evidence:** `docs/ADAPTER_INTEGRATION_ARCHITECTURE.md:140-143,202,291-292,308` vs `:306-307`; `../ArcheaFlow_adapter_dev/core/registry.py:126-132,817-856,997-998,1017-1018`; `tests/integration/test_parent_boundary_mock.py:113-115,234-236`; `tests/integration/test_registry_smoke.py:313-319,410-419`.
- **Failure scenario:** Reviewer blocks release on unmet G5, or developer adds duplicate FUNCScan normalizer / suppresses provenance transport.
- **Impact:** Incorrect readiness assessment; risk of duplicate or removed working logic.
- **Remediation:** State precisely: MAG and FUNCScan implement `normalize_outputs` and `register_provenance` with `SUCCESS`; `validate_outputs` remains `NOT_IMPLEMENTED` for those two; TaxProfiler implements all three.
- **Compatibility:** Documentation-only; retain honest `NOT_IMPLEMENTED` vocabulary.
- **Tests:** Doc/test parity check for three lifecycle statuses per adapter.

### AF-E6-006 — Parent source comments claim MAG/FUNCScan provenance is `NOT_IMPLEMENTED` — MEDIUM
- **State / classification:** stale / LEGACY.
- **Evidence:** `modules/local/adapter_result_consumer/main.nf:94-105,446-452`; `bin/adapter_provenance.py:4-11`; contradicted by `../ArcheaFlow_adapter_dev/core/registry.py:126,132,817-856,998,1018` and tests `:115,236,319,419`.
- **Failure scenario:** Maintainer bypasses transport for MAG/FUNCScan because comments say they never declare provenance; published bundles lose real child provenance.
- **Impact:** Silent loss of provenance evidence.
- **Remediation:** Rewrite comments to be status-driven from `outputs.provenance.path` / `metadata.provenance_path`.
- **Compatibility:** Comment-only; preserve all status branches.
- **Tests:** Keep `tests/bin/test_adapter_provenance.py:78-82,214-224`; add assertion that a real MAG/FUNCScan-style envelope with declared path is published.

### AF-E6-007 — Helper/identity tool versions missing from master software record — MEDIUM
- **State / classification:** active / VERIFIED.
- **Evidence:** `modules/local/capability_planner/main.nf:45-47,61-64`; `identity_request_digest/main.nf:23-25,46-50`; `identity_finalize_submission/main.nf:24-28,49-53`; `modules/local/provenance/main.nf:40-42,61-64`; `workflows/archeaflow.nf:213,229-230,596-601,685-686,858-859,1209-1210,1311-1312,1329-1330,1484,1517,1535`; calls at `:342,451,459`; `main.nf:65-81`; baseline risks `:21,54-56`.
- **Failure scenario:** Adapter-enabled runs omit planner and identity wheel/Python versions; every run omits provenance builder's Python version; hardcoded `archeaflow_identity: 1.1.0` can drift.
- **Impact:** Incomplete reproducibility record for identity/planning stages.
- **Remediation:** Mix the four helper `versions` channels at their call sites; consider probing installed wheel version.
- **Compatibility:** Additive keys; no cycle (`PROVENANCE` is upstream of `ARCHEAFLOW`).
- **Tests:** Assert `software_versions.yml` contains all four helper entries when applicable and omits adapter-only entries under default `skip_adapters=true`.

### AF-E6-008 — `skip_network` is a declared, schema-exposed no-op — MEDIUM
- **State / classification:** inactive / PLANNED.
- **Evidence:** `nextflow.config:70,519`; `nextflow_schema.json:165-169`; `workflows/archeaflow.nf:1367-1382` (comment only at `:1372-1381`); `docs/usage.md:175`; `CHANGELOG.md:104`; baseline risks `:20,44`.
- **Failure scenario:** User sets `--skip_network=false` expecting network evidence; no process runs.
- **Impact:** False expectation; no fabricated outputs.
- **Remediation:** Keep honest comment; mark parameter hidden/deprecated or implement stage.
- **Compatibility:** Non-breaking.
- **Tests:** Static test that no-op params are flagged; if implemented, nf-test outputs only when enabled.

### AF-E6-009 — `skip_phylogeny` is a declared, schema-exposed no-op — LOW
- **State / classification:** inactive / PLANNED.
- **Evidence:** `nextflow.config:65,513`; `nextflow_schema.json:159-164` (`:162` says "Currently a no-op"); `README.md:56-58`; `docs/output.md:156`.
- **Failure scenario:** User toggles it expecting MAFFT/TrimAl/IQ-TREE output; nothing changes.
- **Impact:** Misleading but explicitly documented toggle.
- **Remediation:** Keep no-op labeling; hide/deprecate or remove until marker source exists.
- **Compatibility:** Non-breaking; do not enable without real marker FASTA.

### AF-E6-010 — `multiqc_title` / `multiqc_logo` never consumed — LOW
- **State / classification:** inactive / VERIFIED.
- **Evidence:** `nextflow.config:343-345`; `nextflow_schema.json:516-531`; `modules/local/multiqc/main.nf:22-30`; `conf/modules.config:295-301`; `workflows/archeaflow.nf:839-855`.
- **Failure scenario:** Operator sets options; report unchanged with no warning.
- **Impact:** Misleading CLI surface.
- **Remediation:** Wire options into `MULTIQC` with path staging/containment, or remove declarations.
- **Compatibility:** Defaults unchanged.
- **Tests:** Default report unchanged; supplied options appear; null leaves flags absent.

### AF-E6-011 — `validate_params` declared with no validator; schema doc contradicts file existence — LOW–MEDIUM
- **State / classification:** inactive + stale doc / UNRESOLVED.
- **Evidence:** `nextflow.config:350`; `nextflow_schema.json:548-553`; no nf-schema/nf-validation plugin; `docs/ARCHITECTURE_DECISIONS.md:486`; CI only runs `nextflow run . --help` (`ci.yml:86-88`).
- **Failure scenario:** Operator assumes runtime schema validation is active; invalid values fail late or silently.
- **Impact:** False assurance; stale architecture decision record.
- **Remediation:** Decide to adopt nf-schema or document `validate_params` inert/hidden; update architecture decision record.
- **Compatibility:** Enabling validation first requires adding undeclared params in AF-E6-015.
- **Tests:** Positive/negative CLI param tests once enabled; doc assertion that architecture decision table matches repository files.

### AF-E6-012 — `monochrome_logs` declared but unused — LOW
- **State / classification:** inactive / VERIFIED.
- **Evidence:** `nextflow.config:349`; `nextflow_schema.json:542-546`; no consumer.
- **Failure scenario:** User sets flag and still sees colored logs.
- **Impact:** Cosmetic/misleading option.
- **Remediation:** Wire into logging or remove/hide.
- **Compatibility:** No functional dependency.

### AF-E6-013 — Unscoped `outputDir` alias is inert — LOW
- **State / classification:** redundant / LEGACY.
- **Evidence:** `nextflow.config:356-358`; no production consumer; `tests/workflow/main.nf.test` uses nf-test built-in.
- **Failure scenario:** Maintainer edits alias expecting output path change; nothing happens.
- **Impact:** Dead compatibility alias.
- **Remediation:** Remove or annotate as no-op legacy alias; keep `workflow.output.mode`.
- **Compatibility:** Behavior-neutral unless external consumer reads unscoped config value.

### AF-E6-014 — `config_profile_name` / `config_profile_description` unused in test profile — LOW
- **State / classification:** redundant / LEGACY.
- **Evidence:** `conf/test.config:51-52`; no consumer.
- **Failure scenario:** Maintainer changes description expecting it in reports; no reader.
- **Impact:** Dead convention-only declarations.
- **Remediation:** Remove or wire into provenance metadata.
- **Compatibility:** Non-breaking.

### AF-E6-015 — Schema omits declared/used adapter parameters — MEDIUM
- **State / classification:** unresolved / UNRESOLVED.
- **Evidence:** `nextflow.config:130-161` (`adapter_docker_dns`); `modules/local/adapter_dispatch/main.nf:55-56,83-84` (`adapter_dispatch_runner`, `adapter_fake_runner_module`); absent from `nextflow_schema.json` adapter properties `:173-247`.
- **Failure scenario:** With validation activated, documented CLI flags are rejected or omitted from `--help`; DNS workaround undiscoverable.
- **Impact:** Broken CLI contract and discoverability loss.
- **Remediation:** Add schema entries; mark test-only params hidden; declare defaults consistent with code fallbacks.
- **Compatibility:** Additive; do not encourage production use of fake runner.
- **Tests:** Schema coverage test for every `params.*` read by `.nf`; `--help` includes `adapter_docker_dns`.

## 4. Classification summary

| ID | State | Evidence classification | Severity | Subject |
|---|---|---|---|---|
| AF-E6-001 | unresolved | UNRESOLVED | High | Conflicting Nextflow version declarations |
| AF-E6-002 | inactive | VERIFIED | Medium | Orphan `withName:'docker'` selector |
| AF-E6-003 | stale | LEGACY | Medium | Lifecycle order contract inverted |
| AF-E6-004 | stale | LEGACY | Medium | "No production wiring" doc claim |
| AF-E6-005 | stale | LEGACY | Medium | Stale lifecycle readiness claims |
| AF-E6-006 | stale | LEGACY | Medium | Stale provenance `NOT_IMPLEMENTED` comments |
| AF-E6-007 | active | VERIFIED | Medium | Missing helper software-version records |
| AF-E6-008 | inactive | PLANNED | Medium | `skip_network` no-op |
| AF-E6-009 | inactive | PLANNED | Low | `skip_phylogeny` no-op |
| AF-E6-010 | inactive | VERIFIED | Low | `multiqc_title` / `multiqc_logo` unused |
| AF-E6-011 | inactive / stale doc | UNRESOLVED | Low–Medium | `validate_params` without validator |
| AF-E6-012 | inactive | VERIFIED | Low | `monochrome_logs` unused |
| AF-E6-013 | redundant | LEGACY | Low | `outputDir` alias unused |
| AF-E6-014 | redundant | LEGACY | Low | Test-profile metadata unused |
| AF-E6-015 | unresolved | UNRESOLVED | Medium | Schema omits declared/used adapter params |

## 5. Cross-reference to immutable baseline

- R03 → AF-E6-001.
- R06 → AF-E6-003, AF-E6-004, AF-E6-005, AF-E6-006.
- R11 → AF-E6-002.
- R12 → AF-E6-008.
- R13 → AF-E6-007.
- New Stage 6 expansions → AF-E6-009 through AF-E6-015.

## 6. Assurance limitations

No Nextflow, Docker, pytest, nf-test, or workflow was executed. Test files are cited as existing assertions only; pass claims were not independently reproduced. Line numbers reflect the current authoritative working trees and may drift after edits.
