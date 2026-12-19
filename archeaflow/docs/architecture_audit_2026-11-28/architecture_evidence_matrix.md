# ArcheaFlow architecture evidence matrix

Generated from `architecture_inventory.json` by `generate_architecture_artifacts.mjs` on 2026-11-28.

## Scope and authority

- Repository: `/Users/mohammedtayyib/Desktop/archeaFlow`
- Adjacent adapter repository: `/Users/mohammedtayyib/Desktop/ArcheaFlow_adapter_dev`
- Authoritative tree: Current parent working tree, including documented uncommitted Phase 4 wiring and helper files
- Excluded from authority: Untracked archeaflow-source/ snapshot and archeaflow-source.zip; stale historical docs are evidence of intent only, not current behavior

## Status vocabulary

- **implemented+verified** — Implementation and wiring directly observed in authoritative source, with recorded test evidence where stated.
- **implemented-not-independently-verified** — Source exists and is wired, but this audit did not independently execute it.
- **optional-conditional** — Executed only under an explicit parameter, gate, or when directive.
- **development-only** — Test, stub, or scaffolding concern; not a production capability.
- **legacy** — Stale or superseded contract/comment retained in the tree.
- **planned** — Declared or constructed but not implemented as an operational production stage.
- **verified** — Relationship directly observed in source.
- **inferred** — Relationship follows from code structure but was not executed in this audit.
- **unresolved** — Declared but missing, dead, externally owned, contradictory, or not proven.

## Relationship vocabulary

- **CALLS** — One component invokes another process, workflow, CLI, or external command.
- **IMPORTS** — Source-level import/include relationship.
- **DATA_CHANNEL** — Nextflow channel or value handoff inside the parent workflow.
- **HANDOFF** — File/document boundary between subsystems or repositories.
- **PUBLISHES** — Output publication to an authoritative or report destination.
- **VALIDATES** — Contract, gate, schema, containment, identity, or provenance check.
- **READS_DATABASE** — External database, reference, or model resource consumption.
- **WRITES_OUTPUT** — Artifact creation inside a work or identity root.

## Components

