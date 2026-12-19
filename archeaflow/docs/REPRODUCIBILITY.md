# Reproducibility: immutable resource identity and validation (Stage 7C.2)

This document describes the machine-readable resource identity contract and
the Stage 7C.2 immutable-validation layer. It records **what the pipeline is
declared to use, what was actually resolved, and how far validation can honestly
go**.

- Contract: [`conf/resource_identity.yml`](../conf/resource_identity.yml)
- Container lock: [`conf/container_pins.yml`](../conf/container_pins.yml)
- Container resolver: [`bin/pin_container_images.py`](../bin/pin_container_images.py)
- Database manifest validator: [`bin/database_manifest.py`](../bin/database_manifest.py)
- Reproducibility preflight: [`bin/reproducibility_preflight.py`](../bin/reproducibility_preflight.py)
- External database trust file: [`conf/database_trust.yml`](../conf/database_trust.yml)
- Tests: [`tests/reproducibility/test_resource_contract.py`](../tests/reproducibility/test_resource_contract.py),
  [`tests/reproducibility/test_immutable_resources.py`](../tests/reproducibility/test_immutable_resources.py),
  [`tests/reproducibility/test_reproducibility_preflight_wiring.py`](../tests/reproducibility/test_reproducibility_preflight_wiring.py),
  [`tests/bin/test_database_manifest.py`](../tests/bin/test_database_manifest.py),
  [`tests/bin/test_reproducibility_preflight.py`](../tests/bin/test_reproducibility_preflight.py)
- Scope: parent container identities are pinned; child nf-core images remain
  inventory-only. Stage 7C.2-C runs one parent preflight before any child
  pipeline starts: required directory databases must pass deep authenticated
  manifest verification and the container lock must pass an offline host gate.
  The default trust file is **empty**, so a real adapter run fails closed until
  an operator enrolls each required database. Stage 7C.3 (run-level provenance)
  and 7C.4 (reproducibility verification) are **not** implemented here.

The only live operation used to produce the 7C.2 lock was registry manifest
resolution (`docker buildx imagetools inspect`) for the 20 unique parent
images. No image layers were pulled, no database was downloaded, no database
content was hashed to produce this contract, and no production pipeline run was
performed. Unknown values remain `UNKNOWN`, `RELEASE_UNKNOWN`,
`SOURCE_UNVERIFIED` or `CHECKSUM_UNAVAILABLE`; they are never filled in by
inference.

## What the contract covers

| Area | Count | Notes |
|---|---|---|
| Parent container declarations | 24 | 20 unique Docker references (`python:3.10` ×3, `mash` ×3) |
| Child pipelines | 3 | nf-core/mag 5.5.0, nf-core/taxprofiler 2.0.1, nf-core/funcscan 4.0.0 |
| Child module/container declarations | 204 | mag 94, taxprofiler 61, funcscan 49 |
| Child engine-specific image references | 406 | mag 188, taxprofiler 122, funcscan 96 |
| Sum of per-pipeline unique child references | 247 | mag 120, taxprofiler 74, funcscan 53; sum of each pipeline's unique set, **not** globally deduplicated |
| Global cross-pipeline unique child reference strings | 219 | deduplicated across all three pipelines; 28 references are shared |
| Configured database/model resources | 17 | 7 core + 2 MAG + 6 FUNCScan + 2 TaxProfiler |

The child counts are taken from the module `container` directives at the exact
observed commits. A declaration is one module-level `container` directive; most
declarations carry both a Singularity and a Docker reference, so the 204
declarations expand to 406 engine-specific references.

| Pipeline | Release tag | Observed commit | Declarations | Engine-specific references | Per-pipeline unique references |
|---|---|---|---|---|---|
| nf-core/funcscan | `4.0.0` | `aee3dc965eb0c77267435544dda30da858763913` | 49 | 96 | 53 |
| nf-core/mag | `5.5.0` | `56abab5b023ce953c9c43fe21090d156ad0e18af` | 94 | 188 | 120 |
| nf-core/taxprofiler | `2.0.1` | `5dc1891d165fe450fb25c92a3d574bee4192c84a` | 61 | 122 | 74 |

The 247 figure is the sum of the three per-pipeline unique counts
(53 + 120 + 74). It is **not** a global cross-pipeline unique count.
Deduplicating reference strings across all three pipelines yields 219; 28
references are shared between pipelines.

A release tag is a **named Git tag**, not an image digest or a content hash.
`release_is_immutable` is `false` for every child pipeline. The contract records
the release tag and the observed commit separately; it does not call the tag
immutable and does not substitute the commit for image identity.

## Immutable parent container identities

Stage 7C.2 resolves all 24 ArcheaFlow-owned parent `container` declarations
(20 unique images) to registry manifest digests:

| Property | Value |
|---|---|
| Declarations | 24 |
| Unique parent images | 20 |
| Digests verified | 20 |
| Resolution method | `docker buildx imagetools inspect` |
| Verification | `sha256(raw_manifest_bytes) == registry_digest` |
| Layers pulled | 0 |
| Lock | `conf/container_pins.yml` |
| Lock schema | Version 2; single-platform manifest model |
| Recorded platform | `linux/amd64` for all 20 pins |
| Drift check | `python3 bin/pin_container_images.py --check --engine <docker\|singularity\|apptainer>` |
| Host gate | `python3 bin/pin_container_images.py --check-host --engine <docker\|singularity\|apptainer>` |

Each directive now uses an engine-appropriate immutable form:

- Docker: `repository@sha256:<digest>`
- Singularity: `docker://repository@sha256:<digest>`
- Apptainer: `docker://repository@sha256:<digest>`

The Singularity and Apptainer branches select the same pinned digest. The
selection condition is now:

```groovy
(workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer')
    && !task.ext.singularity_pull_docker_container
```

This closes `GAP-PARENT-APPTAINER-CONDITIONAL`: Apptainer no longer falls
through to the Docker branch.

The digest is an immutable **manifest** identity. `resolved_image_id` remains
`UNKNOWN` because layers were not pulled and the runtime image config ID was
not observed. The original mutable tag is retained as
`original_tag_reference` for provenance, not used by the directive.

Child nf-core images are **inventory-only, not pinned**. Their declarations
belong to external child pipelines; 7C.2 does not rewrite child module
directives. The child pipelines themselves remain identified by the observed
Git commit, and `GAP-NO-IMAGE-DIGESTS` remains partially open for that reason.

### Platform model

Each pin is a **single-platform image manifest digest**, not a multi-arch index
digest. An index lets the engine choose a variant; a manifest names one
configuration and layer set. Because the choice is single-platform, the lock
records the execution platform explicitly:

```yaml
platform:
  os: linux
  architecture: amd64
  variant: null
platform_source: REGISTRY_CONFIG_VIA_IMAGETOOLS
```

All 20 pins are `linux/amd64`. Platform evidence is honest about provenance:
19 pins were read from local `docker image inspect` configs whose `RepoDigests`
matched the locked digest, and `gtdbtk` was read from a read-only registry
config blob for the locked manifest digest. No layers were pulled.

The offline host gate must be told which engine Nextflow will use, and it reads
that engine's platform:

```bash
python3 bin/pin_container_images.py --check-host --engine docker
python3 bin/pin_container_images.py --check-host --engine singularity
python3 bin/pin_container_images.py --check-host --engine apptainer
```

| Selected engine | Platform source |
|---|---|
| `docker` | Docker Engine server `Os`/`Arch` |
| `singularity` | execution host `Os`/`Arch` |
| `apptainer` | execution host `Os`/`Arch` |

The engine is required; an unspecified engine fails closed rather than guessing.
Docker is not selected merely because a daemon is reachable, and Docker metadata
is never consulted for Singularity/Apptainer. If Docker is selected and the
daemon is unavailable or unresponsive, the check fails with an actionable
message instead of substituting the local host platform. Architecture aliases
(`x86_64` → `amd64`, `aarch64` → `arm64`) are normalised before comparison.

A submit-host check proves only the platform of the host where it runs. It
cannot prove the architecture of heterogeneous remote compute nodes. Run the
same check on those nodes, or constrain execution to a homogeneous platform.

### Lock hardening and drift validation

`python3 bin/pin_container_images.py --check --engine <docker|singularity|apptainer>`
re-resolves every original tag and compares the full identity, not only the
digest. It also applies the same engine-aware host gate. A registry-only drift
check still requires the engine argument, because the command also asserts that
the lock is usable on the selected engine.

| Field | Compared on drift check |
|---|---|
| `resolved_digest` | yes |
| `media_type` | yes |
| `digest_kind` | yes |
| `platform` (`os`/`architecture`/`variant`) | yes |
| `pinned_docker`, `pinned_singularity` | yes |

The lock is also hardened offline:

- media types are allowlisted to Docker v2 and OCI image manifests; a
  multi-arch index is rejected because it does not fit the single-platform
  model;
- duplicate pin references and duplicate digests are rejected;
- the original mutable tag is required provenance, so a pinned reference cannot
  silently be "checked" against itself;
- a missing binary or a resolver timeout becomes a clear `ResolveError`, not a
  traceback;
- the lock is written through a temporary file and atomically replaced.

### Apptainer container options

The `INTERPROSCAN` module's `container` directive already selected the
Singularity/Apptainer branch. Its `containerOptions` in `conf/modules.config`
did not: an Apptainer run fell through to Docker-style `-v … --entrypoint ""`.
The ternary now includes `apptainer` and uses `--bind` for both
Singularity-derived engines. The module preflight text also names Apptainer.
This closes `GAP-INTERPROSCAN-APPTAINER-CONTAINEROPTIONS`.

