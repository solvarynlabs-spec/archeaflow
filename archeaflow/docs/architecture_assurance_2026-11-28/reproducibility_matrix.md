# Stage 6 reproducibility matrix

*Assurance date: 2026-11-28. Read-only source, test, documentation and pre-existing output inspection only. No workflow, test, container pull, image inspection, database read, dependency install, Git mutation, or file modification was performed. This document does not alter the immutable `docs/architecture_audit_2026-11-28/` baseline.*

Path references are relative to `/Users/mohammedtayyib/Desktop/archeaFlow` unless prefixed with `../ArcheaFlow_adapter_dev/`. Runtime-observed evidence comes only from pre-existing logs and result artifacts, which remain potentially stale relative to the authoritative uncommitted working tree.

## 1. Scope

This matrix addresses Workstream C: Nextflow runtime declarations, parent Python runtime, adapter Python runtime, helper processes, external CLI tools, containers, reference databases, configuration profiles, and software-version reports. It answers C1–C9 and assigns stable finding IDs `AF-C6-*`.

Evidence classifications used: **VERIFIED**, **IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED**, **UNRESOLVED**, **PLANNED**, **LEGACY**, **NOT_APPLICABLE**.

## 2. Explicit answers C1–C9

### C1 — Every Nextflow version declaration and authoritative location

| # | Declaration | Exact path:line | Kind | Authority |
|---|---|---|---|---|
| 1 | `Dependencies: Nextflow >= 26.04.0` | `nextflow.config:15` | header comment | Documentation only; no runtime effect |
| 2 | `nextflowVersion = '!>=25.04.0'` | `nextflow.config:701` (block `695-703`) | `manifest{}` directive | Authoritative enforcement point for the parent pipeline; `!` makes the check mandatory |
| 3 | `version = '0.1.0-dev'` | `nextflow.config:702` | manifest pipeline label | Labels pipeline, not runtime |
| 4 | `Dependencies: Nextflow >= 25.04.0` | `conf/base.config:15` | header comment | Documentation only |
| 5 | `// (supported by the nextflowVersion = '!>=25.04.0' ...)` | `conf/base.config:48-49` | comment | Restates #2; notes 26.04 `errorStrategy` regression at `conf/base.config:30-34` |
| 6 | `nf-core/taxprofiler 2.0.1 requires Nextflow >= 25.10.4` | `nextflow.config:310-312` | comment | Documents conditional constraint |
| 7 | `def min_nextflow = '25.10.4'` + comparison and `error` | `subworkflows/local/taxprofiler_request/main.nf:73,74-99`, invoked via `subscribe` at `119-125` | orchestration-time gate | Conditional; authoritative only when TaxProfiler is dispatched |
| 8 | `MIN_NEXTFLOW_VERSION = "25.10.4"` | `../ArcheaFlow_adapter_dev/adapters/taxprofiler/executor.py:41` (documented `12-19,38-40`) | adapter constant | Adapter-side requirement |
| 9 | `nextflow_runtime_preflight()` → `subprocess.run([nextflow_bin, "-version"])`, `found < minimum_version` → `ExecutionError` | `../ArcheaFlow_adapter_dev/adapters/taxprofiler/executor.py:86-147`, called only when `runner is subprocess.run` at `297-300` | real-launch probe | Authoritative for real TaxProfiler child launches; skipped by fake-runner tests |
| 10 | Badge `>=25.04.0` / requirements `>=25.04.0` | `README.md:5`, `README.md:65` | docs | Documentation |
| 11 | `NXF_VER: ["25.04.0", "latest-everything"]` | `.github/workflows/ci.yml:77` (installed at `81-84`) | CI matrix | Tests one exact minimum plus one mutable rolling version |
| 12 | `nextflow_version: 25.04.0` example | `docs/output.md:195` | docs example | Non-authoritative |
| 13 | `--nextflow-version 26.04.6` example | `bin/build_provenance.py:46` | docs/CLI example | Non-authoritative |
| 14 | "working Nextflow 25.04.6 and nf-test 0.9.2 obtained" | `docs/ARCHITECTURE_DECISIONS.md:248` | historical note | Historical evidence only |
| 15 | `nextflow_version: 26.04.6` fixtures | `tests/bin/test_collate_versions.py:46`, `tests/ai_agent/fixtures.py:32`, `tests/identity/test_data/digest-mag.json:5`, `tests/modules/local/canonical_tables/test_data/provenance.yml:25` | test data | Test fixtures, not runtime declarations |
| 16 | Child pipeline versions | `../ArcheaFlow_adapter_dev/configs/external_pipelines.yml:1-11`; `adapters/mag/executor.py:32`; `adapters/funcscan/executor.py:108`; `adapters/taxprofiler/executor.py:36` | `-r <pipeline version>` | Pins child pipeline release, not Nextflow runtime |

