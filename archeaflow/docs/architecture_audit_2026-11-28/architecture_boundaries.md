# ArcheaFlow architecture boundaries

*Audit date: 2026-11-28. Read-only review of the current authoritative working trees. Evidence references are `path:line` in `/Users/mohammedtayyib/Desktop/archeaFlow` unless prefixed with `../ArcheaFlow_adapter_dev/`.*

This document is derived from `architecture_inventory.json` and `architecture_evidence_matrix.md`. It describes ownership seams, not desired future state. “Verified” means source and recorded test evidence directly support the boundary; it does not mean this audit executed the workflow.

## 1. Authority model

| Boundary | Owner | Verdict | Evidence |
|---|---|---|---|
| Current parent tree vs generated DAG/snapshot | Parent working tree is authoritative; `archeaflow-source/`, `archeaflow-source.zip`, and stale historical docs are comparison-only | verified | `nextflow.config:24-722`; `workflows/archeaflow.nf:37-1535`; `main.nf:13-85` |
| Parent vs adapter repository | Parent owns semantic authority; adapter owns native execution and adapter-side interpretation | verified | `workflows/archeaflow.nf:320-539`; `modules/local/adapter_dispatch/main.nf:1-18,58-307`; `../ArcheaFlow_adapter_dev/core/registry.py:1050-1302` |
| Canonical dataset vs derived reports | Canonical TSV family is authoritative; CAZyme/Atlas/MultiQC reports are derived views | verified | `subworkflows/local/canonical_data/main.nf:29-238`; `modules/local/canonical_tables/main.nf:42-171,434-489`; `subworkflows/local/reporting/main.nf:34-61` |
| Identity root vs `pipeline_info` | Identity root is authoritative; `pipeline_info` receives report/audit copies only | verified | `bin/identity/phase3_identity.py:1018-1516`; `bin/identity/phase4_publisher.py:1266-1423`; `conf/modules.config:163-227` |
| Parent capabilities vs adapter capabilities | `capability_planner.py` decides REUSE_PARENT/REUSE_INPUT/DISPATCH_ADAPTER/DEFER/BLOCKED | verified | `bin/capability_planner.py:139-171`; `subworkflows/local/capability_planning/main.nf:56-146` |

The master subway map uses eight required colored lines (input/validation, assembly/MAG, QC, functional annotation, comparative genomics, adapter integration, identity lifecycle, canonical/reporting) plus a grey configuration/control line. Double-ring nodes mark interchange components where ownership or control crosses a seam.

## 2. Entry, configuration, and orchestration boundary

`main.nf` is the public entry point. It calls `PIPELINE_INITIALISATION`, builds launch provenance, calls `workflows/archeaflow.nf`, aggregates versions, and registers completion logging (`main.nf:13-85`). The master workflow is the only production DAG that fans validated inputs into scientific, adapter, identity, canonical, and reporting routes (`workflows/archeaflow.nf:37-1535`).

Configuration is split across:

- `nextflow.config` — params, profiles, manifest, execution reports, version constraints (`nextflow.config:24-362,364-722`).
- `conf/base.config` — process defaults, error handling, labels, resources, DB stage-in (`conf/base.config:24-221`).
- `conf/modules.config` — per-process args, containers, publishDir routes, and identity/adapter receipts (`conf/modules.config:20-374`).
- `conf/test.config` — development-only stubs (`conf/test.config:19-118`).

Verified boundary: configuration controls behavior but does not itself execute scientific work. Unresolved edge: `nextflow.config` declares conflicting Nextflow version expectations (`nextflow.config:15` vs `nextflow.config:695-703`), and `withName:'docker'` matches no process (`nextflow.config:659-662`).

## 3. Input and validation boundary

`INPUT_VALIDATION` is the interchange between raw user input and all downstream routes. It validates sample rows, duplicate IDs, basenames, read pairing, assembly-without-reads cases, and file existence before emitting `ch_fasta` and `ch_raw_reads` (`subworkflows/local/input_validation.nf:36-115,119-284`; `workflows/archeaflow.nf:225-237`).

Verified boundary: no scientific process or adapter request is constructed directly from the raw samplesheet; both FASTA and read routes pass through validation first.