The remaining limitation is explicit: the lock provides only `linux/amd64`. A
non-matching host is rejected rather than emulated, but no other architecture
is available until the lock is regenerated for it (`GAP-CONTAINER-PLATFORM-SINGLE-ARCH`).

## Cached database-manifest validation

`bin/database_manifest.py` separates two different claims: **a metadata cache
hit** and **content-integrity verification**. They are never conflated.

| Mode | Cost | What it establishes |
|---|---|---|
| `record` | Reads content once (small files by default; all with `--deep`) | A baseline manifest; prints the SHA-256 of the manifest bytes |
| `verify` (default) | Stat only (`size`, `mtime_ns`, inode, mode) | `METADATA_UNCHANGED_CONTENT_NOT_READ` — a cache hit, **not** integrity |
| `verify` changed path | Re-hashes only files whose metadata changed | Whether a changed small file still matches the recorded digest |
| `verify --deep` | Reads and hashes **every** in-scope file | Content comparison against the recorded digests |

The manifest is cached outside the database directory under
`~/.cache/archeaflow/database_manifests/` by default. Standalone validation is
operator-invoked. Stage 7C.2-C additionally runs a **deep authenticated**
verification of each required parent directory database once per run, before
any child dispatch (see below); it never runs on every task and never writes a
baseline.

### Status vocabulary

| Status | Meaning |
|---|---|
| `CONTENT_VERIFIED` | Every in-scope file was read now and matched an authenticated baseline digest. |
| `METADATA_UNCHANGED_CONTENT_NOT_READ` | Metadata matches the baseline; content was **not** read. A cache hit. |
| `CONTENT_HASHED_NO_BASELINE` | Content was read and hashed, but no prior trusted digest existed for some file. |
| `METADATA_CHANGED_CONTENT_MATCHED` | Metadata changed, content was reread and matched the recorded digest. |
| `CONTENT_MATCHES_UNAUTHENTICATED_BASELINE` | `--deep` read every file and matched the manifest, but the manifest itself was not authenticated. |
| `MISMATCH` | Content mismatch, added/removed file or directory, forged manifest, or failed authentication. |
| `UNREADABLE_OR_INCOMPLETE` | A file could not be read, changed during the scan, or the tree contains unsupported entries. |
| `INVALID_MANIFEST` | Schema, algorithm, threshold, path binding, path safety, or top-level fingerprint is invalid. |
| `NO_MANIFEST` | No manifest exists at the selected path. |

The earlier labels `UNCHANGED_FAST_PATH`, `UNCHANGED_REHASHED`,
`CONTENT_VERIFIED_NO_BASELINE`, `CHANGED` and `UNVERIFIED_LARGE_CHANGE` remain
as backward-compatible aliases for the statuses above.

### Trusted baseline

A manifest describes its own expected checksums and can be edited together
with the database. Pass `--expected-manifest-sha256 <digest>` (from a trust
location outside the database and manifest) to `verify`. The tool hashes the
exact manifest bytes and compares them **before** trusting any per-file
checksum. Without that external digest the manifest is `UNAUTHENTICATED`, and
`CONTENT_VERIFIED` is impossible: the best outcome is
`CONTENT_MATCHES_UNAUTHENTICATED_BASELINE`. `record` prints `manifest_sha256`
so an operator can store it in an independently protected installation or
release record. No key or signature scheme is invented.

### Deep and shallow baselines

`verify --deep` enumerates every in-scope file, reads and hashes it regardless
of size or timestamp, and re-stats the descriptor after the read. `--update` is
the only operation that refreshes a baseline; ordinary verification never
writes. A mismatch is never silently rewritten.

A shallow recording omits hashes for large files. A later `--deep` run can hash
those files, but it cannot prove they are unchanged since the shallow record.
That result is `CONTENT_HASHED_NO_BASELINE`. A full-content baseline is
established only by `record --deep` (or an explicit successful `--update`).

### Filesystem scope and concurrency

- Regular files are in scope, **including hidden files**, except
  `.archeaflow_fingerprint.json`, the manifest file itself, and any file passed
  as the manifest destination.
- Directories are recorded by relative path, so an added or removed empty
  directory is a `MISMATCH`.
- Symlinks, FIFOs, sockets and device nodes are **unsupported**: `record`
  rejects them and `verify` reports `UNREADABLE_OR_INCOMPLETE`. Symlinks are
  never followed to an external path.
- File permission bits are recorded and compared; hard-linked paths are treated
  as independent entries.
- Re-stat checks reduce race risk but do not defeat an adversary who can write
  to the database during verification. Use a validated read-only snapshot or a
  read-only database installation when that threat matters.