Three materially different Nextflow constraints are active in source: `>=26.04.0` (`nextflow.config:15`), `!>=25.04.0` (`nextflow.config:701`), and `>=25.10.4` (`subworkflows/local/taxprofiler_request/main.nf:73`; `adapters/taxprofiler/executor.py:41`).

### C2 — Which declaration actually governs execution

1. **Parent launch:** `nextflow.config:701` is the only declaration Nextflow itself enforces for the parent pipeline. The `>=26.04.0` header at `nextflow.config:15` is inert.
2. **TaxProfiler dispatch (parent side):** `subworkflows/local/taxprofiler_request/main.nf:69-125` raises the effective floor to `25.10.4` for that branch and fails before tasks run. It explicitly does not raise ArcheaFlow's own minimum (`main.nf:65-67`).
3. **TaxProfiler child launch (adapter side):** `../ArcheaFlow_adapter_dev/adapters/taxprofiler/executor.py:86-147` probes the `nextflow` binary on PATH and refuses launch below `25.10.4`; this is bypassed under fake runners (`executor.py:297-300`).
4. **Observed runtime evidence:** parent `.nextflow.log:2` = `version 26.10.7`; `.nextflow.log.5:2` = `version 26.10.5`; child `../ArcheaFlow_adapter_dev/runs/parent_combined_2M/results_v18/adapter/taxprofiler/taxprofiler-091e90454633-158cfc42/provenance/taxprofiler_provenance.yml:96` = `Nextflow: 26.10.5`. All satisfy the constraints, so no conflict was triggered in these artifacts.
5. **CI blind spot:** `.github/workflows/ci.yml:77` tests `25.04.0`, which satisfies the manifest but fails both TaxProfiler gates; `latest-everything` is mutable. CI does not prove a single supported runtime.

There is no single authoritative supported-runtime statement; the header at line 15 is misleading.

### C3 — Conflicting Python version requirements

| Scope | Required Python | Exact source |
|---|---|---|
| Identity wheel | exact `==3.12.4` | `identity/pyproject.toml:9`; `identity/src/archeaflow_identity/version.py:3`; verified at runtime by `identity/src/archeaflow_identity/preflight.py:35-36` |
| Parent identity/adapter CLI | exact `3.12.4` interpreter with pinned wheel | `nextflow.config:102-117`; `workflows/archeaflow.nf:378-389`; `nextflow_schema.json:210,217`; `../ArcheaFlow_adapter_dev/core/cli.py:22-24`; `core/identity.py:6,36` |
| Adapter CLI interpreter | exact `3.12.4` | `identity/deploy/install_shared_wheel.py:23-24,230-232,247-249`; `modules/local/adapter_dispatch/main.nf:78-81,120,250-253` |
| CI Python | `3.11` | `.github/workflows/ci.yml:27,48` |
| Host Python for Python-only modules | `3.11` + pandas 2.2 + PyYAML 6.0 | `modules/local/canonical_tables/main.nf:48,163-184`; `modules/local/merge_qc/main.nf:45-65` |
| `adapter_dispatch` conda env | `3.10` | `modules/local/adapter_dispatch/environment.yml:5` |
| `adapter_result_consumer` conda env | `3.10` | `modules/local/adapter_result_consumer/environment.yml:5` |
| `canonical_tables`, `cazyme_report`, `extract_16s`, `merge_qc`, `provenance`, `software_versions` conda envs | `3.11` | respective `environment.yml:9/6/6/6/9/7` |
| `dbcan`, `dbcan_gff_normalize` conda envs | `3.12` | `modules/local/dbcan/environment.yml:12`; `modules/local/dbcan_gff_normalize/environment.yml:6` |
| `multiqc_genomic` conda env | `>=3.10` | `modules/local/multiqc_genomic/environment.yml:6` |
| `extract_16s`, `select_representative_16s`, `cazyme_report` containers | `python:3.10` | `modules/local/extract_16s/main.nf:5-8`; `select_representative_16s/main.nf:5-8`; `cazyme_report/main.nf:5-7` |
| Emitted `versions.yml` labels | `3.10`, `3.11`, `3.12` inconsistently | `modules/local/select_representative_16s/main.nf:123`; `canonical_tables/main.nf:529`; `merge_qc/main.nf:94`; `provenance/main.nf:73`; `adapter_dispatch/main.nf:303` |
| Build-tool site-packages fallback on host | `python3.10` path | `identity/deploy/install_shared_wheel.py:66` |

