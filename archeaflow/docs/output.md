# ArcheaFlow: Output

**Current as of 2026-08-22**, describing the output of a real
`-profile real,docker` run on five genomes.

## Overview

Results are written under `--outdir` in the layout below. Paths reflect
`conf/modules.config` as it actually is, not an idealised structure.

```
results/
├── canonical/                  <- the dataset ArcheaFlow exists to produce
├── qc/                         <- assembly & genome QC, per tool
├── genome_qc/                  <- completeness, taxonomy, contamination
├── annotation/                 <- gene prediction & functional annotation
├── adapter/                    <- per-dispatch adapter requests, results, handoffs
├── comparative_genomics/       <- distances (and phylogenomics, when available)
├── multiqc/                    <- aggregated QC report
└── pipeline_info/              <- provenance, traces, software versions
```

Directories appear only when the corresponding stage ran. An absent directory
means the stage was skipped — not that it produced nothing.

---

## `canonical/` — the canonical dataset

Eight TSV tables. These are the pipeline's real product: identity-stable,
provenance-carrying, deterministic, and the input to any downstream structural
or mechanistic analysis. Full schemas in
[`DATA_CONTRACTS.md`](DATA_CONTRACTS.md).

| File | One row per | Key columns |
|---|---|---|
| `genome_table.tsv` | genome | assembly length, N50, GC%, completeness, contamination |
| `gene_table.tsv` | gene | `genome_id`, `gene_id`, contig, start/end, strand |
| `protein_table.tsv` | protein | `protein_id`, **`sequence`**, **`sequence_sha256`**, `sequence_length`, `canonicalisation_version` |
| `taxonomy_table.tsv` | genome | full GTDB lineage, ANI, classification method |
| `qc_table.tsv` | genome | `mimag_quality`, `pass`, CheckM2/BUSCO/Kraken2/rRNA/tRNA evidence |
| `cazyme_table.tsv` | CAZyme hit | `cazyme_family`, `cazy_class`, `subfamily`, substrate, evidence |
| `cazyme_matrix.tsv` | genome | one column per CAZyme family, counts |
| `substrate_matrix.tsv` | genome | one column per predicted substrate, counts |

Every table carries `source_tool`, `parser` and `parser_version`, so any value
can be traced to the tool and parser version that produced it.

**Joining them.** `genome_id` joins everything; `(genome_id, gene_id)` joins
genes, proteins and CAZymes. `protein_id` equals `gene_id` by construction —
Prodigal's protein FASTA and GFF use the same identifier.

**On `sequence_sha256`.** SHA-256 of the canonical sequence, letting a
downstream consumer verify independently that the protein it is analysing is
exactly the one ArcheaFlow annotated. Canonicalisation is whitespace removal,
uppercasing, and removal of a single terminal `*`. An internal stop codon or an
illegal residue fails the run rather than being repaired.

**On `pass` in `qc_table.tsv`.** This is policy, not a derivation from
`mimag_quality`: true when the band appears in `gate.pass_bands` in
`assets/qc_thresholds.yml` (default: `high_quality`, `medium_quality`). It
answers "should this genome be analysed?", which is a different question from
"what MIMAG band is it?".

---

## `qc/` and `genome_qc/` — quality control

| Path | Tool | Contents |
|---|---|---|
| `qc/seqkit/` | SeqKit | assembly summary statistics |
| `qc/quast/` | QUAST | `report.tsv`, `transposed_report.tsv`, `report.html` |
| `qc/busco/` | BUSCO | `short_summary.*.txt` per genome |
| `qc/barrnap/` | Barrnap | rRNA feature GFF |
| `qc/trnascan/` | tRNAscan-SE | per-tRNA predictions |
| `qc/extract_16s/` | ArcheaFlow | `<sample>.16S.fasta` — extracted 16S rRNA sequences, one record per copy, headers `<sample>_16S_<n> <contig>:<start>-<end>(<strand>)`. **Not currently published** — `conf/modules.config` has no `EXTRACT_16S` block, so these exist in `work/` but never reach `--outdir` |
| `qc/summary/` | ArcheaFlow | `qc_summary.tsv`/`.xlsx`/`.json`, `passed_genomes.tsv`, `failed_genomes.tsv` |
| `genome_qc/checkm2/` | CheckM2 | `quality_report.tsv` (completeness, contamination) |
| `genome_qc/gtdbtk/` | GTDB-Tk | `classify/gtdbtk.*.summary.tsv`, trees, MSAs |
| `genome_qc/kraken2/` | Kraken2 | per-genome classification report |

`qc/summary/passed_genomes.tsv` is what `--qc_gate_mode hard_gate` reads to
decide which genomes continue.

---

## `annotation/`

| Path | Tool | Contents |
|---|---|---|
| `annotation/prodigal/` | Prodigal | `.faa` proteins, `.gff` gene coordinates |
| `annotation/dbcan/` | dbCAN | `<sample>/overview.tsv`, `substrate_prediction.tsv`, `cgc_standard_out.tsv`, `total_cgc_info.tsv`, `cgc.gff`, `diamond.out.sulfatlas` |
| `annotation/eggnog/` | eggNOG-mapper | `.emapper.annotations` |
| `annotation/interproscan/` | InterProScan | `.interproscan.tsv`, `.interproscan.gff3` |

These are the tools' native outputs, published unmodified. The parsed,
identity-resolved forms are in `canonical/`.