### Exit codes

| Code | Meaning |
|---|---|
| `0` | Verification succeeded in non-integrity mode (including a metadata cache hit and an unauthenticated match). |
| `1` | Mismatch, invalid manifest, unreadable/incomplete scan, or `--require-integrity` without `CONTENT_VERIFIED`. |
| `2` | No manifest found. |

`--require-integrity` succeeds only for `CONTENT_VERIFIED` against an
`AUTHENTICATED` manifest.

## Stage 7C.2-C: parent reproducibility preflight

`REPRODUCIBILITY_PREFLIGHT` is a single parent-side process. It runs once when
adapters are enabled and must finish before **any** child pipeline starts.

### Execution point and child gating

The process is instantiated in
[`workflows/archeaflow.nf`](../workflows/archeaflow.nf) after the parent decides
which databases its enabled stages require. Its receipt is a value channel:

```groovy
ch_reproducibility_preflight_value = REPRODUCIBILITY_PREFLIGHT.out.report.first()
```

Both dispatch seams consume that receipt through their request channels:

```groovy
ch_requests_gated = ch_requests_with_identity
    .map { request -> [request] }
    .combine(ch_reproducibility_preflight_value)
    .map { wrapped_request, preflight -> wrapped_request }

ch_mag_funcscan_requests_gated = ch_mag_funcscan_requests
    .map { request -> [request] }
    .combine(ch_reproducibility_preflight_value)
    .map { wrapped_request, preflight -> wrapped_request }
```

`ADAPTER_INTEGRATION` and `ADAPTER_INTEGRATION_MAG` receive only those gated
channels. This is a real channel dependency, not declaration order. The child
subprocess (`python3 -m core.cli run`) lives inside `ADAPTER_DISPATCH`; if the
preflight fails, no receipt is emitted, no dispatch task is scheduled, and
`nf-core/mag`, `nf-core/taxprofiler` and `nf-core/funcscan` cannot start.

### What is verified

| Check | Requirement |
|---|---|
| Required databases | Only directory databases used by enabled parent stages: QC `checkm2_db`, `kraken2_db`, `busco_lineage`, optional `gtdbtk_db`; annotation `dbcan_db`, `eggnog_db`, `interproscan_db` subject to their skip flags. A resource is not added merely because it exists on disk. |
| Baseline depth | The enrolled manifest must have been recorded with `record --deep`, and every file entry must carry a content digest. |
| Authentication | The trust file must supply `manifest_sha256` for the exact manifest bytes. The result must be `CONTENT_VERIFIED` with `manifest_authenticated: AUTHENTICATED`. |
| Anchor location | The trust file and the manifest must both resolve outside the database tree. An anchor stored inside the tree it authenticates is rejected. |
| Path binding | The manifest's recorded absolute path must match the database path this run uses (relocation is not silently accepted). |
| Container lock | `validate_lock()` must report no structural problems: schema version 2, `SINGLE_PLATFORM_MANIFEST_DIGEST`, unique pins/digests, media-type allowlist, declared platforms and provenance. |
| Host platform | `detect_host_platform()` reads the platform of the engine Nextflow actually uses (`workflow.containerEngine`): Docker Engine server `Os`/`Arch` for Docker, host uname for Singularity/Apptainer. `check_host_compatibility()` must accept every pin. |
| Registry access | None. Ordinary startup never re-resolves tags. |

The report is written atomically to
`pipeline_info/reproducibility_preflight.json` **only** after every check
passes. On failure no report is left behind, including any stale report from a
previous attempt in the same working directory. A `-stub-run` writes a receipt
with `status: STUB` and `verification: NOT_PERFORMED`; it never claims that an
unperformed check passed.

### Trust anchors and operator enrollment

The R18 fingerprints in `conf/resource_identity.yml` remain historical
observations (`value_semantics: OBSERVED_R18_CONTENT_NOT_EXPECTED`). They are
**not** accepted as baselines. The preflight never records a manifest, never
updates an expected digest, and never writes into a database tree.

The default [`conf/database_trust.yml`](../conf/database_trust.yml) is
intentionally empty. A required database without an entry fails closed. To
enroll a database version:

```bash
python3 bin/database_manifest.py record \
  --path /absolute/path/to/database \
  --deep \
  --output /secure/archeaflow/trust/<resource>.manifest.json
```

Copy the emitted `manifest_sha256` into an entry under `trust_anchors` in a
trust file stored outside the database tree (override the default with
`--database_trust_manifest`):

```yaml
trust_anchors:
  archeaflow.database.core.checkm2:
    manifest_path: /secure/archeaflow/trust/checkm2.manifest.json
    manifest_sha256: sha256:<64 lowercase hex characters>
    database_path: /absolute/path/to/database
    established_by: operator-name
    established_on: 'YYYY-MM-DD'
```