Direct conflict examples: `modules/local/adapter_dispatch/environment.yml:5` declares `python=3.10` while `modules/local/adapter_dispatch/main.nf:78,303` describes/emits a `3.12` runtime; `modules/local/provenance/environment.yml:9` declares `3.11` while `main.nf:73` emits `3.12`; `modules/local/extract_16s/environment.yml:6` declares `3.11` while `main.nf:5-8` uses `python:3.10`.

Observed pre-existing outputs report `python: 3.10.2` and `3.10.18` in `results/announcement_test/pipeline_info/software_versions.yml:10,14,26,33` and `python: 3.10.18` in `../ArcheaFlow_adapter_dev/runs/parent_combined_2M/results_v18/pipeline_info/software_versions.yml:10,12`; these are module host interpreters, not the exact `3.12.4` identity/adapter runtime.

### C4 — Are tool versions recorded for all helper processes?

No. Master collection is built only from channels explicitly mixed into `ch_versions`: `workflows/archeaflow.nf:229-231`, `596-601`, `685-687`, `858-860`, `1209-1211`, `1311-1313`, `1329-1331`, `1484`, `1517`; consumed at `main.nf:79-81`.

Omitted despite emitting `versions.yml`:

- `CAPABILITY_PLANNER` — `modules/local/capability_planner/main.nf:47,61-64`; `subworkflows/local/capability_planning/main.nf:137-146` emits no `versions` channel.
- `IDENTITY_REQUEST_DIGEST` — `modules/local/identity_request_digest/main.nf:25,46-50`; invoked at `workflows/archeaflow.nf:451-466` but absent from the mix at `596-601`.
- `IDENTITY_FINALIZE_SUBMISSION` — `modules/local/identity_finalize_submission/main.nf:28,49-53`; same omission.
- `PROVENANCE` — `modules/local/provenance/main.nf:42,61-64`; `main.nf:54-68` consumes only `PROVENANCE.out.provenance`.

Adapter child tool versions are captured in adapter provenance, not parent `software_versions.yml`. Skipped processes contribute nothing (`main.nf:73-77`; `modules/local/software_versions/main.nf:4-15`).

### C5 — Do reports identify actual executable versions or configured labels?

Mixed. Actual runtime captures include `barrnap/main.nf:46`, `checkm2/main.nf:34-45`, `kraken2/main.nf:36-48`, `dbcan/main.nf:162-175`, `prodigal/main.nf:35-48`, `quast/main.nf:44-57`, `canonical_tables/main.nf:428-432`, `merge_qc/main.nf:81-85`, `adapter_dispatch/main.nf:282-285`, `identity_request_digest/main.nf:49`, `identity_finalize_submission/main.nf:52`. Stub labels are paired with `execution: stub` warnings in `bin/collate_versions.py:128-142`.

Configured labels presented as versions include `../ArcheaFlow_adapter_dev/adapters/mag/mapper.py:163-165`, `funcscan/mapper.py:61`, `taxprofiler/mapper.py:86-88`; hardcoded `archeaflow_identity: 1.1.0` at `modules/local/identity_request_digest/main.nf:48` and `identity_finalize_submission/main.nf:51`; and manifest `pipeline_version: 0.1.0-dev` at `nextflow.config:702`, which does not identify source content in an uncommitted tree.

The actual child revision is recorded elsewhere: `../ArcheaFlow_adapter_dev/runs/parent_combined_2M/results_v18/adapter/taxprofiler/taxprofiler-091e90454633-158cfc42/provenance/taxprofiler_provenance.yml:81-97` shows `nf-core/taxprofiler: v2.0.1-g5dc1891`, real tool versions (`kraken2: 2.1.5`, `bracken: 3.0.1`, `pigz: 2.8`), and `Nextflow: 26.10.5`. It is not merged into the parent master report.

Container identity is absent: `bin/collate_versions.py:128-136` records only `container_engine`; execution trace `results/announcement_test/pipeline_info/execution_trace_2026-09-13_01-59-13.txt:1` has no container column.

### C6 — Do database identifiers include version / release / checksum / fingerprint?

