# ArcheaFlow

**Comparative & evolutionary genomics of haloarchaeal CAZyme/sulfatase repertoires**

[![Nextflow](https://img.shields.io/badge/nextflow-%E2%89%A525.04.0-23aa62.svg)](https://www.nextflow.io/)
[![run with docker](https://img.shields.io/badge/run%20with-docker-0db7ed.svg)](https://www.docker.com/)
[![run with singularity](https://img.shields.io/badge/run%20with-singularity-1d355c.svg)](https://sylabs.io/docs/)

---

## Status — read this first

**ArcheaFlow is `0.1.0-dev` and has not yet completed a validated end-to-end
run against real tools and real databases.** It is not ready for production
analysis. See `docs/FINAL_CORE_RELEASE_AUDIT.md` for the full readiness
assessment, including what has been verified and what has not.

Two things are known to be outstanding and will affect any real run:

- **dbCAN** — the module's command line does not match its pinned version
  (5.1.2) and must be corrected against the installed CLI before CAZyme
  annotation can be trusted.
- **No database has been validated against a real run.** All seven are
  declared and path-checked, none has been exercised.

Everything documented below describes behaviour that is implemented and
covered by tests. Where a claim has not been verified by execution, it says so.

---

## Introduction

ArcheaFlow takes assembled archaeal genomes and produces a **canonical,
provenance-tracked dataset** of genomes, genes, proteins, taxonomy, QC and
CAZyme annotations — designed as a stable handoff to downstream structural and
mechanistic analysis rather than as a report-generating end point.

Its design priority is traceability: every biological identity comes from the
workflow's own metadata rather than from filenames, every protein carries a
SHA-256 of its canonical sequence, and every value records which tool, parser
and parser version produced it.

## Pipeline summary

1. **Input validation** — samplesheet parsing, unique `sample_id`, FASTA existence
2. **Assembly QC** — [SeqKit](https://bioinf.shenwei.me/seqkit/), [QUAST](http://quast.sourceforge.net/)
3. **Genome QC** — [CheckM2](https://github.com/chklovski/CheckM2), [BUSCO](https://busco.ezlab.org/), [Barrnap](https://github.com/tseemann/barrnap), [tRNAscan-SE](http://lowelab.ucsc.edu/tRNAscan-SE/)
4. **Taxonomy** — [GTDB-Tk](https://ecogenomics.github.io/GTDBTk/), [Kraken2](https://ccb.jhu.edu/software/kraken2/)
5. **QC aggregation & gating** — MIMAG classification, explicit pass policy
6. **Gene prediction** — [Prodigal](https://github.com/hyattpd/Prodigal)
7. **Functional annotation** — [dbCAN](https://bcb.unl.edu/dbCAN2/), [eggNOG-mapper](http://eggnog-mapper.embl.de/), [InterProScan](https://www.ebi.ac.uk/interpro/)
8. **Comparative genomics** — [Mash](https://github.com/marbl/Mash), [FastANI](https://github.com/ParBLiSS/FastANI)
9. **Canonical data** — parsers → builders → eight canonical TSV tables
10. **Reporting & provenance** — [MultiQC](https://multiqc.info/), `software_versions.yml`

**Not implemented:** marker-gene phylogenomics (MAFFT/TrimAl/IQ-TREE modules
exist but have no upstream marker source — `--skip_phylogeny` is currently a
no-op), CAZyme co-occurrence networks, and the downstream R/analysis layer.
These are documented as unavailable rather than stubbed to look successful.

## Quick start

**1. Requirements**

- [Nextflow](https://www.nextflow.io/) `>=25.04.0`
- Docker or Singularity. **A container engine is required if annotation is
  enabled** — InterProScan 5.x has no CLI flag for its data directory, so
  ArcheaFlow bind-mounts your database over the container's; under
  `-profile conda` that module fails deliberately rather than annotating
  against an unknown database.

**2. Prepare the databases**

ArcheaFlow **never downloads databases at run time.** Download and place them
yourself before launching — roughly **150+ GB** in total. Per-database
instructions, expected layouts and sizes are in
[`docs/DATABASE_SETUP.md`](docs/DATABASE_SETUP.md).

**3. Prepare a samplesheet**

```csv
sample_id,fasta_path
GCA_900110615,/data/genomes/Hfx_volcanii.fna
GCA_000025685,/data/genomes/Hbt_salinarum.fna.gz
```

`sample_id` must be unique — it becomes the genome's canonical `genome_id`
throughout the run and in every output table.

**4. Run**

```bash
nextflow run . \
  --input samplesheet.csv \
  --outdir results \
  --checkm2_db     /db/checkm2 \
  --gtdbtk_db      /db/gtdbtk \
  --kraken2_db     /db/kraken2 \
  --busco_lineage  /db/busco/archaea_odb10 \
  --dbcan_db       /db/dbcan \
  --eggnog_db      /db/eggnog \
  --interproscan_db /db/interproscan \
  -profile docker
```

Wire-check first, without running any tool or touching a database:

```bash
nextflow run . -profile test,docker -stub
```

## Outputs

Full description in [`docs/output.md`](docs/output.md). The canonical dataset:

| File | Contents |
|---|---|
| `canonical/genome_table.tsv` | assembly metrics + completeness/contamination |
| `canonical/gene_table.tsv` | per-gene coordinates, strand, attributes |
| `canonical/protein_table.tsv` | protein sequence, **`sequence_sha256`**, length |
| `canonical/taxonomy_table.tsv` | GTDB-Tk lineage |
| `canonical/qc_table.tsv` | MIMAG band + explicit gate verdict |
| `canonical/cazyme_table.tsv` | CAZyme family/class/subfamily + evidence |
| `canonical/cazyme_matrix.tsv` | genome × family counts |
| `canonical/substrate_matrix.tsv` | genome × predicted substrate counts |
| `pipeline_info/software_versions.yml` | versions from processes that actually ran |

## Identity and reproducibility

- `genome_id` → `gene_id` → `protein_id` → `sequence_sha256` → `cazyme_family`
- Identity comes from the samplesheet via the workflow's `meta` map. **No stage
  derives biological identity from a filename, path or task directory.**
- `sequence_sha256` is SHA-256 of the canonical sequence (whitespace stripped,
  uppercased, single terminal `*` removed). A protein with an internal stop
  codon or an illegal residue **fails the run** rather than being silently
  repaired — see `docs/DATA_CONTRACTS.md`.
- Canonical tables are byte-identical across runs of identical input, including
  across different Nextflow work directories. This is enforced by a test.

## Testing

```bash
pytest tests/                                   # 88 tests: parsers, builders, contracts
nf-test test tests/modules/local/canonical_tables   # module-level
nextflow run . -profile test,docker -stub       # wiring
```

The `test` profile is **stub-only**: it validates wiring, not science. It does
not exercise real tools or real databases, and does not pretend to.

## Documentation

| Document | Purpose |
|---|---|
| [`docs/usage.md`](docs/usage.md) | Running the pipeline, parameters, profiles |
| [`docs/output.md`](docs/output.md) | Every output file explained |
| [`docs/DATABASE_SETUP.md`](docs/DATABASE_SETUP.md) | Obtaining and placing the databases |
| [`docs/DATA_CONTRACTS.md`](docs/DATA_CONTRACTS.md) | Canonical table schemas |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Design and layering |
| [`docs/ARCHITECTURE_DECISIONS.md`](docs/ARCHITECTURE_DECISIONS.md) | Why things are the way they are |
| [`docs/FINAL_CORE_RELEASE_AUDIT.md`](docs/FINAL_CORE_RELEASE_AUDIT.md) | Current readiness, verified and unverified |

## Credits

ArcheaFlow was written by Mohammed Tayyib Benaissa.

## Citations

Tools and databases are listed in [`CITATIONS.md`](CITATIONS.md). Please cite
them individually — ArcheaFlow orchestrates their work.

This pipeline uses code and infrastructure conventions developed by the
[nf-core](https://nf-co.re) community.

> **The nf-core framework for community-curated bioinformatics pipelines.**
> Ewels PA, Peltzer A, Fillinger S, Patel H, Alneberg J, Wilm A, Garcia MU,
> Di Tommaso P, Nahnsen S. _Nat Biotechnol._ 2020.
> doi: [10.1038/s41587-020-0439-x](https://doi.org/10.1038/s41587-020-0439-x)

## Licence

MIT — see [`LICENSE`](LICENSE). The tools and databases ArcheaFlow uses carry
their own separate licences, some more restrictive; check them before
commercial or clinical use.