Do **not** edit the expected digest to make a failing verification pass.
Re-enroll deliberately, record why, and keep the previous manifest for audit.
Deleting or rewriting both the database and the manifest is exactly what the
external digest is designed to detect.

### Four different container claims

These are deliberately separate and must not be collapsed into one "verified"
label:

| Claim | How it is established | Stage 7C.2-C |
|---|---|---|
| Offline lock consistency | `validate_lock()` over `conf/container_pins.yml` and the contract | Checked every preflight |
| Registry tag drift | `pin_container_images.py --check --engine ...` re-resolves tags | **Not** run at startup; operator-invoked |
| Host-platform compatibility | Engine-aware `detect_host_platform()` + `check_host_compatibility()` | Checked every preflight on the submit host |
| Runtime image identity | Which bytes the engine actually executes | **Not proven** by a manifest digest |

A pinned manifest digest proves registry identity, not local cache identity. A
submit-host check cannot certify heterogeneous remote workers; the same gate
must run on those nodes. The report records
`registry_tag_drift_checked: false`, `runtime_image_identity_proven: false` and
`submit_host_only: true` for exactly this reason.

### Limits

- Only directory databases are supported by deep manifest verification. File
  databases and databases owned inside child pipelines (for example MAG's
  `.dmnd` file parameter and child auto-downloaded models) are not covered by
  this parent gate.
- Child-pipeline image declarations remain inventory-only; this preflight
  gates their start, not their internal resource identity.
- Verification reads the whole tree. Large databases make the preflight as
  expensive as a full content read; that cost is the point of strict mode.
- A process that can rewrite the database, manifest and trust file together is
  out of scope; the external trust location is what raises the bar.

## Evidence origins and confidence

Every entry carries an `evidence_origin` and every evidence record carries a
`confidence`:

| Origin | Meaning |
|---|---|
| `declared_config` | A value literally present in repository configuration or a child checkout at the observed commit. |
| `observed_task_execution` | A value recovered from a concrete run's task/work artifacts (for example `.command.run` image lines or an adapter result). |
| `historical_run_provenance` | A value recorded by an earlier run's provenance artifact. It describes that run, not a fresh verification. |
| `inferred` | A conclusion that is plausible but not directly evidenced. Used sparingly and never as a verified identity. |
| `unknown` | No artifact supplies the value. |

Two historical evidence sets are deliberately kept separate:

- **R18 parent run** (`da3c1664-b097-46b2-8f05-6f70ff7c96de`), including its
  database fingerprint record.
- **TaxProfiler V3 standalone run** (`taxprofiler-real-2m-guerrero`), which is
  the only run in this audit that recorded concrete child task images.

`evidence_sources.taxprofiler_v3_standalone_run.parent_r18_linked` is `false`.
The V3 image evidence is not combined with R18 parent provenance because the
session/run linkage between them is not verified. The R18 Kraken2 fingerprint is
recorded as parent-run evidence only; it is **not** asserted as the V3 database
fingerprint.

## Container identity

### Parent images

All 24 parent declarations now carry an `@sha256:` digest resolved from the
registry, and the original tag is retained only as provenance:

- `reference_type: content_digest`
- `resolved_digest: sha256:<verified manifest digest>`
- `resolved_image_id: UNKNOWN` (layers were not pulled)
- `validation_status: DIGEST_VERIFIED`
- `engine_compatibility.apptainer: PINNED`

The parent declarations select the Singularity/Apptainer branch for both
engines:

```groovy
(workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer')
    && !task.ext.singularity_pull_docker_container
```

Therefore an **Apptainer** run no longer falls through to the Docker branch.
`GAP-PARENT-APPTAINER-CONDITIONAL` is marked `RESOLVED_IN_7C2`. The tests
re-read the live module directives and assert the condition and the pinned
reference are present.

### Child images

Child modules mostly declare two branches:

1. a Singularity/Apptainer reference (often a Galaxy depot archive or a Seqera
   `sha256` blob URL), and
2. a Docker reference (Quay, BioContainers, Wave or `nf-core/...`).

A few declarations have a single engine-agnostic reference. The contract
records the branch references verbatim plus the engines implied by the
condition. All references are `UNPINNED` unless a digest is genuinely resolved
and verified, which is not the case here.

Some Singularity branches are content-addressed Seqera blob URLs containing a
`sha256` path component. Those are recorded as `sha256_blob_url`, but
`sha256_blob_urls_verified` is `false`: the URL was read from configuration, not
fetched and checked. A blob URL is not a verified image digest in this contract.

## Override inventory

Discovered override sources are listed in `override_inventory`:

- **Parent:** none. No `container = ...` override was found in `nextflow.config`,
  `conf/modules.config`, local modules or workflows. Every parent entry records
  `override_mechanism: NONE_DECLARED`.