Fingerprint: yes. `bin/fingerprint_database.py:48-103` computes SHA-256 over a sorted manifest of `filename`, `size`, and full content hashes for files ≤ 8 MiB (`CONTENT_HASH_MAX_BYTES` at `45`). `bin/build_provenance.py:113-120` copies `fingerprint`, `file_count`, `total_bytes`, `stamped_at` into `canonical/provenance.yml`; a real example exists at `results/announcement_test/canonical/provenance.yml:11-46`.

Version/release/checksum: no. `docs/DATABASE_SETUP.md:346-356` states versions are user-tracked manually; `:409-420` declines checksum verification; `:545-552` states the fingerprint does not verify integrity or identify a release. `bin/build_provenance.py:223-227` repeats the caveat.

Adapter side: `../ArcheaFlow_adapter_dev/adapters/taxprofiler/staging.py:40,155-170` writes `databases.csv` with only `tool, db_name, db_params, db_type, db_path`. Observed `db_name: standard8_20260626` is a human-readable name, not a declared version field.

Doc/implementation drift: `docs/DATABASE_SETUP.md:490,500-511,538` documents `--db-dir` and `--check` and "first 16 characters", but `bin/fingerprint_database.py:107-120` accepts only `--name/--path/-o/--summary`; `bin/build_provenance.py:116` records the full digest. `:527-528` documents `UNSTAMPED`, while code emits `UNFINGERPRINTED`/`UNREADABLE`/`UNMATCHED` (`bin/build_provenance.py:78-111`).

### C7 — Are containers pinned by digest or mutable tags?

All mutable tags; no digest pinning. Twenty-four module container directives use Biocontainers/Galaxy Depot tags or an official tag, e.g. `modules/local/checkm2/main.nf:8-10`, `kraken2/main.nf:8-10`, `dbcan/main.nf:52-54`, `quast/main.nf:6-14`, `interproscan/main.nf:54-62`, `software_versions/main.nf:31-33`. A repository-wide search for `@sha256` in `.nf`/`.config`/`.yml`/`.md` found none. Explicit acknowledgement: `docs/usage.md:125-127`, `CHANGELOG.md:102`, `docs/ARCHITECTURE_DECISIONS.md:490,515`. No container content was inspected.

### C8 — Can two runs claim the same config but use a different DB/image?

Yes, in three independent ways:

1. DB content drift: database params are plain paths (`nextflow.config:322-335`; `real` profile fixes them under `$HOME/db/archeaflow/...` at `436-486`). The pipeline reads an existing stamp (`bin/build_provenance.py:78-120`) and never recomputes it.
2. Image retag: tags are mutable (C7) and reports record only `container_engine` (`bin/collate_versions.py:128-136`).
3. Child pipeline resolution: executors launch `nextflow run <pipeline> -r <release tag>` (`adapters/mag/executor.py:83-107`; `funcscan/executor.py:103-126`; `taxprofiler/executor.py:150-197`) with `nextflow_bin="nextflow"` from PATH. Config pins a release label, not a commit digest.

### C9 — Are external host dependencies explicitly declared?

Partially. Declared: Nextflow (`README.md:65`, `nextflow.config:701`), container engine (`README.md:66-70`), adapter checkout (`nextflow.config:81-97`), exact `3.12.4` interpreters + wheel (`nextflow.config:102-117`; `workflows/archeaflow.nf:378-389`), host Python 3.11 + pandas + PyYAML (`modules/local/canonical_tables/main.nf:161-184`; `merge_qc/main.nf:43-67`), local DB paths, child pipeline releases, and config assets.

Implicit or undeclared: `python3` on PATH for many helper processes; `nextflow` binary on PATH for adapter child launches; `git` for nf-core remote pull; container runtime daemon; offline build path `/opt/miniconda3/envs/archeaflow/lib/python3.10/site-packages` (`identity/deploy/install_shared_wheel.py:66`); `ADAPTER_PYTHON` override (`modules/local/adapter_dispatch/main.nf:120,250-251`) and resume env vars (`core/cli.py:56-60`).

## 3. Reproducibility matrix