| ID | Component | Type | Line / owner | Status | Evidence | Responsibility |
|---|---|---|---|---|---|---|
| C_MAIN | main.nf DSL2 entry point | entry_point | configuration | implemented+verified | `main.nf:13-85` | Initialises pipeline, writes launch provenance, calls ARCHEAFLOW, aggregates versions, logs completion. |
| C_NEXTFLOW_CONFIG | nextflow.config | configuration | configuration | implemented+verified | `nextflow.config:24-362`; `nextflow.config:364-722` | Declares params, profiles, manifest, report/trace/DAG outputs; contains one dead selector. |
| C_BASE_CONFIG | conf/base.config | configuration | configuration | implemented+verified | `conf/base.config:24-221` | Process defaults, error strategy, labels, resource limits, DB-heavy symlink stage-in. |
| C_MODULES_CONFIG | conf/modules.config | configuration | configuration | implemented+verified | `conf/modules.config:20-374`; `conf/modules.config:217-227` | Per-process args, containers, publishDir paths, patterns, and saveAs rules including Phase 4. |
| C_TEST_CONFIG | conf/test.config | configuration | configuration | development-only | `conf/test.config:19-118` | Stub-profile placeholders; dummy DBs are not real reference data. |
| C_ARCHEAFLOW_WORKFLOW | workflows/archeaflow.nf | workflow | configuration | implemented+verified | `workflows/archeaflow.nf:37-1535`; `workflows/archeaflow.nf:396-594` | Master orchestration DAG: validation, adapter/identity boundary, QC, annotation, comparative, canonical, reporting. |
| C_NETWORK_STAGE | Network analysis stage | planned_stage | comparative_genomics | planned | `workflows/archeaflow.nf:1367-1382` | --skip_network is forward-compatible; no network subworkflow is implemented. |
| SW_UTILS_INIT | PIPELINE_INITIALISATION | subworkflow | configuration | implemented+verified | `subworkflows/local/utils_archeaflow_pipeline.nf:17-74` | Handles help/version and emits validated samplesheet path channel. |
| SW_UTILS_COMPLETION | PIPELINE_COMPLETION | subworkflow | configuration | implemented+verified | `subworkflows/local/utils_archeaflow_pipeline.nf:76-91` | Registers completion and error logging closures. |
| SW_INPUT_VALIDATION | INPUT_VALIDATION | subworkflow | input_validation | implemented+verified | `subworkflows/local/input_validation.nf:36-115`; `subworkflows/local/input_validation.nf:119-284` | Validates sample rows, duplicates, basenames, read pairing, assembly-without-reads, file existence; emits FASTA/read channels. |
| SW_ASSEMBLY_QC | ASSEMBLY_QC | subworkflow | quality_control | implemented+verified | `subworkflows/local/assembly_qc/main.nf:11-43` | Runs SeqKit stats and QUAST over FASTA inputs. |
| SW_GENOME_QC | GENOME_QC | subworkflow | quality_control | optional-conditional | `subworkflows/local/genome_qc/main.nf:19-132` | Runs CheckM2 and Kraken2, with GTDB-Tk conditional on skip_gtdbtk. |
| SW_QC | QC | subworkflow | quality_control | implemented+verified | `subworkflows/local/qc/main.nf:20-219` | Aggregates assembly QC, genome QC, markers, RNA QC, MERGE_QC, MultiQC; emits pass/fail lists and done token. |
| SW_FUNCTIONAL_ANNOTATION | FUNCTIONAL_ANNOTATION | subworkflow | functional_annotation | optional-conditional | `subworkflows/local/functional_annotation/main.nf:32-351` | Runs Prodigal plus enabled dbCAN/eggNOG/InterProScan branches and emits done token. |
| SW_COMPARATIVE_GENOMICS | COMPARATIVE_GENOMICS | subworkflow | comparative_genomics | optional-conditional | `subworkflows/local/comparative_genomics/main.nf:32-84` | Mash paste/dist, FastANI all-vs-all, and optional marker phylogeny route. |
| SW_CANONICAL_DATA | CANONICAL_DATA | subworkflow | canonical_reporting | implemented+verified | `subworkflows/local/canonical_data/main.nf:29-238` | Builds ID manifests, stages tool/adapter evidence, calls CANONICAL_TABLES, validates canonical contract. |
| SW_CAPABILITY_PLANNING | CAPABILITY_PLANNING | subworkflow | adapter_integration | optional-conditional | `subworkflows/local/capability_planning/main.nf:56-146`; `bin/capability_planner.py:139-171` | Emits one capability plan with parent/adapter ownership decisions; does not expose versions. |
| SW_MAG05_REQUEST | MAG05_REQUEST | subworkflow | assembly_mag | optional-conditional | `subworkflows/local/mag05_request/main.nf:69-146` | Builds planner-driven MAG requests with deterministic run_id and raw-read or raw-plus-assembly modes. |
| SW_FUNCSCAN_REQUEST | FUNCSCAN_REQUEST | subworkflow | adapter_integration | optional-conditional | `subworkflows/local/funcscan_request/main.nf:140-405` | Builds amp/arg/bgc requests; CAZyme is reused from parent; AMP requires two distinct source samples. |
| SW_TAXPROFILER_REQUEST | TAXPROFILER_REQUEST | subworkflow | adapter_integration | optional-conditional | `subworkflows/local/taxprofiler_request/main.nf:49-230` | Builds run-scoped TaxProfiler requests; requires Nextflow >=25.10.4 and one Kraken2/Bracken DB directory. |
| SW_ADAPTER_INTEGRATION | ADAPTER_INTEGRATION | subworkflow | adapter_integration | optional-conditional | `subworkflows/local/adapter_integration/main.nf:22-149` | Validates run_id, basename collisions and duplicate dispatch identity before calling ADAPTER_DISPATCH. |
| SW_MAG_ASSEMBLY_FEEDBACK | MAG_ASSEMBLY_FEEDBACK | subworkflow | assembly_mag | optional-conditional | `subworkflows/local/mag_assembly_feedback/main.nf:42-357` | Fans recovered MAG bins into independent genome FASTA units after overlap/identity gates. |
| SW_MAG_FUNCSCAN_PLAN | MAG_FUNCSCAN_PLAN | subworkflow | adapter_integration | optional-conditional | `subworkflows/local/mag_funcscan_plan/main.nf:20-43` | Groups per-bin feedback by source_sample_id and emits one capability row per MAG bin. |
| SW_REPORTING | REPORTING | subworkflow | canonical_reporting | optional-conditional | `subworkflows/local/reporting/main.nf:34-61` | Stages canonical/report inputs and calls ATLAS_TABLES; emits report, manifest, versions. |
| P_PRODIGAL | PRODIGAL | process | functional_annotation | implemented+verified | `modules/local/prodigal/main.nf:1-53` | Gene/protein prediction; emits FAA, CDS, GFF and versions. |
| P_SEQKIT_STATS | SEQKIT_STATS | process | quality_control | implemented+verified | `modules/local/seqkit/stats/main.nf:1-47` | Assembly summary statistics. |
| P_QUAST | QUAST | process | quality_control | implemented+verified | `modules/local/quast/main.nf:16-60` | Assembly quality report and transposed report. |
| P_CHECKM2 | CHECKM2 | process | quality_control | implemented+verified | `modules/local/checkm2/main.nf:1-50` | Genome completeness/contamination report using external DB. |
| P_GTDBTK | GTDBTK | process | quality_control | optional-conditional | `modules/local/gtdbtk/main.nf:22-81`; `subworkflows/local/genome_qc/main.nf:61-77` | Taxonomic classification gated by skip_gtdbtk. |
| P_KRAKEN2 | KRAKEN2 | process | quality_control | implemented+verified | `modules/local/kraken2/main.nf:1-53` | Read/genome taxonomic classification using external DB. |
| P_BUSCO | BUSCO | process | quality_control | implemented+verified | `modules/local/busco/main.nf:11-60` | Marker completeness assessment using offline lineage dataset. |
| P_BARRNAP | BARRNAP | process | quality_control | implemented+verified | `modules/local/barrnap/main.nf:12-61` | rRNA annotation GFF. |
| P_TRNASCAN | TRNASCAN | process | quality_control | implemented+verified | `modules/local/trnascan/main.nf:17-93` | tRNA annotation results. |
| P_EXTRACT_16S | EXTRACT_16S | process | quality_control | implemented+verified | `modules/local/extract_16s/main.nf:1-213` | Extracts Barrnap-annotated 16S FASTA records. |
| P_SELECT_REPRESENTATIVE_16S | SELECT_REPRESENTATIVE_16S | process | comparative_genomics | optional-conditional | `modules/local/select_representative_16s/main.nf:1-125`; `workflows/archeaflow.nf:1296-1327` | Selects one representative 16S marker per genome for comparative route. |
| P_MULTIQC_RNA_QC | MULTIQC_RNA_QC | process | quality_control | implemented+verified | `modules/local/multiqc_rna_qc/main.nf:1-55` | Builds RNA QC custom-content YAML; emits no versions. |
| P_MERGE_QC | MERGE_QC | process | quality_control | implemented+verified | `modules/local/merge_qc/main.nf:14-93` | Merges QC evidence into summary, passed/failed genome lists. |
| P_MULTIQC | MULTIQC | process | quality_control | implemented+verified | `modules/local/multiqc/main.nf:1-48`; `subworkflows/local/qc/main.nf:122-185` | Aggregates available native QC reports; skipped when no real reports exist. |
| P_DBCAN_GFF_NORMALIZE | DBCAN_GFF_NORMALIZE | process | functional_annotation | optional-conditional | `modules/local/dbcan_gff_normalize/main.nf:60-114` | Normalises Prodigal GFF for dbCAN; fails on empty normalised output. |
| P_DBCAN | DBCAN | process | functional_annotation | optional-conditional | `modules/local/dbcan/main.nf:47-171` | CAZyme, CGC, substrate and sulfatase evidence using external DB. |
| P_EGGNOGMAPPER | EGGNOGMAPPER | process | functional_annotation | optional-conditional | `modules/local/eggnogmapper/main.nf:1-48` | Functional annotation using eggNOG DB. |
| P_INTERPROSCAN | INTERPROSCAN | process | functional_annotation | optional-conditional | `modules/local/interproscan/main.nf:39-145`; `conf/modules.config:99-120` | Container-only functional annotation with strict DB bind mount. |
| P_MASH_SKETCH | MASH_SKETCH | process | comparative_genomics | optional-conditional | `modules/local/mash/sketch/main.nf:9-50` | Genome sketches for Mash distance route. |
| P_MASH_PASTE | MASH_PASTE | process | comparative_genomics | optional-conditional | `modules/local/mash/paste/main.nf:10-47` | Combines Mash sketches. |
| P_MASH_DIST | MASH_DIST | process | comparative_genomics | optional-conditional | `modules/local/mash/dist/main.nf:21-60` | All-vs-all Mash distance TSV. |
| P_FASTANI | FASTANI | process | comparative_genomics | optional-conditional | `modules/local/fastani/main.nf:20-134` | All-vs-all ANI results. |
| P_MAFFT | MAFFT | process | comparative_genomics | optional-conditional | `modules/local/mafft/main.nf:11-50` | Marker alignment. |
| P_TRIMAL | TRIMAL | process | comparative_genomics | optional-conditional | `modules/local/trimal/main.nf:8-47` | Alignment trimming. |
| P_IQTREE | IQTREE | process | comparative_genomics | optional-conditional | `modules/local/iqtree/main.nf:12-56` | Maximum-likelihood tree from trimmed marker alignment. |
| P_CANONICAL_TABLES | CANONICAL_TABLES | process | canonical_reporting | implemented+verified | `modules/local/canonical_tables/main.nf:42-171`; `modules/local/canonical_tables/main.nf:434-489` | Builds canonical TSV family and runs validate_canonical.py as a hard gate. |
| P_CAZYME_REPORT | CAZYME_REPORT | process | canonical_reporting | optional-conditional | `modules/local/cazyme_report/main.nf:1-72` | Derived CAZyme narrative report over validated canonical tables. |
| P_ATLAS_TABLES | ATLAS_TABLES | process | canonical_reporting | optional-conditional | `modules/local/multiqc_genomic/main.nf:1-85` | Generates atlas report and content-hashed source manifest. |
| P_CAPABILITY_PLANNER | CAPABILITY_PLANNER | process | adapter_integration | optional-conditional | `modules/local/capability_planner/main.nf:38-47`; `workflows/archeaflow.nf:596-601` | Writes capability_plan.json; versions are not mixed into master versions. |
| P_IDENTITY_REQUEST_DIGEST | IDENTITY_REQUEST_DIGEST | process | identity_lifecycle | optional-conditional | `modules/local/identity_request_digest/main.nf:11-46`; `bin/identity/identity_parent.py:379-424` | Phase 2 per-request digest of exact staged bytes and explicit roles. |
| P_IDENTITY_FINALIZE_SUBMISSION | IDENTITY_FINALIZE_SUBMISSION | process | identity_lifecycle | optional-conditional | `modules/local/identity_finalize_submission/main.nf:11-50`; `bin/identity/identity_parent.py:482-654` | Phase 2 aggregate TSVs, envelopes, summary, persisted submitted_at. |
| P_IDENTITY_PHASE3_PREFLIGHT | IDENTITY_PHASE3_PREFLIGHT | process | identity_lifecycle | optional-conditional | `modules/local/identity_phase3_preflight/main.nf:12-45`; `workflows/archeaflow.nf:396-435` | Proves identity root exists, is isolated, writable, and lock-capable. |
| P_IDENTITY_FINALIZE_PHASE3 | IDENTITY_FINALIZE_PHASE3 | process | identity_lifecycle | optional-conditional | `modules/local/identity_finalize_phase3/main.nf:11-264`; `bin/identity/identity_parent.py:671-730` | Flattens adapter evidence in memory, resolves handoff FASTA, finalises Phase 3 TSVs/summaries/metadata. |
| P_IDENTITY_PUBLISH_PHASE4 | IDENTITY_PUBLISH_PHASE4 | process | identity_lifecycle | implemented+verified | `modules/local/identity_publish_phase4/main.nf:11-78`; `.nf-test.log:1-24` | One submission-level process; gated by legacy check; builds manifest and invokes wrapper once. |
| P_ADAPTER_DISPATCH | ADAPTER_DISPATCH | process | adapter_integration | optional-conditional | `modules/local/adapter_dispatch/main.nf:1-18`; `modules/local/adapter_dispatch/main.nf:58-307` | Sole parent-to-adapter execution seam via execution_request.yml and adapter_result.yml. |
| P_ADAPTER_RESULT_CONSUMER | ADAPTER_RESULT_CONSUMER | process | adapter_integration | optional-conditional | `modules/local/adapter_result_consumer/main.nf:108-494` | Validates adapter envelope/artifact containment; emits validated result, artifacts, normalized handoffs. |
| P_PROVENANCE | PROVENANCE | process | canonical_reporting | implemented+verified | `modules/local/provenance/main.nf:25-74`; `main.nf:44-63` | Run-launch provenance and database specs; published with canonical data. |
| P_SOFTWARE_VERSIONS | SOFTWARE_VERSIONS | process | canonical_reporting | implemented+verified | `modules/local/software_versions/main.nf:21-65`; `main.nf:70-81` | Collates executed task versions.yml into software_versions.yml and MultiQC YAML. |
| H_IDENTITY_PARENT | identity_parent.py | helper | identity_lifecycle | implemented+verified | `bin/identity/identity_parent.py:69-789` | Parent CLI for digest-request, finalize-submission, phase3-preflight and finalize-phase3. |
| H_PHASE3_IDENTITY | phase3_identity.py | helper | identity_lifecycle | implemented+verified | `bin/identity/phase3_identity.py:126-238`; `bin/identity/phase3_identity.py:696-818`; `bin/identity/phase3_identity.py:1018-1516` | Phase 3 schemas, evidence normalisation, AF-FASTA-1 object registration, TSV persistence and validation. |
| H_PHASE4_IDENTITY | phase4_identity.py | helper | identity_lifecycle | implemented+verified | `bin/identity/phase4_identity.py:22-178`; `bin/identity/phase4_identity.py:397-517`; `bin/identity/phase4_identity.py:663-909` | Accepted Phase 4 schemas, role/slot rules, canonical ID formulas and binner allowlist. |
| H_PHASE4_PARENT | phase4_parent.py | helper | identity_lifecycle | implemented+verified | `bin/identity/phase4_parent.py:84-154`; `bin/identity/phase4_parent.py:320-446`; `bin/identity/phase4_parent.py:660-700` | Narrow wrapper: declared paths to candidates, sequence-object registration, one publish_generation call. |
| H_PHASE4_PUBLISHER | phase4_publisher.publish_generation | helper | identity_lifecycle | implemented+verified | `bin/identity/phase4_publisher.py:1266-1423` | Authoritative immutable generation transaction with one lock, current pointer, all-or-none commit. |
| H_ADAPTER_PROVENANCE | adapter_provenance.py | helper | adapter_integration | implemented+verified | `bin/adapter_provenance.py:1-287` | Copies declared child provenance YAML by containment rules; no fabrication. |
| H_TAXPROFILER_HANDOFF | taxprofiler_handoff.py | helper | adapter_integration | implemented+verified | `bin/taxprofiler_handoff.py:95-129` | Filters and validates per-sample TaxProfiler v1.1 handoff records. |
| H_CAPABILITY_PLANNER | capability_planner.py | helper | adapter_integration | implemented+verified | `bin/capability_planner.py:139-171` | Parent-owned capability catalog and ownership decisions. |
| H_ARCHEAFLOW_BUILD | archeaflow_build.py | helper | canonical_reporting | implemented+verified | `bin/archeaflow_build.py:5-22`; `bin/builders/README.md:1-13` | Single dispatcher for canonical builders because staged bin/ subdirectories are not on PATH. |
| H_BUILDERS | bin/builders canonical builders | helper_group | canonical_reporting | implemented+verified | `modules/local/canonical_tables/main.nf:202-409` | Transforms native and adapter-normalised outputs into canonical TSV rows. |
| H_VALIDATE_CANONICAL | validate_canonical.py | helper | canonical_reporting | implemented+verified | `tests/contracts/validate_canonical.py:1565-1598`; `modules/local/canonical_tables/main.nf:434-489` | Hard canonical contract gate covering joins, hashes, matrices, adapter rows, provenance. |
| H_BUILD_GENOMIC_ATLAS | build_genomic_atlas.py | helper | canonical_reporting | implemented+verified | `bin/builders/build_genomic_atlas.py:73-102`; `bin/builders/build_genomic_atlas.py:1562-1576` | Builds atlas report and hashes a fixed source inventory with staleness guard. |
| H_ADAPTER_DISPATCH_PATHS | adapter_dispatch_paths.py | helper | adapter_integration | implemented+verified | `bin/adapter_dispatch_paths.py:8-67` | Sanitises adapter/run-id bundle path components and rejects unsafe values. |
| A_CLI | adapter core.cli | adapter_component | adapter_integration | implemented+verified | `../ArcheaFlow_adapter_dev/core/cli.py:284-463` | Adapter CLI front end; validates request, runs identity preflight, dispatches lifecycle, writes result envelope. |
| A_REGISTRY | adapter core.registry | adapter_component | adapter_integration | implemented+verified | `../ArcheaFlow_adapter_dev/core/registry.py:120-144`; `../ArcheaFlow_adapter_dev/core/registry.py:1050-1302` | Registry and stage-keyed lifecycle for MAG, FUNCScan and TaxProfiler. |
| A_EXEC_REQUEST_SCHEMA | execution_request.yml schema | contract | adapter_integration | implemented+verified | `../ArcheaFlow_adapter_dev/core/execution/execution_request.yml:1-47` | Adapter wire request schema, including additive identity_envelope. |
| A_RESULT_SCHEMA | adapter_result.yml schema | contract | adapter_integration | implemented+verified | `../ArcheaFlow_adapter_dev/core/execution/adapter_result.yml:1-88` | Adapter wire result schema for OK/ERROR, SUCCESS/FAILED, lifecycle and artifacts. |
| A_ADAPTER_CONTRACT | adapter_contract.yml | contract | adapter_integration | legacy | `../ArcheaFlow_adapter_dev/core/contracts/adapter_contract.yml:1-20`; `../ArcheaFlow_adapter_dev/core/registry.py:134-144` | Lifecycle contract text; stage order wording is stale relative to registry implementation. |
| A_RUN_MANIFEST_SCHEMA | run_manifest.yml schema | contract | identity_lifecycle | implemented+verified | `../ArcheaFlow_adapter_dev/core/provenance/run_manifest.yml:1-29` | Adapter normalized handoff manifest schema. |
| A_MAG_ADAPTER | MAG adapter implementation | adapter_component | assembly_mag | implemented-not-independently-verified | `../ArcheaFlow_adapter_dev/adapters/mag/__init__.py:1-46`; `../ArcheaFlow_adapter_dev/adapters/mag/executor.py:83-204` | nf-core/mag 5.5.0 input, planning, staging, execution, parsing, normalisation, provenance. |
| A_FUNCSCAN_ADAPTER | FUNCScan adapter implementation | adapter_component | adapter_integration | implemented-not-independently-verified | `../ArcheaFlow_adapter_dev/adapters/funcscan/__init__.py:1-31`; `../ArcheaFlow_adapter_dev/adapters/funcscan/executor.py:103-157` | nf-core/funcscan 4.0.0 amp/arg/bgc only; CAZyme deliberately excluded. |
| A_TAXPROFILER_ADAPTER | TaxProfiler adapter implementation | adapter_component | adapter_integration | implemented-not-independently-verified | `../ArcheaFlow_adapter_dev/adapters/taxprofiler/__init__.py:1-93`; `../ArcheaFlow_adapter_dev/adapters/taxprofiler/executor.py:150-224` | nf-core/taxprofiler 2.0.1 Illumina MVP with Kraken2/Bracken/Taxpasta and validate_outputs. |
| A_MAG_IDENTITY_EVIDENCE | MAG identity evidence builder | adapter_component | identity_lifecycle | implemented+verified | `../ArcheaFlow_adapter_dev/adapters/mag/identity_evidence.py:173-330` | Executed tool versions, statuses, counts and Phase 3 evidence produced by adapter. |
| A_MAG_NORMALIZER | MAG v1.1 normalizer | adapter_component | adapter_integration | implemented+verified | `../ArcheaFlow_adapter_dev/adapters/mag/normalizer.py:411-446` | Writes normalized run_manifest.yml and mags[].fasta handoff. |
| A_MAG_PROVENANCE | MAG provenance recorder | adapter_component | identity_lifecycle | implemented+verified | `../ArcheaFlow_adapter_dev/adapters/mag/provenance.py:889-959`; `../ArcheaFlow_adapter_dev/adapters/mag/provenance.py:1164-1200` | Records raw FASTA SHA/size/path, binner and native-bin provenance per MAG. |
| A_FUNCSCAN_NORMALIZER | FUNCScan normalizer | adapter_component | adapter_integration | implemented+verified | `../ArcheaFlow_adapter_dev/adapters/funcscan/normalizer.py:662-671` | Writes FUNCScan normalized handoff; no manifest_version field observed. |
| A_TAXPROFILER_NORMALIZER | TaxProfiler normalizer | adapter_component | adapter_integration | implemented+verified | `../ArcheaFlow_adapter_dev/adapters/taxprofiler/normalizer.py:127-171` | Writes TaxProfiler v1.1 normalized handoff manifest. |
| A_EXTERNAL_PIPELINES_CONFIG | external_pipelines.yml | configuration | configuration | implemented+verified | `../ArcheaFlow_adapter_dev/configs/external_pipelines.yml:1-11` | Pins nf-core/mag 5.5.0, nf-core/funcscan 4.0.0, nf-core/taxprofiler 2.0.1. |
| COND_ADAPTER_GATE | skip_adapters=false gate | condition | configuration | optional-conditional | `nextflow.config:87-97`; `workflows/archeaflow.nf:320-336` | Adapter seam is disabled by default; enabled only by explicit flag. |
| COND_IDENTITY_PREFLIGHT | identity root preflight gate | condition | configuration | optional-conditional | `workflows/archeaflow.nf:396-448`; `bin/identity/phase3_identity.py:629-693` | Real channel dependency: root, isolation, writability and locking must pass before identity consumers/dispatch. |
| COND_LEGACY_GATE | ch_phase4_enabled legacy-only gate | condition | configuration | optional-conditional | `workflows/archeaflow.nf:545-557`; `modules/local/identity_publish_phase4/main.nf:38-39` | Phase 4 runs only when an envelope sample_id matches lowercase 64-hex canonical form. |
| COND_QC_GATE | qc_gate_mode gate | condition | configuration | optional-conditional | `nextflow.config:40-56`; `workflows/archeaflow.nf:881-975` | report_only continues; hard_gate restricts downstream genomes. |
| COND_GTDBTK_SKIP | skip_gtdbtk gate | condition | configuration | optional-conditional | `subworkflows/local/genome_qc/main.nf:61-77` | GTDB-Tk runs only when skip_gtdbtk is false. |
| COND_ANNOTATION_TOGGLES | annotation skip flags | condition | configuration | optional-conditional | `subworkflows/local/functional_annotation/main.nf:61-351`; `workflows/archeaflow.nf:244-257` | skip_annotation/dbcan/eggnog/interproscan decide branch execution; empty channels mean skipped. |
| COND_COMPARATIVE_SKIP | skip_comparative gate | condition | configuration | optional-conditional | `workflows/archeaflow.nf:1280-1364` | Comparative route is optional; skipped route leaves empty channels. |
| COND_REPORT_TOGGLES | skip_report / skip_atlas gates | condition | configuration | optional-conditional | `workflows/archeaflow.nf:1442-1518` | CAZyme and Atlas reports are optional derived views. |
| ART_IDENTITY_ROOT | isolated identity root | artifact | identity_lifecycle | implemented+verified | `workflows/archeaflow.nf:396-435`; `bin/identity/phase3_identity.py:629-693` | Authoritative Phase 2/3/4 registry and object store; partition from work and outdir is preflight-enforced. |
| ART_PHASE2_ENVELOPES | Phase 2 envelopes and canonical TSVs | artifact | identity_lifecycle | implemented+verified | `bin/identity/identity_parent.py:482-654` | Envelopes, request digests, submission TSVs and persisted submitted_at. |
| ART_PHASE3_TABLES | Phase 3 authoritative TSVs/objects | artifact | identity_lifecycle | implemented+verified | `bin/identity/phase3_identity.py:126-209`; `bin/identity/phase3_identity.py:1018-1516` | sequence_object, assembly, assembly_attempt, binning_context, binning_attempt; authoritative and Phase 4 read-only. |
| ART_PHASE4_GENERATION | Phase 4 immutable generation and CURRENT pointer | artifact | identity_lifecycle | implemented+verified | `bin/identity/phase4_publisher.py:1330-1423` | Authoritative generation registry under identity root; all-or-none install and idempotent reuse. |
| ART_PHASE4_RECEIPTS | phase4_publication.json / phase4_candidates.json | artifact | identity_lifecycle | implemented+verified | `conf/modules.config:217-227`; `bin/identity/phase4_parent.py:697-699` | Receipt and bytes-free audit view published to pipeline_info as identity_phase4_*.json. |
| ART_EXECUTION_REQUEST | execution_request.yml | artifact | adapter_integration | implemented+verified | `modules/local/adapter_dispatch/main.nf:100-279`; `../ArcheaFlow_adapter_dev/core/execution/execution_request.yml:22-34` | File-only parent request to adapter, with staged paths and additive identity_envelope. |
| ART_ADAPTER_RESULT | adapter_result.yml / artifacts.yml | artifact | adapter_integration | implemented+verified | `modules/local/adapter_result_consumer/main.nf:108-224`; `modules/local/adapter_result_consumer/main.nf:440-494` | Adapter result envelope plus parent-validated artifact/provenance bundle. |
| ART_NORMALIZED_HANDOFFS | normalized adapter handoffs | artifact | adapter_integration | implemented+verified | `modules/local/adapter_result_consumer/main.nf:246-438` | MAG v1.1, FUNCScan per-sample and TaxProfiler v1.1 handoffs validated before canonical/Phase 3 use. |
| ART_CANONICAL_TABLES | canonical TSV family | artifact | canonical_reporting | implemented+verified | `modules/local/canonical_tables/main.nf:109-154`; `conf/modules.config:153-161` | Authoritative archivable dataset produced by builders and gate-checked by validate_canonical.py. |
| ART_GENOME_IDS | genome_ids.tsv | artifact | canonical_reporting | implemented+verified | `subworkflows/local/canonical_data/main.nf:83-114` | Run identity universe for canonical builders; not the Phase 4 canonical genome ID source. |
| ART_PROVENANCE | provenance.yml / software_versions.yml | artifact | canonical_reporting | implemented+verified | `modules/local/provenance/main.nf:40-59`; `modules/local/software_versions/main.nf:38-57` | Launch provenance and executed-recorded software versions; separate from identity provenance. |
| ART_REPORTS | CAZyme/Atlas/MultiQC reports | artifact | canonical_reporting | implemented+verified | `conf/modules.config:279-309`; `subworkflows/local/reporting/main.nf:36-60` | Derived report views; not canonical sources. |
| ART_CANDIDATE_MANIFEST | candidate_manifest.json | artifact | canonical_reporting | unresolved | `docs/DATA_CONTRACTS.md:1760-1768`; `bin/builders/build_candidate_manifest.py:1-44` | Documented TIA handoff and builder exists, but no current DAG invocation, emit, or publishDir was found. |
| ART_PIPELINE_INFO | pipeline_info execution and identity receipts | artifact | canonical_reporting | implemented+verified | `nextflow.config:706-722`; `conf/modules.config:163-272` | Nextflow reports plus identity/capability/version receipts; identity root remains authoritative. |