- **TaxProfiler V3:** the standalone run passed a run-local config
  (`taxprofiler_local_resources.config`) that replaced the container for
  `BRACKEN_BRACKEN` and `BRACKEN_COMBINEBRACKENOUTPUTS` with
  `quay.io/biocontainers/bracken:3.1--h9948957_0`. The override is listed with
  its source, processes and image, and its evidence origin is
  `observed_task_execution`.

Override mechanisms in general are not treated as identity. A run-local
container override changes what executed without changing the declared
inventory, which is exactly why the override is recorded separately.

## Database and model identity

The 17 resources and their `resource_kind`:

| Config parameter | Kind | Consumer | Acquisition |
|---|---|---|---|
| `checkm2_db` | `directory_database` | `CHECKM2` | tool-native |
| `gtdbtk_db` | `directory_database` | `GTDBTK` | user-managed |
| `kraken2_db` | `directory_database` | `KRAKEN2` | tool-native |
| `dbcan_db` | `directory_database` | `DBCAN` | tool-native |
| `eggnog_db` | `directory_database` | `EGGNOGMAPPER` | tool-native |
| `interproscan_db` | `directory_database` | `INTERPROSCAN` | user-managed |
| `busco_lineage` | `directory_database` | `BUSCO` | tool-native |
| `mag_checkm2_db` | `file_database` | nf-core/mag CheckM2 | user-managed |
| `mag_busco_db` | `directory_database` | nf-core/mag BUSCO | user-managed |
| `funcscan_amp_hmmsearch_models` | `model_directory` | FUNCScan hmmsearch | user-managed |
| `funcscan_amp_ampcombi_db_id` | `model_identifier` | FUNCScan AMPcombi2 | in-container |
| `funcscan_arg_fargene_hmmmodel` | `in_container_model` | FUNCScan FARGENE | in-container |
| `funcscan_arg_deeparg_db` | `directory_database` | FUNCScan DeepARG | conditional |
| `funcscan_bgc_hmmsearch_models` | `model_directory` | FUNCScan hmmsearch | user-managed |
| `funcscan_bgc_antismash_db` | `directory_database` | FUNCScan antiSMASH | user-managed |
| `taxprofiler_kraken2_db` | `directory_database` | TaxProfiler Kraken2 | user-managed |
| `taxprofiler_bracken_db` | `directory_database` | TaxProfiler Bracken | user-managed |

Resource-specific distinctions that the contract preserves:

- **MAG CheckM2 is a file, not a directory.** `mag_checkm2_db` points at
  `uniref100.KO.1.dmnd`; the core `checkm2_db` points at the database directory.
  They are recorded separately. Same-content-family is plausible but not
  verified byte-equal.
- **MAG BUSCO lineage is an attribute.** `mag_busco_db_lineage` is not a
  separate resource; it is recorded under `mag_busco_db`.
- **AMPcombi2 and FARGENE identifiers are not local directory databases.**
  `DRAMP` and the FARGENE model-set string select bundled/named models. They are
  `model_identifier` and `in_container_model`, not `directory_database`.
- **DeepARG is carried through `additional_args`.** The parent parameter
  `funcscan_arg_deeparg_db` is passed via `--arg_deeparg_db`. When it is
  supplied, the child uses that path directly and requires it to exist
  (user-managed; no download). When it is unset, `DEEPARG_DOWNLOADDATA`
  downloads the database (child-auto-download). R18 ran with the parameter
  unset, so its observed acquisition mode was child-auto-download; that is a
  historical observation, not the resource-wide configuration behavior. No
  release, checksum or fingerprint was recorded.
- **TaxProfiler Kraken2 and Bracken share one directory.** They are distinct
  config parameters and consumers, but the parent rejects a Bracken path that
  differs from the Kraken2 path. `standard8_20260626` is a human label, not an
  upstream release.

### Releases and checksums

Database releases are separate from tool versions. A tool pin such as
CheckM2 1.1.0, dbCAN 5.1.2, eggNOG-mapper 2.1.12 or GTDB-Tk 2.7.2 is **not** a
database release, and `release.is_tool_version` is `false` everywhere. Most
resources record `release.value: RELEASE_UNKNOWN`.

No provider checksum is established for any resource:
`provider_checksum.status` is `CHECKSUM_UNAVAILABLE` and the value is null. No
provider checksum, release or full-content database checksum was established in
either 7C.1 or 7C.2. All 17 entries retain the 7C.1 verification block:

```yaml
verification:
  status: UNVERIFIED
  structural_markers_revalidated_in_7c1: false
  fingerprint_recomputed_in_7c1: false
  provider_checksum_verified: false
  release_verified: false
  image_digest_verified: false
```