| Dependency | Declaration / source line | Runtime-observed evidence | Content fingerprint | Verification status | Missing fingerprint | Severity |
|---|---|---|---|---|---|---|
| Parent Nextflow runtime | `nextflow.config:701` `!>=25.04.0`; conflicting `nextflow.config:15` `>=26.04.0`; `conf/base.config:15` | `.nextflow.log:2` `26.10.7`; `.nextflow.log.5:2` `26.10.5`; `software_versions.yml:4` `26.04.6` (older artifact) | none (version string only) | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | executable build/JVM/plugin fingerprint; gate-failure test | HIGH |
| TaxProfiler runtime gate | `subworkflows/local/taxprofiler_request/main.nf:73,93-99,119-125`; `adapters/taxprofiler/executor.py:41,86-147` | child `taxprofiler_provenance.yml:96` `Nextflow: 26.10.5`; tests at `tests/adapters/taxprofiler/test_executor.py:29-52` | none | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | failing-run artifact on 25.04.x | HIGH |
| CI Nextflow matrix | `.github/workflows/ci.yml:71-104` `NXF_VER: ["25.04.0", "latest-everything"]` | no CI artifact in tree | none | UNRESOLVED | pinned CI runtime version + digest | MEDIUM |
| Parent identity Python / wheel | `identity/pyproject.toml:9` `==3.12.4`; `version.py:3`; `workflows/archeaflow.nf:378-389`; `nextflow.config:102-117` | no `3.12.4` value in examined run outputs; `conftest.py:18-25` skips tests off 3.12.4 | `wheel_sha256` in `identity/deploy/install_shared_wheel.py:205-220,255,273-275` (external file, not in repo) | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | wheel digest joined into `software_versions.yml` | HIGH |
| Adapter Python runtime | `../ArcheaFlow_adapter_dev/core/cli.py:22-24`; `core/identity.py:6`; `modules/local/adapter_dispatch/main.nf:120,250-253` | `parent_combined_2M/results_v18/pipeline_info/software_versions.yml:10,12` reports `python: 3.10.18` (module interpreter) | none | UNRESOLVED | actual adapter CLI interpreter version/path in report | HIGH |
| Host module Python (pandas/PyYAML) | `modules/local/canonical_tables/main.nf:161-184`; `merge_qc/main.nf:43-67`; `software_versions/main.nf:25-31` | `results/announcement_test/.../software_versions.yml:32-33` `pandas: 2.3.3, python: 3.10.18` | none | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | pinned host interpreter path + library hashes | MEDIUM |
| Module conda Python pins (3.10/3.11/3.12) | `modules/local/*/environment.yml` (lines in C3) | real outputs show 3.10.2/3.10.18; no evidence of 3.12.4 modules executing | conda env files unhashed | UNRESOLVED | resolved conda lockfile / package build hashes | HIGH |
| Child pipelines (MAG 5.5.0 / FUNCScan 4.0.0 / TaxProfiler 2.0.1) | `configs/external_pipelines.yml:1-11`; executors `DEFAULT_PIPELINE_VERSION` | taxprofiler provenance reports `version: 2.0.1`; `v2.0.1-g5dc1891` | child git short hash observed for TaxProfiler only | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | commit SHA for MAG/FUNCScan; digest in parent request | MEDIUM |
| Child tool versions | adapter `_software_versions` collectors: `adapters/taxprofiler/provenance.py:389-401,469-485`; `funcscan/provenance.py:796-808,1191-1198` | taxprofiler provenance reports `kraken2: 2.1.5`, `bracken: 3.0.1` | none beyond version string | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | not merged into parent `software_versions.yml` | MEDIUM |
| Adapter-emitted `versions.yml` labels | `adapters/mag/mapper.py:163-165`; `funcscan/mapper.py:61`; `taxprofiler/mapper.py:86-88` | values are configured labels (5.5.0/4.0.0/2.0.1) | none | UNRESOLVED | observed child revision in parent report | MEDIUM |
| Helper versions (planner, identity digest, finalize submission, provenance) | `capability_planner/main.nf:47,61-64`; `identity_request_digest/main.nf:25,46-50`; `identity_finalize_submission/main.nf:28,49-53`; `provenance/main.nf:42,61-64` | absent from `software_versions.yml` artifacts | none | UNRESOLVED | emitted but unmixed channels | MEDIUM |
| Reference DB content (dbcan/checkm2/kraken2/busco/eggnog, TaxProfiler pair) | `nextflow.config:322-335,462-486`; `main.nf:44-62`; `bin/fingerprint_database.py:48-103` | `results/announcement_test/canonical/provenance.yml:11-46`; taxprofiler provenance `:36-46` | SHA-256 over filename/size manifest (small-file content hashes ≤8 MiB) | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | release/version field; provider checksum; recomputation at run time | HIGH |
| DB version/release | `docs/DATABASE_SETUP.md:346-356,409-420,545-552` | `db_name: standard8_20260626` only | none | UNRESOLVED | authoritative version/release identifier | HIGH |
| Container images (24 module directives) | `modules/local/*/main.nf` container lines (e.g. `checkm2/main.nf:8-10`, `quast/main.nf:6-14`, `interproscan/main.nf:54-62`) | `software_versions.yml:5` `container_engine: docker` only | none — tag only | UNRESOLVED | image digest / image ID in every report | HIGH |
| Config profile identity (`real`, `docker`, `test`) | `nextflow.config:364-486`; `conf/test.config`; `conf/modules.config:99-120` | `provenance.yml:9-10` command line records profile | none | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | hash of effective resolved config | HIGH |
| Identity received `PLANNED` / `LEGACY` | `workflows/archeaflow.nf:1367-1382` (`--skip_network`); `docs/ADAPTER_INTEGRATION_ARCHITECTURE.md:3` | no network process; stale docs | none | PLANNED / LEGACY respectively | not applicable to executed stages | LOW |
| Sequence identity canonicalisation | `bin/identity/...`; baseline `architecture_evidence_matrix.md` | digests recorded in envelopes | SHA-256 | VERIFIED (baseline scope) | none | NOT_APPLICABLE |

