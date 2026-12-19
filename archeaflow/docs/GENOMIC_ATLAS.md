# Genomic Atlas — data contract

`bin/builders/build_genomic_atlas.py` renders the canonical tables (schemas
in `docs/DATA_CONTRACTS.md`) into a single self-contained HTML report,
`atlas_report.html`, plus a content-hashed `atlas_source_manifest.json`. The
report process is `ATLAS_TABLES` in `modules/local/multiqc_genomic/`.

The atlas is rendered **directly from the canonical directory in one
invocation**, not via MultiQC custom content. This is deliberate: an earlier
version emitted MultiQC `*_mqc.yml` tables that a second process rendered,
which let the report drift to an older data version and let raw MAG ids reach
the page. Rendering from canonical at build time, and hashing every input,
binds the report to the exact data it was rendered from.

**File contract**

- `atlas_report.html` — one self-contained document (inline CSS, inline SVG;
  no external assets). Output is deterministic for identical canonical input,
  run id and companion-report presence, except for the embedded
  `rendered_at_utc` timestamp; it is not byte-identical across builds.
- `atlas_source_manifest.json` — `{atlas_version, run_id, rendered_at_utc,
  mag_count, sources{<file>: {sha256, bytes}}}` for every canonical input
  consumed. `run_id` is the same resolved id shown in the report header:
  `provenance.run.run_id_short`, then `provenance.run.run_id`, then the CLI
  fallback. `--check-stale` compares the manifest against a canonical
  directory and fails when a hashed input changed or was removed. It also
  fails when a member of the atlas source inventory was absent at build time
  but is present now (the report did not consume data that exists), and when
  the manifest was written by a different `atlas_version` (renderer semantics
  can change even when input bytes do not). Files outside the inventory —
  optional extras, CAZyme-owned tables and unrelated artifacts — are ignored
  because they cannot change this report.
- On a failed build the previous report is renamed to
  `atlas_report.superseded.html`, the freshness manifest is removed, and
  `atlas_build_failed.json` is written. A failed build therefore cannot leave
  a prior report looking like the current output.

**Identity & ordering.** One authoritative manifest built from
`mag_table.tsv` (genome_ids.tsv cross-checked). Every MAG is displayed as
`Bin n` read from the mag_id's numeric suffix (the shared helper in
`bin/build_cazyme_report.py`), in natural-numeric order (`Bin 2` before
`Bin 10`). The raw MAG id is retained in the underlying data and in the
per-row identifier cell for traceability. Taxonomy is shown only when a
validated classification exists.

**Sections in order.** Absent input is an explicit, labelled status panel —
never an empty plot and never a count of zero.

1. Run overview and provenance (`mag_table`, `genome_ids`, `provenance.yml`,
   `validation_passed.txt`) — the analysis universe is the MAG count from
   `mag_table.tsv`, one documented denominator. `genome_ids.tsv` is
   headerless (`genome_id`, `artifact_id`); the overview reports raw data
   rows, distinct genome/artifact ids, mapped MAGs, unmapped/ambiguous ids
   and mapping coverage separately. The data catalog counts the same file
   with the same positional reader, so its row count reconciles with the
   overview.
2. MAG inventory and quality (`mag_table`: binner, assembler,
   completeness/contamination, QC status) — one `Bin n` row per MAG.
3. Genome-quality visualization — completeness vs contamination scatter from
   MAG-level metrics; MIMAG-style thresholds are drawn as reference lines
   only and filter nothing.
4. Gene and protein inventory (`gene_table`, `protein_table`,
   `proteome_table`, `proteome_pi_profile`) — per-MAG counts plus a per-MAG
   protein-count figure. Gene and protein availability are independent: an
   absent, malformed or unreadable table is labelled unavailable and is never
   rendered as zero; a readable header-only table is a real zero.
5. Taxonomy (`taxonomy_table`) — rendered only when a validated
   classification is present; otherwise an explicit "not produced in this
   run" panel.
6. Functional screening (`amp_table`, `arg_table`, `bgc_table`) — per-Bin
   feature-record counts only; detail lives in the CAZyme report. Each metric
   is evaluated independently. An available output with a recognizable id
   header and no row for a screened MAG is a confirmed zero; an absent or
   unrecognized output is "not available", never zero. If `.funcscan`
   artifacts in `genome_ids.tsv` establish per-MAG coverage, all covered MAGs
   are plotted including zero bars; if coverage cannot be established, the
   chart is explicitly filtered to MAGs with records, and the omitted count
   and reason are stated.
7. Comparative genomics (`mash_table`, `fastani_table`,
   `comparative_summary.json`) — reads the canonical `genome_i`/`genome_j`
   keys (legacy aliases retained), suppresses self-comparisons, and reports
   each unordered pair once per tool with the first source orientation. It
   renders only when ≥2 distinct MAGs have cross-genome pairwise data.
8. Data coverage and companion reports — the atlas-owned canonical set with
   present/absent status and one denominator, plus working cross-links to
   reports that actually exist. In the pipeline, the CAZyme report is staged
   into the atlas task and the link is the published relative path
   `../report/cazyme_report.html`; it is omitted when the staged report or
   the report stage itself is absent.

The CAZyme, sulfatase, substrate and CGC tables are owned by the CAZyme
report and are **not** re-published as atlas sections; the atlas lists them
as CAZyme-owned and cross-links to the report. Identity comes from the
tables' own genome/sample columns — nothing derives identity from filenames
or task directories.