## Connections

| ID | Source | Destination | Relationship | Status | Evidence | Note |
|---|---|---|---|---|---|---|
| E001 | C_MAIN | SW_UTILS_INIT | CALLS | verified | `main.nf:24-29` | main.nf calls initialisation with input/outdir/help/version. |
| E002 | C_MAIN | P_PROVENANCE | CALLS | verified | `main.nf:44-63` | Launch provenance uses session and database specs. |
| E003 | SW_UTILS_INIT | C_ARCHEAFLOW_WORKFLOW | DATA_CHANNEL | verified | `main.nf:65-68`; `subworkflows/local/utils_archeaflow_pipeline.nf:70-73` | samplesheet path channel. |
| E004 | P_PROVENANCE | C_ARCHEAFLOW_WORKFLOW | HANDOFF | verified | `main.nf:65-68` | provenance.yml value channel. |
| E005 | C_ARCHEAFLOW_WORKFLOW | P_SOFTWARE_VERSIONS | DATA_CHANNEL | verified | `main.nf:70-81` | versions are deduplicated and collected. |
| E006 | C_MAIN | SW_UTILS_COMPLETION | CALLS | verified | `main.nf:83-85` | completion/error logging closures. |
| E007 | C_ARCHEAFLOW_WORKFLOW | SW_INPUT_VALIDATION | CALLS | verified | `workflows/archeaflow.nf:225-237` | samplesheet validation before scientific routes. |
| E008 | SW_INPUT_VALIDATION | C_ARCHEAFLOW_WORKFLOW | DATA_CHANNEL | verified | `subworkflows/local/input_validation.nf:112-115`; `workflows/archeaflow.nf:233-237` | ch_fasta and ch_raw_reads fanout. |
| E009 | COND_ADAPTER_GATE | SW_CAPABILITY_PLANNING | VALIDATES | verified | `nextflow.config:87-97`; `workflows/archeaflow.nf:320-345` | adapter stage only when skip_adapters=false. |
| E010 | C_ARCHEAFLOW_WORKFLOW | SW_CAPABILITY_PLANNING | CALLS | verified | `workflows/archeaflow.nf:335-364` | planner consumes validated input contexts. |
| E011 | SW_CAPABILITY_PLANNING | SW_MAG05_REQUEST | DATA_CHANNEL | verified | `workflows/archeaflow.nf:342-364` | mag decisions. |
| E012 | SW_CAPABILITY_PLANNING | SW_FUNCSCAN_REQUEST | DATA_CHANNEL | verified | `workflows/archeaflow.nf:342-364` | funcscan decisions. |
| E013 | SW_CAPABILITY_PLANNING | SW_TAXPROFILER_REQUEST | DATA_CHANNEL | verified | `workflows/archeaflow.nf:342-364` | taxprofiler decisions. |
| E014 | H_CAPABILITY_PLANNER | SW_CAPABILITY_PLANNING | IMPORTS | verified | `bin/capability_planner.py:139-171` | planner helper implements ownership catalog. |
| E015 | COND_IDENTITY_PREFLIGHT | P_IDENTITY_REQUEST_DIGEST | VALIDATES | verified | `workflows/archeaflow.nf:424-448` | preflight gate is a real channel dependency. |
| E016 | COND_IDENTITY_PREFLIGHT | P_ADAPTER_DISPATCH | VALIDATES | verified | `workflows/archeaflow.nf:424-448` | identity-labelled precondition for adapter dispatch. |
| E017 | C_ARCHEAFLOW_WORKFLOW | P_IDENTITY_REQUEST_DIGEST | CALLS | verified | `workflows/archeaflow.nf:451-457` | Phase 2 digests. |
| E018 | P_IDENTITY_REQUEST_DIGEST | P_IDENTITY_FINALIZE_SUBMISSION | DATA_CHANNEL | verified | `workflows/archeaflow.nf:451-466` | collected per-request digests. |
| E019 | C_ARCHEAFLOW_WORKFLOW | P_IDENTITY_FINALIZE_SUBMISSION | CALLS | verified | `workflows/archeaflow.nf:459-466` | Phase 2 aggregate. |
| E020 | P_IDENTITY_FINALIZE_SUBMISSION | ART_PHASE2_ENVELOPES | WRITES_OUTPUT | verified | `bin/identity/identity_parent.py:482-654` | TSVs, envelopes, submitted_at. |
| E021 | ART_PHASE2_ENVELOPES | ART_EXECUTION_REQUEST | HANDOFF | verified | `workflows/archeaflow.nf:468-506` | identity_envelope injected into adapter requests. |
| E022 | SW_MAG05_REQUEST | SW_ADAPTER_INTEGRATION | HANDOFF | verified | `subworkflows/local/adapter_integration/main.nf:1-14` | MAG request tuple. |
| E023 | SW_FUNCSCAN_REQUEST | SW_ADAPTER_INTEGRATION | HANDOFF | verified | `workflows/archeaflow.nf:605-693` | FUNCScan request tuple. |
| E024 | SW_TAXPROFILER_REQUEST | SW_ADAPTER_INTEGRATION | HANDOFF | verified | `subworkflows/local/taxprofiler_request/main.nf:127-230` | TaxProfiler request tuple. |
| E025 | SW_ADAPTER_INTEGRATION | P_ADAPTER_DISPATCH | CALLS | verified | `subworkflows/local/adapter_integration/main.nf:24-73` | validates run_id, basename collisions and duplicates. |
| E026 | H_ADAPTER_DISPATCH_PATHS | SW_ADAPTER_INTEGRATION | VALIDATES | verified | `bin/adapter_dispatch_paths.py:8-67` | bundle path component sanitisation. |
| E027 | P_ADAPTER_DISPATCH | ART_EXECUTION_REQUEST | WRITES_OUTPUT | verified | `modules/local/adapter_dispatch/main.nf:100-279` | writes staged execution_request.yml. |
| E028 | P_ADAPTER_DISPATCH | A_CLI | CALLS | verified | `modules/local/adapter_dispatch/main.nf:250-279` | python -m core.cli run file-only seam; native child execution unverified. |
| E029 | ART_EXECUTION_REQUEST | A_CLI | HANDOFF | verified | `../ArcheaFlow_adapter_dev/core/execution/execution_request.yml:1-47`; `../ArcheaFlow_adapter_dev/core/cli.py:284-420` | request schema consumed by adapter CLI. |
| E030 | A_CLI | A_REGISTRY | CALLS | verified | `../ArcheaFlow_adapter_dev/core/cli.py:284-463` | CLI constructs AdapterRequest and calls run_adapter. |
| E031 | A_REGISTRY | A_MAG_ADAPTER | IMPORTS | verified | `../ArcheaFlow_adapter_dev/core/registry.py:120-144`; `../ArcheaFlow_adapter_dev/core/registry.py:1050-1197` | stage-keyed MAG lifecycle. |
| E032 | A_REGISTRY | A_FUNCSCAN_ADAPTER | IMPORTS | verified | `../ArcheaFlow_adapter_dev/core/registry.py:120-144` | stage-keyed FUNCScan lifecycle. |
| E033 | A_REGISTRY | A_TAXPROFILER_ADAPTER | IMPORTS | verified | `../ArcheaFlow_adapter_dev/core/registry.py:134-144` | stage-keyed TaxProfiler lifecycle including validate_outputs. |
| E034 | A_EXTERNAL_PIPELINES_CONFIG | A_REGISTRY | READS_DATABASE | verified | `../ArcheaFlow_adapter_dev/configs/external_pipelines.yml:1-11` | pinned child pipeline versions. |
| E035 | A_MAG_ADAPTER | A_MAG_IDENTITY_EVIDENCE | WRITES_OUTPUT | verified | `../ArcheaFlow_adapter_dev/adapters/mag/identity_evidence.py:173-330` | adapter-owned Phase 3 evidence. |
| E036 | A_MAG_ADAPTER | A_MAG_NORMALIZER | CALLS | verified | `../ArcheaFlow_adapter_dev/adapters/mag/normalizer.py:411-446` | normalises MAG outputs. |
| E037 | A_MAG_ADAPTER | A_MAG_PROVENANCE | CALLS | verified | `../ArcheaFlow_adapter_dev/adapters/mag/provenance.py:889-959` | registers raw-SHA/native-bin provenance. |
| E038 | A_FUNCSCAN_ADAPTER | A_FUNCSCAN_NORMALIZER | CALLS | verified | `../ArcheaFlow_adapter_dev/adapters/funcscan/normalizer.py:662-671` | normalises amp/arg/bgc outputs. |
| E039 | A_TAXPROFILER_ADAPTER | A_TAXPROFILER_NORMALIZER | CALLS | verified | `../ArcheaFlow_adapter_dev/adapters/taxprofiler/normalizer.py:127-171` | normalises TaxProfiler outputs to v1.1. |
| E040 | A_REGISTRY | ART_ADAPTER_RESULT | WRITES_OUTPUT | verified | `../ArcheaFlow_adapter_dev/core/registry.py:1197-1302` | adapter_result.yml envelope. |
| E041 | A_CLI | P_ADAPTER_DISPATCH | VALIDATES | verified | `modules/local/adapter_dispatch/main.nf:261-279` | exit codes 0/1/2 propagated; nonzero cannot be consumed as success. |
| E042 | ART_ADAPTER_RESULT | P_ADAPTER_RESULT_CONSUMER | DATA_CHANNEL | verified | `workflows/archeaflow.nf:504-521` | result envelope returned to parent. |
| E043 | P_ADAPTER_RESULT_CONSUMER | ART_ADAPTER_RESULT | VALIDATES | verified | `modules/local/adapter_result_consumer/main.nf:141-224` | status, lifecycle, exit code, artifact containment. |
| E044 | P_ADAPTER_RESULT_CONSUMER | ART_NORMALIZED_HANDOFFS | WRITES_OUTPUT | verified | `modules/local/adapter_result_consumer/main.nf:246-438` | MAG/FUNCScan/TaxProfiler normalised handoffs. |
| E045 | H_ADAPTER_PROVENANCE | ART_ADAPTER_RESULT | PUBLISHES | verified | `bin/adapter_provenance.py:1-287` | declared provenance copied without fabrication. |
| E046 | H_TAXPROFILER_HANDOFF | ART_NORMALIZED_HANDOFFS | VALIDATES | verified | `bin/taxprofiler_handoff.py:105-129` | per-sample TaxProfiler v1.1 filtering. |
| E047 | ART_NORMALIZED_HANDOFFS | P_IDENTITY_FINALIZE_PHASE3 | HANDOFF | verified | `workflows/archeaflow.nf:515-537` | handoff set fanned to Phase 3 and Phase 4. |
| E048 | ART_NORMALIZED_HANDOFFS | SW_CANONICAL_DATA | HANDOFF | verified | `subworkflows/local/canonical_data/main.nf:49-203` | adapter-derived canonical evidence. |
| E049 | C_ARCHEAFLOW_WORKFLOW | P_IDENTITY_FINALIZE_PHASE3 | CALLS | verified | `workflows/archeaflow.nf:559-568` | Phase 3 finalization after adapter results. |
| E050 | P_IDENTITY_FINALIZE_PHASE3 | H_IDENTITY_PARENT | CALLS | verified | `bin/identity/identity_parent.py:671-730` | finalize-phase3 subcommand. |
| E051 | H_IDENTITY_PARENT | H_PHASE3_IDENTITY | CALLS | verified | `bin/identity/phase3_identity.py:1018-1516` | Phase 3 persistence and validation. |
| E052 | H_PHASE3_IDENTITY | ART_PHASE3_TABLES | WRITES_OUTPUT | verified | `bin/identity/phase3_identity.py:126-209`; `bin/identity/phase3_identity.py:758-818` | authoritative Phase 3 rows and AF-FASTA-1 objects. |
| E053 | ART_PHASE2_ENVELOPES | C_ARCHEAFLOW_WORKFLOW | DATA_CHANNEL | verified | `workflows/archeaflow.nf:468-475` | envelopes fanned to injection, phase3 and phase4. |
| E054 | C_ARCHEAFLOW_WORKFLOW | C_ARCHEAFLOW_WORKFLOW | DATA_CHANNEL | verified | `workflows/archeaflow.nf:532-543` | handoff and envelope path lists split so consumers do not drain each other. |
| E055 | COND_LEGACY_GATE | P_IDENTITY_PUBLISH_PHASE4 | VALIDATES | verified | `workflows/archeaflow.nf:545-557`; `modules/local/identity_publish_phase4/main.nf:38-39` | non-canonical sample labels skip Phase 4; legacy outputs unchanged. |
| E056 | C_ARCHEAFLOW_WORKFLOW | P_IDENTITY_PUBLISH_PHASE4 | CALLS | verified | `workflows/archeaflow.nf:574-594` | single submission-level call after Phase 3 finalization. |
| E057 | ART_PHASE2_ENVELOPES | P_IDENTITY_PUBLISH_PHASE4 | HANDOFF | verified | `workflows/archeaflow.nf:574-594` | Phase 2 evidence consumed. |
| E058 | ART_PHASE3_TABLES | P_IDENTITY_PUBLISH_PHASE4 | HANDOFF | verified | `workflows/archeaflow.nf:559-594`; `bin/identity/phase4_parent.py:293-297` | Phase 3 rows and JSON evidence consumed read-only. |
| E059 | P_IDENTITY_PUBLISH_PHASE4 | H_PHASE4_PARENT | CALLS | verified | `modules/local/identity_publish_phase4/main.nf:41-70` | publish-generation invoked once with JSON manifest. |
| E060 | H_PHASE4_PARENT | H_PHASE4_IDENTITY | IMPORTS | verified | `bin/identity/phase4_parent.py:24-30` | canonical IDs, roles, slots and schemas. |
| E061 | H_PHASE4_PARENT | H_PHASE3_IDENTITY | CALLS | verified | `bin/identity/phase4_parent.py:660-686` | registers all candidate bytes as sequence objects without rewriting authoritative rows. |
| E062 | H_PHASE3_IDENTITY | ART_PHASE3_TABLES | VALIDATES | verified | `bin/identity/phase4_parent.py:660-686` | existing object rows accepted only when object bytes remain identical. |
| E063 | H_PHASE4_PARENT | H_PHASE4_PUBLISHER | CALLS | verified | `bin/identity/phase4_parent.py:688-696` | exactly one publish_generation call. |
| E064 | H_PHASE4_PUBLISHER | ART_IDENTITY_ROOT | VALIDATES | verified | `bin/identity/phase4_publisher.py:1278-1302` | root isolation, same-filesystem staging, lock probe. |
| E065 | H_PHASE4_PUBLISHER | ART_PHASE3_TABLES | READS_DATABASE | verified | `bin/identity/phase4_publisher.py:137-262` | publisher loads Phase 2/3 evidence and object bytes; does not rewrite Phase 3. |
| E066 | H_PHASE4_PUBLISHER | ART_PHASE4_GENERATION | WRITES_OUTPUT | verified | `bin/identity/phase4_publisher.py:1330-1423` | immutable generation, CURRENT pointer, idempotent reuse. |
| E067 | H_PHASE4_PARENT | ART_PHASE4_RECEIPTS | WRITES_OUTPUT | verified | `bin/identity/phase4_parent.py:697-699` | publication receipt and candidates audit view. |
| E068 | C_MODULES_CONFIG | ART_PHASE4_RECEIPTS | PUBLISHES | verified | `conf/modules.config:217-227` | phase4_*.json published as identity_phase4_*.json. |
| E069 | ART_PHASE4_GENERATION | ART_PHASE4_RECEIPTS | PUBLISHES | verified | `conf/modules.config:217-227` | only receipt/audit leaves the identity root. |
| E070 | C_ARCHEAFLOW_WORKFLOW | SW_ASSEMBLY_QC | CALLS | verified | `workflows/archeaflow.nf:717-827` | assembly QC stage. |
| E071 | C_ARCHEAFLOW_WORKFLOW | SW_GENOME_QC | CALLS | verified | `workflows/archeaflow.nf:717-827` | genome QC stage with DB inputs. |
| E072 | COND_GTDBTK_SKIP | P_GTDBTK | VALIDATES | verified | `subworkflows/local/genome_qc/main.nf:61-77` | GTDB-Tk optional. |
| E073 | SW_ASSEMBLY_QC | P_SEQKIT_STATS | CALLS | verified | `subworkflows/local/assembly_qc/main.nf:11-43` | assembly QC module. |
| E074 | SW_ASSEMBLY_QC | P_QUAST | CALLS | verified | `subworkflows/local/assembly_qc/main.nf:11-43` | assembly QC module. |
| E075 | SW_GENOME_QC | P_CHECKM2 | CALLS | verified | `subworkflows/local/genome_qc/main.nf:19-132` | genome QC module. |
| E076 | SW_GENOME_QC | P_KRAKEN2 | CALLS | verified | `subworkflows/local/genome_qc/main.nf:19-132` | genome QC module. |
| E077 | SW_GENOME_QC | P_GTDBTK | CALLS | verified | `subworkflows/local/genome_qc/main.nf:61-77` | optional genome QC module. |
| E078 | SW_QC | P_BUSCO | CALLS | verified | `subworkflows/local/qc/main.nf:30-219` | marker QC. |
| E079 | SW_QC | P_BARRNAP | CALLS | verified | `subworkflows/local/qc/main.nf:30-219` | marker QC. |
| E080 | P_BARRNAP | P_EXTRACT_16S | DATA_CHANNEL | verified | `modules/local/extract_16s/main.nf:1-213` | 16S extraction from rRNA GFF. |
| E081 | SW_QC | P_TRNASCAN | CALLS | verified | `subworkflows/local/qc/main.nf:30-219` | marker QC. |
| E082 | SW_QC | P_MULTIQC_RNA_QC | CALLS | verified | `subworkflows/local/qc/main.nf:98-102` | RNA custom content. |
| E083 | SW_QC | P_MERGE_QC | CALLS | verified | `subworkflows/local/qc/main.nf:109-120` | QC summary and pass/fail lists. |
| E084 | SW_QC | P_MULTIQC | CALLS | verified | `subworkflows/local/qc/main.nf:122-185` | runs only when real QC reports exist. |
| E085 | COND_QC_GATE | C_ARCHEAFLOW_WORKFLOW | VALIDATES | verified | `workflows/archeaflow.nf:881-975` | hard_gate restricts downstream genomes. |
| E086 | COND_ANNOTATION_TOGGLES | SW_FUNCTIONAL_ANNOTATION | VALIDATES | verified | `subworkflows/local/functional_annotation/main.nf:61-351` | annotation branches optional. |
| E087 | SW_FUNCTIONAL_ANNOTATION | P_PRODIGAL | CALLS | verified | `subworkflows/local/functional_annotation/main.nf:69-351` | runs when any annotation branch enabled. |
| E088 | P_PRODIGAL | P_DBCAN_GFF_NORMALIZE | DATA_CHANNEL | verified | `subworkflows/local/functional_annotation/main.nf:207-254` | GFF normalisation before dbCAN. |
| E089 | P_DBCAN_GFF_NORMALIZE | P_DBCAN | DATA_CHANNEL | verified | `subworkflows/local/functional_annotation/main.nf:207-254` | normalised GFF. |
| E090 | SW_FUNCTIONAL_ANNOTATION | P_EGGNOGMAPPER | CALLS | verified | `subworkflows/local/functional_annotation/main.nf:61-351` | optional annotation branch. |
| E091 | SW_FUNCTIONAL_ANNOTATION | P_INTERPROSCAN | CALLS | verified | `subworkflows/local/functional_annotation/main.nf:61-351` | optional container-only branch. |
| E092 | COND_COMPARATIVE_SKIP | SW_COMPARATIVE_GENOMICS | VALIDATES | verified | `workflows/archeaflow.nf:1280-1364` | comparative route optional. |
| E093 | P_EXTRACT_16S | P_SELECT_REPRESENTATIVE_16S | DATA_CHANNEL | verified | `workflows/archeaflow.nf:1296-1327` | 16S marker reduction. |
| E094 | P_SELECT_REPRESENTATIVE_16S | SW_COMPARATIVE_GENOMICS | DATA_CHANNEL | verified | `workflows/archeaflow.nf:1319-1322` | marker FASTA input. |
| E095 | SW_COMPARATIVE_GENOMICS | P_MASH_SKETCH | CALLS | verified | `subworkflows/local/comparative_genomics/main.nf:40-84` | Mash route. |
| E096 | P_MASH_SKETCH | P_MASH_PASTE | DATA_CHANNEL | verified | `subworkflows/local/comparative_genomics/main.nf:49-58` | sketches combined. |
| E097 | P_MASH_PASTE | P_MASH_DIST | DATA_CHANNEL | verified | `subworkflows/local/comparative_genomics/main.nf:49-58` | all-vs-all distances. |
| E098 | SW_COMPARATIVE_GENOMICS | P_FASTANI | CALLS | verified | `subworkflows/local/comparative_genomics/main.nf:40-84` | ANI route. |
| E099 | P_MAFFT | P_TRIMAL | DATA_CHANNEL | verified | `subworkflows/local/comparative_genomics/main.nf:60-84` | phylogeny route. |
| E100 | P_TRIMAL | P_IQTREE | DATA_CHANNEL | verified | `subworkflows/local/comparative_genomics/main.nf:60-84` | tree route. |
| E101 | C_ARCHEAFLOW_WORKFLOW | C_NETWORK_STAGE | CALLS | planned | `workflows/archeaflow.nf:1367-1382` | parameter exists but stage is not implemented. |
| E102 | SW_CANONICAL_DATA | P_CANONICAL_TABLES | CALLS | verified | `subworkflows/local/canonical_data/main.nf:69-199` | canonical build. |
| E103 | H_BUILDERS | P_CANONICAL_TABLES | CALLS | verified | `modules/local/canonical_tables/main.nf:202-409` | canonical transformation implementations. |
| E104 | P_CANONICAL_TABLES | H_VALIDATE_CANONICAL | VALIDATES | verified | `modules/local/canonical_tables/main.nf:434-489` | contract gate is final and non-zero exits fail run. |
| E105 | P_CANONICAL_TABLES | ART_CANONICAL_TABLES | PUBLISHES | verified | `conf/modules.config:153-161` | canonical/* published to outdir/canonical. |
| E106 | SW_CANONICAL_DATA | ART_GENOME_IDS | WRITES_OUTPUT | verified | `subworkflows/local/canonical_data/main.nf:83-114` | run identity universe. |
| E107 | C_MODULES_CONFIG | ART_PROVENANCE | PUBLISHES | verified | `conf/modules.config:274-293` | provenance.yml published with canonical data. |
| E108 | ART_CANONICAL_TABLES | P_CAZYME_REPORT | DATA_CHANNEL | verified | `workflows/archeaflow.nf:1442-1485` | five gating tables plus optional inputs. |
| E109 | COND_REPORT_TOGGLES | P_CAZYME_REPORT | VALIDATES | verified | `workflows/archeaflow.nf:1442-1485` | skip_report gate. |
| E110 | ART_CANONICAL_TABLES | SW_REPORTING | DATA_CHANNEL | verified | `workflows/archeaflow.nf:1498-1518` | canonical inputs to Atlas report. |
| E111 | SW_REPORTING | P_ATLAS_TABLES | CALLS | verified | `subworkflows/local/reporting/main.nf:34-61` | Atlas generation. |
| E112 | P_ATLAS_TABLES | ART_REPORTS | PUBLISHES | verified | `conf/modules.config:303-309` | atlas report and source manifest. |
| E113 | ART_NORMALIZED_HANDOFFS | SW_MAG_ASSEMBLY_FEEDBACK | DATA_CHANNEL | verified | `workflows/archeaflow.nf:605-693` | MAG bins can re-enter as genome FASTAs. |
| E114 | SW_MAG_ASSEMBLY_FEEDBACK | SW_MAG_FUNCSCAN_PLAN | DATA_CHANNEL | verified | `subworkflows/local/mag_assembly_feedback/main.nf:176-357` | one row per recovered bin. |
| E115 | SW_MAG_FUNCSCAN_PLAN | SW_FUNCSCAN_REQUEST | DATA_CHANNEL | verified | `workflows/archeaflow.nf:605-693` | second FUNCScan request wave. |
| E116 | A_ADAPTER_CONTRACT | A_REGISTRY | VALIDATES | unresolved | `../ArcheaFlow_adapter_dev/core/contracts/adapter_contract.yml:4-13`; `../ArcheaFlow_adapter_dev/core/registry.py:134-144` | lifecycle stage order wording conflicts with registry; registry implementation is authoritative. |
| E117 | C_NEXTFLOW_CONFIG | C_ARCHEAFLOW_WORKFLOW | VALIDATES | unresolved | `nextflow.config:15`; `nextflow.config:695-703` | Nextflow version declarations conflict (>=26.04.0 header vs !>=25.04.0 manifest). |
| E118 | C_NEXTFLOW_CONFIG | P_SOFTWARE_VERSIONS | CALLS | unresolved | `nextflow.config:659-662` | dead withName:'docker' selector matches no process. |
| E119 | P_CAPABILITY_PLANNER | C_ARCHEAFLOW_WORKFLOW | DATA_CHANNEL | unresolved | `modules/local/capability_planner/main.nf:38-47`; `workflows/archeaflow.nf:596-601` | module emits versions.yml but capability subworkflow/master do not mix it. |
| E120 | P_IDENTITY_REQUEST_DIGEST | P_SOFTWARE_VERSIONS | DATA_CHANNEL | unresolved | `modules/local/identity_request_digest/main.nf:23-25`; `workflows/archeaflow.nf:596-601` | Phase 2 digest versions not mixed into master. |
| E121 | P_IDENTITY_FINALIZE_SUBMISSION | P_SOFTWARE_VERSIONS | DATA_CHANNEL | unresolved | `modules/local/identity_finalize_submission/main.nf:24-28`; `workflows/archeaflow.nf:596-601` | Phase 2 finalize versions not mixed into master. |
| E122 | H_BUILD_GENOMIC_ATLAS | ART_REPORTS | VALIDATES | verified | `bin/builders/build_genomic_atlas.py:73-102` | source manifest staleness guard. |
| E123 | ART_CANDIDATE_MANIFEST | A_FUNCSCAN_ADAPTER | HANDOFF | unresolved | `docs/DATA_CONTRACTS.md:1760-1768`; `docs/ARCHITECTURE_MAP.md:214-226` | documented TIA handoff; no current DAG invocation or adapter consumer was found. |
| E124 | C_MODULES_CONFIG | ART_PIPELINE_INFO | PUBLISHES | verified | `conf/modules.config:163-272` | capability, version and identity receipts. |
| E125 | C_NEXTFLOW_CONFIG | ART_PIPELINE_INFO | PUBLISHES | verified | `nextflow.config:706-722` | timeline/report/trace/DAG. |

## External dependencies

| Dependency | Kind | Required when | Owner / configured by | Status | Evidence |
|---|---|---|---|---|---|
| Nextflow runtime | runtime/config | always | nextflow.config manifest and profiles | unresolved | `nextflow.config:15`; `nextflow.config:695-703` |
| archeaflow_identity 1.1.0 on Python 3.12.4 | python wheel/runtime | adapters/identity enabled | identity_python and workflow preflight | implemented+verified | `workflows/archeaflow.nf:371-389`; `identity/pyproject.toml:6-7` |
| adapter repository checkout | external repo | skip_adapters=false | adapter_root | implemented+verified | `nextflow.config:80-97`; `modules/local/adapter_dispatch/main.nf:119-127` |
| nf-core/mag 5.5.0 | external pipeline | MAG capability dispatched | adapter registry / external_pipelines.yml | implemented-not-independently-verified | `../ArcheaFlow_adapter_dev/configs/external_pipelines.yml:1-11` |
| nf-core/funcscan 4.0.0 | external pipeline | amp/arg/bgc capability dispatched | adapter registry / external_pipelines.yml | implemented-not-independently-verified | `../ArcheaFlow_adapter_dev/configs/external_pipelines.yml:1-11` |
| nf-core/taxprofiler 2.0.1 | external pipeline | taxonomic profiling dispatched | adapter registry / external_pipelines.yml | implemented-not-independently-verified | `../ArcheaFlow_adapter_dev/configs/external_pipelines.yml:1-11` |
| checkm2_db / gtdbtk_db / kraken2_db / busco_lineage / dbcan_db / eggnog_db / interproscan_db | reference databases | corresponding tool enabled | params + database_specs + profiles | unresolved | `nextflow.config:322-340`; `main.nf:44-62` |
| Host Python 3.11 + pandas 2.2 + PyYAML 6.0 | runtime/library | container profiles disable conda for Python-only processes | environment.yml declarations and module preflights | unresolved | `modules/local/canonical_tables/main.nf:161-184`; `modules/local/merge_qc/main.nf:45-65` |
| Container engines (Docker/Singularity/Apptainer/conda/mamba) | execution profile | selected profile | nextflow.config profiles | implemented+verified | `nextflow.config:364-420` |
| BioContainers tool images | container | corresponding process runs | module directives | unresolved | `modules/local/checkm2/main.nf:5-10`; `modules/local/kraken2/main.nf:5-10`; `modules/local/software_versions/main.nf:25-33` |
| InterProScan official container with DB bind mount | container/database | skip_interproscan=false | module directives and ext.interproscan_data_dir | implemented+verified | `modules/local/interproscan/main.nf:54-62`; `conf/modules.config:99-120` |
| qc_thresholds.yml / multiqc_config.yml | config asset | QC and MultiQC run | params defaults | implemented+verified | `nextflow.config:337-345`; `assets/qc_thresholds.yml:1-18` |
| FUNCScan AMP/ARG/BGC model and DB params | reference models/databases | FUNCScan capabilities dispatched | params.funcscan_* | unresolved | `nextflow.config:250-288` |
| TaxProfiler Kraken2/Bracken DB directory | reference database | TaxProfiler dispatched | params.taxprofiler_* | unresolved | `nextflow.config:290-320`; `subworkflows/local/taxprofiler_request/main.nf:154-217` |

## Outputs and publication

| Output | Authority | Producer | Final destination | Status | Evidence |
|---|---|---|---|---|---|
| ${outdir}/canonical/* | authoritative | CANONICAL_TABLES | canonical dataset | implemented+verified | `conf/modules.config:153-161` |
| ${outdir}/canonical/provenance.yml | authoritative run provenance | PROVENANCE | canonical dataset | implemented+verified | `conf/modules.config:274-293` |
| ${outdir}/pipeline_info/identity_submission_envelope.json | report/audit copy | IDENTITY_FINALIZE_SUBMISSION | pipeline_info | implemented+verified | `conf/modules.config:163-181` |
| ${outdir}/identity/phase3/* | report copy of identity-owned data | IDENTITY_FINALIZE_PHASE3 | identity/phase3 + pipeline_info | implemented+verified | `conf/modules.config:183-206` |
| <identity_root>/v1/phase4/generations/<id> and CURRENT | authoritative | publish_generation | isolated identity root | implemented+verified | `bin/identity/phase4_publisher.py:1330-1423` |
| ${outdir}/pipeline_info/identity_phase4_*.json | report/audit copy | IDENTITY_PUBLISH_PHASE4 | pipeline_info | implemented+verified | `conf/modules.config:217-227` |
| ${outdir}/adapter/** | intermediate transport bundle | ADAPTER_DISPATCH + ADAPTER_RESULT_CONSUMER | adapter | implemented+verified | `conf/modules.config:241-264` |
| ${outdir}/pipeline_info/software_versions*.yml | run software record | SOFTWARE_VERSIONS | pipeline_info | implemented+verified | `conf/modules.config:266-272` |
| ${outdir}/report/cazyme_report.html | derived report | CAZYME_REPORT | report | implemented+verified | `conf/modules.config:279-285` |
| ${outdir}/atlas/* | derived report | ATLAS_TABLES | atlas | implemented+verified | `conf/modules.config:303-309` |
| ${outdir}/pipeline_info/execution_* and pipeline_dag_* | run audit | Nextflow reports | pipeline_info | implemented+verified | `nextflow.config:706-722` |
| candidate_manifest.json | documented TIA handoff | build_candidate_manifest.py (not wired) | unresolved | unresolved | `docs/DATA_CONTRACTS.md:1760-1768`; `bin/builders/build_candidate_manifest.py:1-44` |

## Coverage summary

- Components: 112
- Connections: 125
- Production subworkflows: 17
- Production module processes: 38
- External dependencies: 14
- Output contracts: 12
