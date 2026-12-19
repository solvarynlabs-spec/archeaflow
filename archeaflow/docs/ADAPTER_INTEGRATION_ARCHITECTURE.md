# Adapter Integration Architecture

Status: architecture freeze. No production workflow wiring yet.

This document specifies how ArcheaFlow will orchestrate its native analysis stages
together with the child capability adapters MAG05 (nf-core/mag) and FUNCScan
(nf-core/funcscan) without losing existing functionality and without duplicating
biological computation.

Source of truth: each claim cites the repository file it is read from. The adapters
live in a separate checkout (`~/Desktop/ArcheaFlow_adapter_dev`); the parent is this
repository. `params.adapter_root` locates that checkout at runtime.

## 1. Architecture

ArcheaFlow is the parent orchestrator, semantic authority, canonical-data owner and
reporting owner. MAG05 and FUNCScan are child capability providers, not replacement
pipelines.

Current parent pipeline (`workflows/archeaflow.nf`):

```
INPUT VALIDATION -> QC -> FUNCTIONAL ANNOTATION -> COMPARATIVE GENOMICS -> CANONICAL DATA -> CAZYME REPORT
                             (Prodigal, dbCAN, eggNOG, InterProScan)   (Mash/FastANI + 16S tree)
```

What the parent natively provides today, by evidence:

- Assembly QC: QUAST, SeqKit stats (`subworkflows/local/assembly_qc`).
- Genome QC and MIMAG reporting: CheckM2, optional GTDB-Tk, Kraken2, BUSCO, Barrnap,
  tRNAscan-SE, merged via MERGE_QC (`subworkflows/local/genome_qc`, `subworkflows/local/qc`).
- QC gating: `qc_gate_mode` `report_only`/`hard_gate`; gate joins on `passed_genomes.tsv`
  (`workflows/archeaflow.nf`).
- Gene prediction once per genome: Prodigal (`modules/local/prodigal`).
- Functional annotation: dbCAN (pinned `dbcan=5.1.2`), eggNOG-mapper, InterProScan
  (`subworkflows/local/functional_annotation`, `modules/local/dbcan`).
- Comparative genomics: Mash + FastANI, plus 16S MAFFT/TrimAl/IQ-TREE
  (`subworkflows/local/comparative_genomics`).
- Canonical layer: 20 builders in `bin/builders/` produce the canonical tables
  (genome, taxonomy, qc, gene, protein, cazyme, cazyme matrix, sulfatase, sulfatase
  matrix, CGC gene/annotation/summary matrices, substrate matrix, ssu heterogeneity,
  proteome tables, comparative tables, candidate manifest).
- Reporting: CAZYME_REPORT HTML, software provenance and run provenance
  (`modules/local/cazyme_report`, `modules/local/provenance`).

What the parent does NOT natively provide today: raw-read QC and trimming, genome
assembly, MAG/binning, MAG identity and bin-based taxonomy (GTDB-Tk runs on
assemblies, not bins), and the AMP / ARG / BGC detection families.

Adapter seam today: `modules/local/adapter_dispatch` (the ONLY ArcheaFlow-to-adapter
boundary), `subworkflows/local/adapter_integration` (unwired into the DAG), and the
declared parameters `adapter_root` (null default) and `skip_adapters` (true default)
in `nextflow.config`.

## 2. Capability ownership

Legend for validation status: `REAL` = exercised against real pipeline outputs;
`PLAN` = declared in the adapter contract/parameters; `NONE` = absent.