### Fingerprints are not full checksums

The existing `.archeaflow_fingerprint.json` mechanism is unchanged. Its
semantics matter:

- it hashes a **sorted filename + size manifest** of the database directory;
- it hashes file **content** only for files at or below 8 MiB;
- larger files (DIAMOND/HMM databases and similar) contribute name and size
  only;
- it is a comparability fingerprint, not a full-content checksum and not a
  provider checksum.

Consequently, a recorded fingerprint means "the same file/size manifest was
observed", not "the database bytes were verified". The contract records
`full_content_checksum: false` for every fingerprint and
`recomputed_in_7c1: false` even when a historical value exists.

Stage 7C.2 does not change those observations. It adds a separate operational
check. The default `verify` path reads no file content (a metadata cache hit);
`--deep` reads every in-scope file and compares full-content SHA-256. Neither
mode turns a historical R18 fingerprint into a provider-published checksum, and
the two mechanisms are not interchangeable.

The fingerprint algorithm itself is unchanged and remains byte-compatible with
`fingerprint_database.py` for trees without hidden files. Because the manifest
now includes hidden files, a database containing hidden files produces a
different fingerprint string from the legacy tool; historical R18 values are
untouched.

Five core resources have an R18 fingerprint recorded in
`canonical/provenance.yml`: `checkm2_db`, `kraken2_db`, `dbcan_db`,
`eggnog_db` and `busco_lineage`. Twelve resources have no fingerprint. The
TaxProfiler V3 run recorded none.

## Source identity

The 7C.1 commit is `4141dc708008e5ced3fc7f5aab1732eecdc0cb0b`; the 7C.2 working
tree is dirty while these changes are under review. This matters:

- Git HEAD identifies committed source only.
- It does **not** identify the dirty working tree that may have produced a run.
- The effective resolved config and a source snapshot hash are **not recorded**.
- `source_identity.execution_source_snapshot_hash` is `NOT_IMPLEMENTED`.

Source hashing and effective-config capture are deferred to Stage 7C.3. The
contract notes the gap; it does not implement hashing.

## Known gaps