## 4. Findings

### AF-C6-001 — Conflicting Nextflow version declarations — HIGH
- **Evidence:** `nextflow.config:15` vs `:701`; `conf/base.config:15,48-49`; `subworkflows/local/taxprofiler_request/main.nf:73`; `adapters/taxprofiler/executor.py:41`.
- **Classification:** UNRESOLVED.
- **Failure scenario:** Operator reads `README.md:65`/header `>=25.04.0`, launches 25.04.x; parent starts but TaxProfiler dispatch aborts at `main.nf:93-99`, or the child preflight aborts at `executor.py:138-146`. Operator targeting 26.04+ may hit the `errorStrategy` regression documented at `conf/base.config:30-34`.
- **Impact:** Run fails after staging or behaves differently under supported majors; no single reproducible runtime.
- **Proposed remediation:** Choose one manifest floor (recommend `!>=25.10.4` to cover TaxProfiler), align `nextflow.config:15`, `conf/base.config:15`, `README.md:5,65`, `docs/output.md:195`, and CI matrix; document the 26.04 `errorStrategy` caveat in one place.
- **Compatibility:** `25.10.4` satisfies the existing manifest; CI 25.04 stub jobs would need re-baselining; MAG/FUNCScan boundaries unaffected.
- **Tests:** Launch with 25.04.0 and assert clean early failure naming the floor; launch 25.10.4 and 26.10.x and assert identical plan hashes; assert every version-bearing doc/config line matches the manifest.

### AF-C6-002 — CI matrix cannot prove a supported runtime — MEDIUM
- **Evidence:** `.github/workflows/ci.yml:71-104` (`NXF_VER: ["25.04.0", "latest-everything"]`, stub only).
- **Classification:** UNRESOLVED.
- **Failure scenario:** CI is green on 25.04.0 while TaxProfiler path fails in production; `latest-everything` silently changes runtime.
- **Remediation:** Pin explicit versions including the manifest minimum and highest validated release; add a TaxProfiler-gated stub case and a real version-probe assertion.
- **Tests:** Matrix includes exact pinned versions; assert `nextflow -version` equals expected; assert gate error on too-old entry.

### AF-C6-003 — Mutually inconsistent Python pins across parent, adapter, modules, CI — HIGH
- **Evidence:** C3 table; `identity/pyproject.toml:9` vs `.github/workflows/ci.yml:27,48` vs `modules/local/adapter_dispatch/environment.yml:5` vs `modules/local/adapter_dispatch/main.nf:78,303`; `modules/local/provenance/environment.yml:9` vs `main.nf:73`; `modules/local/extract_16s/environment.yml:6` vs `main.nf:5-8`.
- **Classification:** UNRESOLVED.
- **Failure scenario:** A container-profile run uses host `python3` 3.10.18 for canonical tables while identity processes require exactly 3.12.4; a conda-profile run builds a 3.10 adapter env but invokes a 3.12.4 CLI.
- **Impact:** Environment-dependent failures, irreproducible pandas/PyYAML behavior, wheel preflight failures.
- **Remediation:** Publish one runtime matrix document; reconcile `environment.yml` pins with emitted labels; pin host interpreter path explicitly; keep exact `3.12.4` only for identity and make CI test both 3.12.4 and host runtime.
- **Compatibility:** Exact `==3.12.4` is deliberate; do not relax without updating the wheel contract.
- **Tests:** Assert each module's `environment.yml` Python equals its `versions.yml` label and container tag family; run preflight on 3.12.4 and 3.10/3.11 and assert fail-closed.