| Capability | Parent owner | MAG05 | FUNCScan | Proposed primary owner | Validation evidence |
|---|---|---|---|---|---|
| Input identity | samplesheet CSV -> `genome_id`/`sample_id` (`INPUT_VALIDATION`) | `sample_id` assigned, never inferred (`normalizer.py`) | `sample_id` per input | Parent assigns, all consume | Parent REAL; adapters REAL (unit/integration) |
| Raw-read QC/trimming | NONE | nf-core/mag shortread QC (fastp), clipping, adapter trimming | — | MAG05 (raw-read case only) | PLAN (pipeline help verified) |
| Assembly | NONE (only assembly QC) | SPAdes, MEGAHIT, Flye, metaMDBG, SPAdesHybrid | — | MAG05 | PLAN; MAG real smoke run FAILED |
| MAG/binning | NONE | MetaBAT2, MaxBin2, CONCOCT, Comebin, MetaBinner, SemiBin2 | — | MAG05 | PLAN; real bins recorded (2 SPAdes-SemiBin2 unrefined) |
| Bin QC | NONE | BUSCO completeness + CheckM2/GUNC contamination | — | MAG05 | REAL for BUSCO on recorded bins; MetaBAT2 bins unassessed |
| Taxonomy (bin-level GTDB) | NONE | nf-core/mag GTDB-Tk (R232 default) | — | MAG05 | PLAN; real taxonomy recording empty in smoke run |
| Taxonomy (assembly/QC) | GTDB-Tk + Kraken2 + BUSCO on assemblies | — | — | Parent | REAL |
| AMP | NONE | — | AMPcombi, MACREL, HMMsearch | FUNCScan | REAL (2-sample funcscan run produced amp features) |
| ARG | NONE | — | fARGene, DeepARG (HMM model param) | FUNCScan | REAL (2-sample funcscan run produced arg features) |
| BGC | NONE | — | GECCO/eMoLIP | FUNCScan | DECLARED/dir-gated (STATE-based, no real run proof) |
| CAZyme | dbCAN 5.1.2 -> canonical cazyme tables | — | dbCAN via funcscan (dbCAN-DB param) | Parent (authoritative) | Parent REAL; FUNCScan NOT validated against parent contract |
| Substrate prediction | dbCAN-sub -> `substrate_matrix` | — | dbCAN-sub inside cazyme stage (`--dbcan_skip_substrate`) | Parent (authoritative) | Parent REAL; FUNCScan NOT validated |
| Sulfatase | dbCAN 5.1.2 -> `sulfatase_table`/matrix | — | (dbCAN stage umbrella; sulfatase requires separate validation) | Parent (authoritative) | Parent REAL; FUNCScan NONE/untested |
| CGC | dbCAN GFF -> `cgc_gene`/annotation/summary matrices | — | dbCAN CGC inside cazyme stage (`--dbcan_skip_cgc`) | Parent (authoritative) | Parent REAL; FUNCScan NOT validated; dual-ID hazard open |
| Canonicalization | `CANONICAL_DATA` builders (native files only) | MAG normalize -> canonical MAG layout (assembly/bins/qc/taxonomy, NOT parent tables) | AMP/ARG/BGC normalized records -> `amp_table`/`arg_table`/`bgc_table` (2G-C); CAZyme/substrate/CGC excluded | Parent owns tables; adapters supply records/artifacts | Partial |
| Final reporting | CAZYME_REPORT + provenance | — | — | Parent | REAL |

Every row above is read from the cited adapter files, not from pipeline names.
Capabilities marked PLAN become REAL only after a real run is recorded and parsed.

## 3. Input topology

Case A — raw reads to MAGs:

```
raw reads (R1+R2, optionally long reads)
    -> ADAPTER_DISPATCH(mag)
    -> MAG05 (QC + assembly + binning + binQC + taxonomy)
    -> normalized assembly/<sample>/<sample>.contigs.fa
    -> normalized bins/<sample>/<mag_id>.fa
    -> ArcheaFlow downstream reuses the ASSEMBLY (Case B path)
```

MAG05 runs only when the parent supplies a raw-reads request with real reads.
Rules (from adapter contracts plus the non-duplication rule):

- A raw-reads request must name `short_reads_1` and, when preceding reads exist,
  `short_reads_2`; R1 without R2 and without long reads is a request error.
- The parent never fabricates reads. MAG05 is never forced into the
  FASTA-only contract; it is named only by raw-read requests.
- The MAG05 assembly (or its MAGs) becomes reusable input; downstream stages must not
  rebuild it.

Case B — already-assembled FASTA:

```
assembled FASTA (native or MAG05-produced)
    -> parent INPUT_VALIDATION / FUNCTIONAL_ANNOTATION (native path)
    -> FUNCScan (only the capabilities parent does not own: AMP/ARG/BGC)
```

When the FASTA is ArcheaFlow's own assembly (native QC/annotation flow), FUNCScan is
invoked for missing capabilities only (see section 7).

## 4. Adapter invocation boundary

One seam only: the `ADAPTER_DISPATCH` module runs a child process

```
python3 -m core.cli run --adapter <name> --request execution_request.yml
    --result adapter_result.yml
```

file-wire contract: `execution_request.yml` in, `adapter_result.yml` out
(`modules/local/adapter_dispatch/main.nf`). `params.adapter_root` supplies the
`PYTHONPATH` prefix; `params.skip_adapters` is the future DAG gate. The process never
imports adapter Python and never fabricates an outcome.

Request (registry `AdapterRequest`): `run_id`, `adapter`, `inputs`, `parameters`,
`execution` (profile, work_dir, outdir, resume, staging_mode, container_engine,
extra_nextflow_args).

Result envelope (`adapter_result.yml` via `core/registry.py`): `adapter`,
`pipeline`, `pipeline_version`, `run_id`, `adapter_status` OK/ERROR,
`execution_status` SUCCESS/FAILED, `exit_code`, `command`, `outdir`, `work_dir`,
`outputs`, `warnings`, `errors`, `metadata` (run metadata path, manifest, plan,
describe summary), `lifecycle` map of the nine contract stages.

Lifecycle stage states: SUCCESS / FAILED / NOT_IMPLEMENTED / NOT_REACHED. Missing
stages are recorded honestly, never silently treated as done. `validate_outputs` and
`register_provenance` are currently NOT_IMPLEMENTED for both adapters; mag implements
`normalize_outputs`, funcscan does not.

Exit codes: 0 = handled and OK; 1 = handled but ERROR (envelope still written, task
fails); 2 = request error (no envelope).

## 5. Output / normalization boundary

Native adapter outputs are NOT canonical ArcheaFlow records.

- FUNCScan outputs (`adapter_result.yml.outputs.functional_feature`): per
  amp/arg/bgc/cazyme, a record `{state, path, files}` where state is SUCCESS /
  NO_HITS / SKIPPED / FAILED. This is a directory-state parse, not canonical
  features.
- MAG05 outputs: canonical MAG layout under `outdir/normalized/`
  (`adapters/mag/normalizer.py` records layout):
  - `assembly/<sample>/<sample>.contigs.fa`
  - `bins/<sample>/<mag_id>.fa`
  - `qc/<sample>/<mag_id>_qc.tsv` (`mag_id`, `completeness`, `contamination`)
  - `taxonomy/<sample>/gtdbtk.ar122.summary.tsv` + `taxonomy_metadata.yml`
  - `run_manifest.yml` (`samples`, `mags`, optional `taxonomy`)
  plus `parse_mag_outputs` results: per-MAG `{assembly, mag, quality, taxonomy}`.

What enters CANONICAL_DATA today: the FUNCScan AMP/ARG/BGC handoff and the
MAG05 v1.1 handoff. `adapter_result_consumer` transports normalized FUNCScan
handoffs (validated, SUCCESS-envelope only) into `CANONICAL_DATA`'s
`funcscan_handoffs` staging, where `build_funcscan_tables.py` registers them
into `amp_table`/`arg_table`/`bgc_table` behind explicit adapters-enabled
flags (stage 2G-C). The MAG05 v1.1 handoff (manifest version "1.1" plus a
`mags` list) travels the same transport into `mag_handoffs` staging, where
`build_mag_table.py` registers it into `mag_table.tsv` (MAG05-C). The native
canonical builders still consume only parent outputs; a v1.0-era MAG handoff
is validated but not transported, and MAG01/MAG03-style parent-side binning
remains outside parent tables.

Readiness classes:

- ready now: FUNCScan AMP/ARG/BGC records -> canonical tables (2G-C).
- ready now: MAG05 v1.1 binned genomes -> mag_table (MAG05-C).
- requires normalization: FUNCScan CAZyme/substrate/CGC (NOT_IMPLEMENTED at the
  adapter), MAG QC and taxonomy records (MAG layout exists but is not
  parent-table-shaped).
- requires real validation: FUNCScan CAZyme/substrate/CGC (see sections 8-9), MAG
  taxonomy (real taxonomy recording empty), MAG binners other than the recorded
  SPAdes-SemiBin2 pair, and the real-run figures the 2G-C tables still lack
  (validated on module/unit fixtures only so far).
- blocked: any FUNCScan CAZyme-derived canonical row (blocker D).

## 6. Identity rules

- The parent's `sample_id`/`genome_id` are the canonical identities. Adapter request
  `inputs.sample_id` must equal the parent identity for that logical input.
- MAG05 identity is assigned, never inferred: `sample_id` from the request, bin
  identity from the native contig map; `mag_id` becomes the canonical bin genome
  identity.
- FuncScan identity: `sample_id` from each request input.
- The parent side of the seam rewrites request input paths to staged basenames;
  role identity (which file is R1/R2/assembly) is decided by the parent and passed
  verbatim, never re-inferred from filenames.
- Unique-run identity: `run_id` from the parent; provenance registration is
  NOT_IMPLEMENTED at the adapters (see section 11 gate G5).

## 7. Duplicate-execution rule

A biological capability is executed once per logical input unless there is a
documented technical reason for separate execution.

Operational reading:

- If ArcheaFlow already produces CAZyme, substrate, sulfatase or CGC data for an
  input, the FUNCScan cazyme stage is not automatically executed for that input.
- If FUNCScan supplies AMP/ARG/BGC and ArcheaFlow does not, those FUNCScan stages
  may be invoked for that input.
- If MAG05 produces an assembly that downstream stages need, downstream stages reuse
  that assembly; they do not re-assemble.
- If an input already has parent annotation results, the parent annotation path is
  not repeated via an adapter.

The capability planner (D1/D2) is the single decision layer for adapter
capability selection: it decides from capabilities and results, not from
pipeline names — `bin/capability_planner.py` + `subworkflows/local/capability_planning`.

## 8. CAZyme / CGC / sulfatase ownership policy

- ArcheaFlow CAZyme: existing authoritative path (dbCAN 5.1.2 -> canonical cazyme
  tables + report). Unchanged.
- ArcheaFlow sulfatase: existing authoritative path. Unchanged.
- ArcheaFlow CGC: existing authoritative path (dbCAN GFF -> cgc_gene and matrices).
  Unchanged.
- FUNCScan CAZyme stays NOT AUTHORITATIVE until its real CAZyme outputs are validated
  against the ArcheaFlow canonical cazyme contract. Same for FUNCScan substrate and
  FUNCScan CGC.
- The CGC dual-identity hazard (a CGC produced by two different dbCAN invocations is
  not automatically the same CGC) stays an open decision; deduplication must resolve
  identity explicitly before any FUNCScan CGC row could enter `cgc_gene`.

## 9. dbCAN policy

- The parent pins dbCAN 5.1.2 (`modules/local/dbcan/environment.yml`); the module CLI
  and tests describe 5.1.2 behaviour explicitly.
- The standard comparable dbCAN version for validating FUNCScan CAZyme against the
  parent contract is 5.2.9.
- Same dbCAN version does not automatically imply semantic equivalence: results are
  compared row-by-row against the parent cazyme contract (family, subfamily,
  n_tools, evidence, consensus, conflict), not by tool name.
- Until that comparative validation has a recorded result, FUNCScan CAZyme,
  substrate and CGC outputs remain outside CANONICAL_DATA.

## 10. Implementation sequence

Evidence-based order; the old milestone labels are kept for continuity but the order
is re-derived from dependencies (a stage must not be built before its inputs exist).