## 4. Identity lifecycle boundary

Identity is a submission-level cross-cutting line with three phases:

1. **Phase 2 — request digests and submission envelopes.** `IDENTITY_REQUEST_DIGEST` digests exact staged bytes and explicit roles; `IDENTITY_FINALIZE_SUBMISSION` writes envelopes, TSVs, summary, and persisted `submitted_at` (`modules/local/identity_request_digest/main.nf:11-46`; `modules/local/identity_finalize_submission/main.nf:11-50`; `bin/identity/identity_parent.py:379-654`).
2. **Phase 3 — authoritative sequence/assembly/binning objects.** `IDENTITY_PHASE3_PREFLIGHT` is a real channel dependency; `IDENTITY_FINALIZE_PHASE3` resolves handoff FASTA and finalizes authoritative TSVs/objects (`workflows/archeaflow.nf:396-448,559-568`; `bin/identity/phase3_identity.py:126-209,696-818,1018-1516`).
3. **Phase 4 — immutable generation.** `IDENTITY_PUBLISH_PHASE4` is a single submission-level process gated by `ch_phase4_enabled`; `phase4_parent.py` registers candidate bytes as sequence objects and calls `publish_generation` exactly once (`workflows/archeaflow.nf:545-594`; `modules/local/identity_publish_phase4/main.nf:11-78`; `bin/identity/phase4_parent.py:660-700`).

Verified ownership rules:

- Identity root is isolated, writable, same-filesystem, and lock-capable before identity consumers or dispatch proceed (`workflows/archeaflow.nf:396-448`; `bin/identity/phase3_identity.py:629-693`).
- Phase 4 does not rewrite Phase 3 records. Existing objects are accepted only when bytes remain identical (`bin/identity/phase4_parent.py:660-686`).
- The authoritative Phase 4 registry is an immutable generation plus `CURRENT` pointer under the identity root (`bin/identity/phase4_publisher.py:1330-1423`).
- Only `phase4_publication.json` and `phase4_candidates.json` leave the identity root as `identity_phase4_*.json` receipts in `pipeline_info` (`conf/modules.config:217-227`).

Ambiguous/conditional boundary: `ch_phase4_enabled` is legacy-only and checks for a lowercase 64-hex canonical sample ID. Mixed legacy/canonical batches are not explicitly resolved by the current gate (`workflows/archeaflow.nf:545-557`; `modules/local/identity_publish_phase4/main.nf:38-39`).

## 5. Parent ↔ adapter execution seam

### 5.1 Opt-in gate and capability planning

The adapter seam is disabled by default (`skip_adapters=true`, `adapter_root=null`) and instantiated only with `--skip_adapters=false` (`nextflow.config:87-97`; `workflows/archeaflow.nf:320-336`). `CAPABILITY_PLANNING` emits one plan from raw/read contexts; request producers consume that plan rather than re-deriving ownership (`workflows/archeaflow.nf:335-364`; `bin/capability_planner.py:139-171`).

### 5.2 Request construction

| Request producer | Capability scope | Contract | Evidence |
|---|---|---|---|
| `MAG05_REQUEST` | MAG assembly/binning | planner-driven `input_mode`, deterministic content-derived `run_id`, explicit raw-read or raw-plus-assembly roles | `subworkflows/local/mag05_request/main.nf:1-125` |
| `FUNCSCAN_REQUEST` | AMP/ARG/BGC only; CAZyme stays parent-owned | run-scoped cohorts; AMP requires at least two distinct source samples | `subworkflows/local/funcscan_request/main.nf:1-140`; `bin/capability_planner.py:153-170` |
| `TAXPROFILER_REQUEST` | Taxonomic profiling | explicit Illumina platform; one Kraken2/Bracken database directory; Nextflow ≥25.10.4 gate | `subworkflows/local/taxprofiler_request/main.nf:37-46,127-230` |

### 5.3 Pre-dispatch validation and sole execution seam

`ADAPTER_INTEGRATION` rejects missing `run_id`, staged basename collisions, and duplicate adapter/run-id identities before scheduling dispatch (`subworkflows/local/adapter_integration/main.nf:24-90`). `ADAPTER_DISPATCH` is the only parent-to-adapter execution seam:

1. writes `execution_request.yml` with staged paths, request parameters, execution geography, optional child resource caps, and optional identity envelope;
2. invokes `python -m core.cli run --adapter … --request execution_request.yml --result adapter_result.yml --runner …`;
3. copies the dispatch bundle;
4. propagates CLI exit code `0/1/2` (`modules/local/adapter_dispatch/main.nf:58-307`; `bin/adapter_dispatch_paths.py:8-67`).

Verified boundary: the parent does not import adapter Python in-process. The wire is file-level (`HANDOFF` via `execution_request.yml` / `adapter_result.yml`) plus subprocess status.

### 5.4 Adapter-owned lifecycle

Adapter CLI validates the request, performs identity preflight when present, constructs `AdapterRequest`, and calls `registry.run_adapter` (`../ArcheaFlow_adapter_dev/core/cli.py:284-463`). The registry lazy-imports MAG, FUNCScan, and TaxProfiler and runs a stage-keyed lifecycle; MAG/FUNCScan end with normalize + provenance, while TaxProfiler adds `validate_outputs` after normalization (`../ArcheaFlow_adapter_dev/core/registry.py:120-144,1050-1302`).

Verified boundary: adapter owns parameter validation, native staging, nf-core command construction, output parsing, normalization, native-vs-normalized validation where implemented, and adapter provenance. Parent owns capability decisions, request identity, input roles, handoff transport, canonical registration, and Phase 2/3/4 provenance publication.

Unverified boundary: real native nf-core/Docker/Singularity execution is constructed but not independently proven in this audit. Commands are present for MAG, FUNCScan, and TaxProfiler, and fake-runner tests exercise the wire contract, but no real child pipeline run was performed (`../ArcheaFlow_adapter_dev/adapters/mag/executor.py:83-204`; `../ArcheaFlow_adapter_dev/adapters/funcscan/executor.py:103-157`; `../ArcheaFlow_adapter_dev/adapters/taxprofiler/executor.py:150-224`).

### 5.5 Result consumption and normalized handoffs

`ADAPTER_RESULT_CONSUMER` validates adapter envelope shape, statuses, lifecycle vocabulary, numeric/null exit code, artifact roots, declared artifact paths, and normalized handoff records (`modules/local/adapter_result_consumer/main.nf:108-224,246-494`). Full success requires `adapter_status=OK`, `execution_status=SUCCESS`, and `exit_code=0`; explicit error envelopes are structurally validated but not promoted to success.

Normalized handoff rules:

- FUNCScan is split per sample into `<sample_id>.funcscan` with single-sample manifests.
- MAG is transported only for `manifest_version: "1.1"`, pipeline `nf-core/mag`, exactly one sample, and a `mags` list.
- TaxProfiler is transported only for v1.1 and filtered per declared sample (`modules/local/adapter_result_consumer/main.nf:246-438`; `bin/taxprofiler_handoff.py:95-129`).

Verified boundary: normalized handoffs fan to Phase 3 identity, canonical tables, and MAG feedback. Failed adapter results cannot flow into canonical registration because dispatch propagates nonzero and the consumer does not mark them successful.

### 5.6 MAG feedback loop

Recovered MAG bins re-enter as independent genome FASTA units. `MAG_ASSEMBLY_FEEDBACK` gates overlap/identity; `MAG_FUNCSCAN_PLAN` groups by `source_sample_id` before re-keying so one plan row is emitted per bin (`workflows/archeaflow.nf:605-693`; `subworkflows/local/mag_assembly_feedback/main.nf:1-175`; `subworkflows/local/mag_funcscan_plan/main.nf:20-43`).

Verified boundary: the feedback loop changes scientific inputs through parent-owned planning; it does not create a second parent/child execution seam.

## 6. Canonical and reporting boundary

`CANONICAL_DATA` builds `genome_ids.tsv`, stages native and adapter evidence, calls `CANONICAL_TABLES`, and enforces `validate_canonical.py` as a hard gate (`subworkflows/local/canonical_data/main.nf:29-238`; `modules/local/canonical_tables/main.nf:42-171,434-489`). The canonical TSV family is published to `${outdir}/canonical` (`conf/modules.config:153-161`).