| Gap | Status | Summary | Target stage |
|---|---|---|---|
| `GAP-PARENT-APPTAINER-CONDITIONAL` | **Resolved in 7C.2** | All 24 parent modules now treat Singularity and Apptainer as the same branch. | 7C.2 |
| `GAP-INTERPROSCAN-APPTAINER-CONTAINEROPTIONS` | **Resolved in 7C.2-B** | INTERPROSCAN `containerOptions` uses `--bind` for Singularity and Apptainer instead of Docker-style `-v/--entrypoint`; preflight text names Apptainer. | 7C.2-B |
| `GAP-CONTAINER-PLATFORM-SINGLE-ARCH` | Documented and gated | All 20 pins are single-platform `linux/amd64`; platform is recorded per pin and engine-aware `--check-host` rejects a non-matching host. No other architecture is provided. | Future |
| `GAP-NO-IMAGE-DIGESTS` | Partial (parent only) | All 20 unique parent images are digest-pinned; child nf-core images remain unpinned tags. | 7C.3 |
| `GAP-CHILD-RELEASE-TAG-NOT-IMMUTABLE` | Open | Child source is pinned at the observed Git commit, but nf-core release tags are not image identities. | 7C.3 |
| `GAP-CHILD-INVENTORY-NOT-IN-RUN-PROVENANCE` | Open | R18 child runs did not record per-task images. | 7C.3 |
| `GAP-DB-NO-PROVIDER-CHECKSUM` | Open | No provider checksum is established; local manifest validation cannot invent one. | 7C.3 |
| `GAP-FINGERPRINT-NOT-FULL-CHECKSUM` | **Mitigated for enabled parent databases** | `REPRODUCIBILITY_PREFLIGHT` requires a `--deep` manifest for every required parent directory database. Historical fingerprints remain observations. | 7C.2-C |
| `GAP-DATABASE-TRUST-UNENROLLED` | Open, fail-closed | `conf/database_trust.yml` is empty by default. Real adapter runs stop at preflight until an operator enrolls each required database with `record --deep` and an external digest. | Operator |
| `GAP-PREFLIGHT-SUBMIT-HOST-ONLY` | Accepted limitation | The container host gate reads the submit host's engine platform. It cannot certify heterogeneous remote compute nodes; run the same gate there. | Future |
| `GAP-RUNTIME-IMAGE-IDENTITY-NOT-PROVEN` | Accepted limitation | The lock proves registry manifest identity, not which bytes an engine has cached or executes. | Future |
| `GAP-CHILD-DB-NOT-PREFLIGHTED` | Accepted limitation | Child-pipeline-internal databases and file databases (for example MAG's `.dmnd` parameter) are outside the parent directory-database preflight. | Future |
| `GAP-SOURCE-SNAPSHOT-DIRTY` | Open | Git HEAD does not identify the dirty execution source. | 7C.3 |
| `GAP-EFFECTIVE-CONFIG-NOT-RECORDED` | Open | Effective resolved config is not recorded per run. | 7C.3 |
| `GAP-RUN-LINKAGE-V3-VS-R18` | Open | V3 image evidence is not linked to R18 parent provenance. | 7C.3 |
| `GAP-INTERPROSCAN-DB-UNVERIFIED` | Open | InterProScan member-database layout is unverified; a prepared tree can now be recorded and revalidated. | 7C.3 |
| `GAP-TAXPROFILER-DB-LABEL-NOT-RELEASE` | Accepted limitation | `standard8_20260626` is a human label, not a release. | 7C.3 |
| `GAP-DEEPARG-AUTO-DOWNLOAD` | Open | DeepARG may download its database with no release/checksum record; the conditional acquisition model is recorded. | 7C.3 |

## Running the tests

```bash
pytest tests/reproducibility/test_resource_contract.py \
       tests/reproducibility/test_immutable_resources.py \
       tests/reproducibility/test_reproducibility_preflight_wiring.py \
       tests/bin/test_database_manifest.py \
       tests/bin/test_reproducibility_preflight.py -q
```

The tests are offline and deterministic. They verify, among other things:

- all 24 parent declarations and 20 unique parent images are represented, and
  every live directive uses the locked digest;
- every parent declaration selects the Singularity/Apptainer branch for both
  engines and no longer tests only `singularity`;
- every pin records a single platform, the lock declares its allowlist and
  supported platform, and the engine-aware `--check-host` reads Docker's server
  platform for Docker and the execution host platform for Singularity/Apptainer;
- Docker is not selected merely because a daemon is reachable, an unavailable
  Docker Engine fails closed, an unspecified engine fails closed, and
  Singularity/Apptainer never substitute Docker metadata;
- registry drift detection compares digest, media type, digest kind, platform
  and engine reference forms, and reports tag deletion and resolver errors;
- the lock rejects duplicate pins/digests, disallowed media types, index
  digests, missing platform metadata and missing original-tag provenance;
- the lock is written atomically without leaving a temporary file;
- the INTERPROSCAN `containerOptions` ternary selects `--bind` for both
  Singularity and Apptainer;
- all three child workflows declare a release, observed commit and complete
  container inventory status, with declaration counts 94/61/49;
- child image references remain unpinned and are not falsely called immutable;
- all 17 database/model references are represented with a valid kind;
- no unknown digest, release or checksum is marked verified;
- fingerprints are not described as full checksums;
- the database-manifest default path reports a metadata cache hit (not
  integrity), `--deep` reads every in-scope file, restored-mtime mutation is
  caught by `--deep`, and an external manifest digest defeats a
  database+manifest rewrite;
- changed, added and removed files and directories are reported;
- the manifest fingerprint remains compatible with the legacy algorithm for
  trees without hidden files;
- a required database passes only with `CONTENT_VERIFIED` against an
  externally authenticated `--deep` manifest; a tampered tree, missing anchor,
  wrong digest, shallow manifest, or anchor stored inside the database fails
  closed, and no success receipt survives a failure;
- the container lock is validated offline with no registry call, the host gate
  uses the selected engine, a host mismatch and a structural lock defect fail
  closed, and the report states that tag drift and runtime image identity were
  not proven;
- both adapter dispatch seams consume the same preflight receipt, no ungated
  dispatch call remains, and the default trust file is empty and outside any
  database tree;
- the preflight component never records a manifest or refreshes a baseline,
  and a `-stub-run` receipt says `STUB` rather than claiming verification;
- discovered override sources are identified;
- R18 provenance and V3 observed evidence remain separate;
- the YAML parses deterministically and has no duplicate keys.

## Relationship to prior assurance work

This contract does not rewrite or supersede the earlier Stage 7C audit, its
assurance documents, or their finding identifiers. The original findings remain
valid and are referenced here by their original IDs, including AF-C6-004,
AF-C6-006 through AF-C6-013, AF-D6-003, AF-D6-004, AF-E6-007, R02, R04 and R10.

Stage 7C.1 answered: **is there a complete, honest, machine-readable inventory
of the resources the pipeline declares and the evidence that exists for them?**
Stage 7C.2 adds: **are ArcheaFlow's own parent images pinned to verified
immutable identities, can a database manifest be revalidated without re-reading
it, and does Apptainer select the intended image?** Stage 7C.2-C answers the
next question: **can the parent prove, before a child starts, that the required
databases are the enrolled content and that the locked images can execute on
this engine's platform?** Child image pinning, run-level provenance (7C.3) and
end-to-end reproducibility verification (7C.4) remain open.