### AF-C6-004 — Child/adapter version labels are not executable evidence — MEDIUM
- **Evidence:** `adapters/mag/mapper.py:163-165`; `funcscan/mapper.py:61`; `taxprofiler/mapper.py:86-88`; `modules/local/identity_request_digest/main.nf:48`; `identity_finalize_submission/main.nf:51`; `nextflow.config:702`.
- **Classification:** IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED.
- **Failure scenario:** A child pipeline resolves a different commit under the same `-r` label; parent `software_versions.yml` still reports the configured release.
- **Remediation:** Copy child observed versions and git commit into the parent master record; derive `archeaflow_identity` from installed wheel metadata.
- **Tests:** Run with a locally mutated child checkout and assert the report changes; assert wheel label equals installed distribution version.

### AF-C6-005 — Helper/identity `versions.yml` silently dropped — MEDIUM
- **Evidence:** `modules/local/capability_planner/main.nf:47,61-64`; `subworkflows/local/capability_planning/main.nf:137-146`; `modules/local/identity_request_digest/main.nf:25,46-50`; `identity_finalize_submission/main.nf:28,49-53`; `modules/local/provenance/main.nf:42,61-64`; `workflows/archeaflow.nf:596-601`; `main.nf:54-68,79-81`.
- **Classification:** UNRESOLVED.
- **Failure scenario:** A run whose only difference is helper implementation version produces identical `software_versions.yml`.
- **Remediation:** Expose `versions` in `CAPABILITY_PLANNING.emit`, mix digest/finalize/provenance versions into `ch_versions` or emit a separate `helper_versions.yml`.
- **Tests:** Assert every executed process emitting `versions.yml` has a corresponding entry; assert skipped processes absent.

### AF-C6-006 — Container images unpinned by digest — HIGH
- **Evidence:** 24 module directives, e.g. `modules/local/checkm2/main.nf:8-10`, `kraken2/main.nf:8-10`, `dbcan/main.nf:52-54`, `interproscan/main.nf:54-62`, `software_versions/main.nf:31-33`; `docs/usage.md:125-127`.
- **Classification:** UNRESOLVED.
- **Failure scenario:** Upstream retag changes binaries; two runs with identical config and report produce different classifications.
- **Remediation:** Add per-image digest map in `conf/`; resolve directives as `image@sha256:...`; record resolved digest in reports; provide local mirror override.
- **Tests:** Resolve all declared images to manifest digests in CI; assert no bare tag remains; assert report contains digest.

### AF-C6-007 — Container identity absent from run reports and trace — HIGH
- **Evidence:** `bin/collate_versions.py:128-136`; `results/announcement_test/pipeline_info/execution_trace_2026-09-13_01-59-13.txt:1`; `nextflow.config:715-718`.
- **Classification:** UNRESOLVED.
- **Failure scenario:** Cannot reconstruct which image produced a canonical table even when digests are known externally.
- **Remediation:** Enable Nextflow trace container fields and/or write `task.container` into each process's `versions.yml`.
- **Tests:** Two runs with different images but same tags produce different reports; assert trace includes image identifier.

### AF-C6-008 — Database identifiers lack version/release and full checksum — HIGH
- **Evidence:** `bin/fingerprint_database.py:11-18,20-29,45,90-103`; `docs/DATABASE_SETUP.md:346-356,409-420,545-552`; `adapters/taxprofiler/staging.py:40,155-170`; taxprofiler provenance `:36-46`.
- **Classification:** UNRESOLVED.
- **Failure scenario:** Different database releases with identical large-file sizes produce the same fingerprint; results are declared comparable when the taxonomy changed.
- **Remediation:** Add optional `version`/`release`/`source_url`/`provider_sha256` fields to stamp schema and copy them into provenance; keep existing fingerprint for compatibility.
- **Tests:** Craft two stamps with equal fingerprint but different release and assert provenance distinguishes them.

### AF-C6-009 — Fingerprint stamp trusted, never recomputed at run time — HIGH
- **Evidence:** `bin/build_provenance.py:78-120` only reads; `bin/fingerprint_database.py:135-154` writes; `docs/DATABASE_SETUP.md:535-543` describes a `--check` flag that does not exist (`bin/fingerprint_database.py:107-120`).
- **Classification:** UNRESOLVED.
- **Failure scenario:** Database files are replaced in place; stale stamp is copied into a new run; provenance claims false comparability.
- **Remediation:** Add run-time verification mode that recomputes manifest and fails closed on mismatch; make `real` profile opt in; correct docs to match actual CLI.
- **Tests:** Mutate one database file and assert run failure; assert unchanged database reproduces identical fingerprint.