Derived consumers do not become canonical sources:

- `CAZYME_REPORT` consumes five gating canonical tables plus optional evidence (`workflows/archeaflow.nf:1442-1485`).
- `ATLAS_TABLES` consumes canonical inputs and writes a content-hashed source manifest with a staleness guard (`subworkflows/local/reporting/main.nf:34-61`; `bin/builders/build_genomic_atlas.py:73-102,1562-1576`).
- `SOFTWARE_VERSIONS` collects executed task versions into the run software record (`modules/local/software_versions/main.nf:21-65`).

Verified boundary: `validate_canonical.py` excludes adapter-derived tables from the parent run-id cross-check because their `run_id` columns contain adapter sub-run IDs. This exception is intentional, not a missing identity chain (`tests/contracts/validate_canonical.py:132-133`).

Unresolved boundary: `candidate_manifest.json` is documented and a builder exists, but no current DAG invocation, emit, or publishDir was found (`docs/DATA_CONTRACTS.md:1760-1768`; `bin/builders/build_candidate_manifest.py:1-44`).

## 7. External resource boundaries

| Resource class | Boundary status | Notes | Evidence |
|---|---|---|---|
| Reference databases (CheckM2, GTDB-Tk, Kraken2, BUSCO, dbCAN, eggNOG, InterProScan, FUNCScan models, TaxProfiler Kraken2/Bracken) | unresolved | Paths and descriptors are configured and validated structurally, but database contents, versions, and checksums are externally owned | `nextflow.config:250-340`; `main.nf:44-62`; `subworkflows/local/taxprofiler_request/main.nf:154-217` |
| Container engine and BioContainers images | verified config / unresolved contents | Profiles are wired; image contents and pull availability are not proven | `nextflow.config:364-420`; `modules/local/checkm2/main.nf:5-10`; `modules/local/kraken2/main.nf:5-10` |
| InterProScan official container | verified | DB bind mount is strict and configured under `ext.interproscan_data_dir` | `modules/local/interproscan/main.nf:39-145`; `conf/modules.config:99-120` |
| Host Python 3.11 + pandas/PyYAML | unresolved | Python-only modules assume host libraries under container profiles where conda is disabled | `modules/local/canonical_tables/main.nf:161-184`; `modules/local/merge_qc/main.nf:45-65` |
| Exact Python 3.12.4 + `archeaflow_identity` wheel | verified contract | Required for identity/adapter preflight; operational installation is external | `workflows/archeaflow.nf:371-389`; `identity/pyproject.toml:6-7` |
| Adapter checkout | verified contract | Required only when `skip_adapters=false`; path sanitized and validated | `nextflow.config:80-97`; `modules/local/adapter_dispatch/main.nf:119-127`; `bin/adapter_dispatch_paths.py:8-67` |

## 8. Publication boundary

| Destination | Authority | Producer(s) | Evidence |
|---|---|---|---|
| `${outdir}/canonical/*` | authoritative dataset | `CANONICAL_TABLES` | `conf/modules.config:153-161` |
| `<identity_root>/v1/phase4/generations/<id>` and `CURRENT` | authoritative identity registry | `publish_generation` | `bin/identity/phase4_publisher.py:1330-1423` |
| `${outdir}/pipeline_info/identity_phase4_*.json` | report/audit copy | `IDENTITY_PUBLISH_PHASE4` | `conf/modules.config:217-227` |
| `${outdir}/adapter/**` | intermediate transport bundle | `ADAPTER_DISPATCH` / `ADAPTER_RESULT_CONSUMER` | `conf/modules.config:241-264` |
| `${outdir}/atlas/*`, `${outdir}/report/*` | derived reports | `ATLAS_TABLES`, `CAZYME_REPORT`, MultiQC | `conf/modules.config:279-309` |
| `${outdir}/pipeline_info/execution_*`, `trace_*`, `timeline_*`, `dag_*` | run audit | Nextflow reports | `nextflow.config:706-722` |

The boundary rule is: authoritative registries stay in canonical/identity roots; `pipeline_info` is an audit/report surface and must not be treated as the identity authority.