1. 2C — Wire `ADAPTER_INTEGRATION` into `workflows/archeaflow.nf` behind
   `!skip_adapters`. Requires: current params (done in 2B), the seam (done), and an
   empty request channel so the default (skip_adapters=true) changes nothing.
2. 2E — MAG05 raw-read path: parent raw-read intake (input validation channel for
   reads; the current samplesheet schema is FASTA-path only), request construction,
   staged R1/R2 transport (done), normalized assembly/MAG reuse into the FASTA path.
3. 2F — FUNCScan missing-capability path: invoke AMP/ARG/BGC only per input with no
   parent result. ArcheaFlow has no native AMP/ARG/BGC owner, so invocation is gated
   on capability planner presence. Deliver FUNCScan `normalize_outputs` converting
   feature dirs into parent-record shape before any canonicalization.
4. 2G — Normalization convergence: map MAG normalized layout onto the parent genome /
   qc / taxonomy / candidate-manifest table contracts; wire adapter record streams
   (post-normalization) into CANONICAL_DATA behind explicit adapters-enabled flags.
5. 2D — Capability planner (DELIVERED, D1/D2): minimal plan from requested
   capabilities, available parent results, available adapter capabilities,
   identity/context; enforces the duplicate-execution rule (always ON,
   independent of plan shape).
6. Canonical handoff (within 2G) + ERROR gating: consumers read
   `adapter_status`; ERROR envelopes never feed canonical tables.
7. End-to-end validation: fake-runner boundary tests per capability, then recorded
   real runs (see gates).

Rationale for reordering: the planner (2D) must know which parent results exist before
deciding FUNCScan invocation, so the parent results registry (2C/2G) precedes it;
FUNCScan normalization (step 3) must precede any canonicalization because normalize
is the only honest path into tables.

## 11. Validation gates

- G1 — Config: `nextflow config` parses; schema validates under draft 2020-12.
- G2 — Boundary: `ADAPTER_DISPATCH` + `ADAPTER_INTEGRATION` nf-tests stay green with
  and without `adapter_root`/`skip_adapters` overrides.
- G3 — No-regression: existing parent nf-tests and pytest (builders/parsers) green in
  the 2C/2E/2F wiring milestones.
- G4 — Escape: with `skip_adapters=true`, running the production workflow produces a
  byte-identical DAG to the pre-adapters commit (stub-run comparison).
- G5 — Provenance: `register_provenance` implemented for each adapter before its
  outputs are canonicalized; envelope run metadata flows to parent provenance.
- G6 — CAZyme comparability: a recorded comparative run (FUNCScan dbCAN 5.2.9-baseline
  vs parent 5.1.2) against the parent cazyme contract; only then may FUNCScan CAZyme
  become authoritative-adjacent.
- G7 — Real end-to-end: recorded MAG05 and FUNCScan runs replay through the boundary
  and their normalized outputs satisfy the canonical contracts (single-run smoke, no
  biological claim made).

## Blockers

- B1 (CAZyme/substrate/CGC): FUNCScan versions not real-validated against parent
  contract; dbCAN 5.1.2 vs 5.2.9 drift unmeasured; gates G6.
- B2 (MAG05): no completed real MAG05 run recorded (prior real smoke failed before
  completion); taxonomy and non-recorded binners unvalidated.
- B3 (resolved, 2G): FUNCScan `normalize_outputs` implemented; validated
  normalized records are registered canonically as AMP/ARG/BGC (stage 2G-C).
- B4: `validate_outputs` and `register_provenance` NOT_IMPLEMENTED for both adapters.
- B5: parent has no raw-reads input-validation path (FASTA-only samplesheet).
- B6 (resolved, D1/D2): capability planner exists (`bin/capability_planner.py`);
  CAPABILITY_PLANNING plans one decision set per run and MAG05_REQUEST /
  FUNCSCAN_REQUEST consume the decisions, so ownership-vs-availability,
  prerequisites/context and the duplicate-execution rule live in one tested
  place. Assembly-level taxonomy stays ArcheaFlow-owned; MAG05 bin-level
  taxonomy is out of scope at this boundary.