### AF-C6-010 — Documentation drift on fingerprint contract — MEDIUM
- **Evidence:** `docs/DATABASE_SETUP.md:490` ("first 16 characters") vs `bin/build_provenance.py:116` (full digest) and `results/announcement_test/canonical/provenance.yml:15` (64 hex); `:500-511,538` (`--db-dir`, `--check`) vs `bin/fingerprint_database.py:107-120`; `:527-528` (`UNSTAMPED`) vs `bin/build_provenance.py:79-111`.
- **Classification:** LEGACY / UNRESOLVED.
- **Failure scenario:** Operators follow documented commands that fail, or compare 16-char prefixes with full digests.
- **Remediation:** Docs-only correction; add doc-contract test comparing flags/status literals to code.

### AF-C6-011 — Profile name does not identify effective configuration — HIGH
- **Evidence:** `nextflow.config:364-486`; `provenance.yml:9-10`; `conf/modules.config:99-120`; `conf/base.config:45-60`.
- **Classification:** UNRESOLVED.
- **Failure scenario:** Two runs with `-profile real,docker` use different external DB paths or resource caps; command line alone cannot explain differing results.
- **Remediation:** Publish normalized effective-config artifact with resolved params, selected profiles, config file hashes, DB paths/fingerprints, and merged config hash.
- **Tests:** Run with two `HOME` values and assert config fingerprint differs; assert identical hash on repeated runs.

### AF-C6-012 — External host dependencies incompletely declared — MEDIUM
- **Evidence:** Declared set in C9; undeclared `python3` PATH reliance (`provenance/main.nf:63`), `nextflow` PATH (`adapters/*/executor.py`), `git`, container daemon, offline build path (`install_shared_wheel.py:66`), env overrides (`adapter_dispatch/main.nf:120,250-251`; `core/cli.py:56-60`).
- **Classification:** UNRESOLVED.
- **Failure scenario:** Run succeeds on one workstation and fails or silently differs on another with declared versions present but different PATH/daemon/env.
- **Remediation:** Add host-preflight stage recording absolute paths, versions, and relevant env vars into provenance.
- **Tests:** Inject altered PATH/env and assert recorded preflight and/or fail-closed behavior.

### AF-C6-013 — `pipeline_version: 0.1.0-dev` is a label, not a content identity — MEDIUM
- **Evidence:** `nextflow.config:702`; `main.nf:56`; `bin/collate_versions.py:128-136`; baseline `architecture_audit_report.md:49-57`.
- **Classification:** UNRESOLVED.
- **Failure scenario:** Two runs using different uncommitted source snapshots report the same pipeline version.
- **Remediation:** Record source-tree digest alongside manifest version; publish in both provenance artifacts.
- **Tests:** Modify a `.nf` file and assert source digest changes while label stays.

### AF-C6-014 — LEGACY / PLANNED items excluded from reproducibility claims — LOW
- **Evidence:** `--skip_network` at `workflows/archeaflow.nf:1367-1382`; stale `docs/ADAPTER_INTEGRATION_ARCHITECTURE.md:3`; baseline `architecture_risks_and_open_questions.md:20,23`.
- **Classification:** PLANNED / LEGACY.
- **Failure scenario:** Reader assumes `--skip_network false` adds a reproducible analysis stage or trusts stale architecture docs.
- **Remediation:** Mark explicitly as PLANNED/LEGACY in user-facing docs; no implementation change required for Workstream C.

## 5. Cross-reference to immutable baseline

- R01 → AF-C6-013 (uncommitted tree weakens version label).
- R03 → AF-C6-001, AF-C6-002.
- R04 → AF-C6-006, AF-C6-007, AF-C6-008, AF-C6-009, AF-C6-011.
- R10 → AF-C6-003, AF-C6-012.
- R13 → AF-C6-005.
- R12 → AF-C6-014.

## 6. Assurance limitations

No tool, workflow, test, container, or database was executed or downloaded; no container content was inspected. Pre-existing logs and result artifacts were used as runtime-observed evidence only. Findings marked IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED rely on source/tests/handoff records and existing outputs, not on reproduction in this audit. All line numbers reflect the current authoritative working trees and may drift after edits.