**Three dbCAN 5.1.2 filenames worth knowing before you write anything that
globs this directory**, because each differs from what older documentation
(including dbCAN's own) implies:

- `overview.tsv`, not `overview.txt` (the 4.x name).
- `diamond.out.sulfatlas`, not `.sulfatase`. Three separate legacy scripts each
  guessed a different wrong spelling here and would have silently reported zero
  sulfatases.
- `cgc_standard_out.tsv` + `total_cgc_info.tsv` + `cgc.gff`, **not**
  `cgc_standard_out_summary.tsv`, which does not exist in 5.1.2.

An empty `CGC.faa` and a header-only `cgc_standard_out.tsv` mean the genome has
no CAZyme gene clusters — a real biological result, not a failed run.

---

## `adapter/`

Each adapter dispatch is published in its own deterministic directory:

```
adapter/<adapter>/<run_id>-<hash8>/
├── execution_request.yml
├── adapter_result.yml
├── versions.yml
├── adapter_result_validated.yml
├── artifacts.yml
├── normalized_identity.tsv
└── normalized_handoffs/
```

`<run_id>` is sanitized to a safe path component and `<hash8>` is the first
eight hex characters of SHA-256 over the raw adapter name, a NUL byte, and the
raw run ID. The hash keeps distinct run IDs that sanitize to the same
component, and distinct adapter names that sanitize to the same component, in
separate directories. Sanitized adapter and run-ID components are capped at
200 characters so the final `-<hash8>` name stays within filesystem limits.
MAG-derived FUNCScan dispatches use the separate `funcscan-mag-` run-ID
namespace, so they cannot collide with the initial `funcscan-` dispatch.
Dispatch and consumer both publish into this one directory, so the
request/result/versions and the validated artifacts/handoffs land together
without overwriting another dispatch.

---

## `comparative_genomics/`

| Path | Tool | Contents |
|---|---|---|
| `comparative_genomics/mash/` | Mash | sketches and pairwise distances |
| `comparative_genomics/fastani/` | FastANI | pairwise ANI |
| `comparative_genomics/mafft/` | MAFFT | `16S_rRNA.aln.fasta` |
| `comparative_genomics/trimal/` | trimAl | `16S_rRNA.trimal.fasta` (+ optional HTML) |
| `comparative_genomics/iqtree/` | IQ-TREE | `16S_rRNA.treefile`, `.iqtree`, `.log` |

The phylogenetic track runs on **16S rRNA markers** extracted by
`BARRNAP → EXTRACT_16S` in the QC stage. A multi-locus protein supermatrix is
not implemented, so this is a single-locus species tree, not phylogenomics —
size your conclusions accordingly.

**Read the distance outputs with their resolution limits in view.** Mash
saturates on divergent pairs: at the configured sketch size of 10 000, three
different cross-genus pairs in the reference fixture return effectively the
same distance from ~49 shared hashes, which is sketch saturation rather than
biology. FastANI below roughly 80% is outside its documented reliable range —
cross-genus pairs in the fixture sit at ~77%. The within-genus pair
(*H. volcanii* vs *H. mediterranei*: Mash 0.1455 at 241/10 000, FastANI 84.4%)
is the only comparison inside both tools' reliable band.

**IQ-TREE support values need one caveat.** Byte-identical 16S copies produce
IQ-TREE's minimum branch lengths (1e-6) and a meaningless low UFBoot value at
the split between them — an artifact of identical input, not a weak inference.
Never quote such a value without that explanation.

---

## `pipeline_info/`

| File | Contents |
|---|---|
| `software_versions.yml` | Tool versions from the processes that actually ran |
| `software_versions_mqc.yml` | The same, formatted for MultiQC |
| `execution_report_*.html` | Nextflow's run report |
| `execution_timeline_*.html` | Task timeline |
| `execution_trace_*.txt` | Per-task resource usage |
| `pipeline_dag_*.html` | Workflow DAG |

**`software_versions.yml` records only what executed.** A skipped process
contributes no entry. A `-stub-run` is stamped `execution: stub` with a warning,
because stub blocks emit version strings without running the tool — so the file
can never be mistaken for evidence of a real run.

```yaml
run:
  pipeline: archeaflow
  pipeline_version: 0.1.0-dev
  nextflow_version: 25.04.0
  container_engine: docker
  execution: real
processes:
  ARCHEAFLOW:FUNCTIONAL_ANNOTATION:PRODIGAL:
    prodigal: 2.6.3
```

---

## `multiqc/`

Aggregated report across QUAST, Kraken2, BUSCO and the ArcheaFlow QC summary.
MultiQC is used for **aggregation and presentation only** — no metric shown
there is computed by MultiQC itself, and the canonical tables are authoritative.
QC-stage only: it runs before annotation, comparative and canonical stages
exist, so it cannot show them.

## `atlas/`

End-of-run Genomic Atlas (`atlas_report.html`, plus a content-hashed
`atlas_source_manifest.json`) rendered from the canonical tables by
`bin/builders/build_genomic_atlas.py`: run overview and provenance, MAG
inventory and quality, a completeness-vs-contamination figure, per-MAG gene
and protein inventory, taxonomy, per-Bin FUNCScan screening counts,
comparative genomics and data coverage. MAGs are shown as `Bin n` in
natural-numeric order. An absent source is an explicit labelled status panel,
never an empty plot or a zero. The report is bound to the data it was
rendered from (`--check-stale` verifies it, including the builder version).
Skipped with `--skip_atlas`. The CAZyme report keeps sole ownership of the
CAZyme/sulfatase/substrate/CGC detail — the atlas links to
`../report/cazyme_report.html` when that report is part of the run, never
duplicates it.
