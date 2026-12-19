# ArcheaFlow — Changelog

All notable changes to this project are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versioning follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

Not yet validated end-to-end against real tools and real databases. See
`docs/FINAL_CORE_RELEASE_AUDIT.md` for the current readiness assessment.

### Added

- **Genomic Atlas end-of-run report.** New `REPORTING` subworkflow with
  `ATLAS_TABLES` (`bin/builders/build_genomic_atlas.py`: canonical tables →
  a self-contained HTML report, rendered directly from the canonical
  directory in one invocation, absent input becomes a labelled status panel)
  published to `atlas/` as `atlas_report.html` + content-hashed
  `atlas_source_manifest.json`. Covers run overview and provenance, MAG
  inventory and quality, a completeness-vs-contamination figure, per-MAG gene
  and protein inventory, taxonomy, per-Bin FUNCScan screening counts,
  comparative genomics and data coverage, with one `Bin n` label and
  natural-numeric order throughout. Gated by `--skip_atlas`. The QC-stage
  MultiQC and the CAZyme report are unchanged.
- **Deterministic per-dispatch adapter output isolation.** Adapter dispatches
  and consumers now publish into `adapter/<adapter>/<sanitized-run_id>-<hash8>/`,
  where `<hash8>` is a SHA-256-derived suffix over the raw adapter name and raw
  run ID. Sanitized adapter/run-ID components are capped at 200 characters, and
  distinct raw adapter names cannot collide after sanitization. The dispatch
  stub generates contract-valid synthetic envelopes and
  handoffs, the consumer's real validation runs under `-stub-run`, and
  MAG feedback/gate validation is no longer a silent stub. MAG-derived
  FUNCScan runs use the separate `funcscan-mag-` run-ID namespace, and the
  feedback gate rejects duplicate MAG bin identities across source samples. A
  mixed run can now carry one run-scoped FUNCScan dispatch, per-sample MAG05
  dispatches, and a MAG-derived FUNCScan dispatch without any output directory
  overwrite.

### Fixed

- **Genomic Atlas stale-data, identity and missing-is-zero defects.** The
  atlas previously emitted MultiQC custom content rendered in a separate
  process, which could present an older data version, keyed rows by raw MAG
  ids (lexicographic order) and counted an absent table as `overview.genomes:
  0`. It is now rendered from canonical at build time and content-hashes every
  input (so `--check-stale` catches drift); uses the CAZyme report's shared
  `Bin n` label helper in natural-numeric order (raw id retained for
  traceability); derives the analysis universe from `mag_table.tsv`; keys
  gene/protein and AMP/ARG/BGC records to the correct MAG ids; suppresses a
  single-genome self-comparison; states absent taxonomy/QC inputs honestly;
  and no longer re-publishes CAZyme-owned tables (it cross-links instead).
  Pipeline integration now stages `provenance.yml`, resolves one run id for
  the header and manifest, reads canonical `genome_i`/`genome_j` comparative
  rows, treats gene/protein availability independently, stages the CAZyme
  report for a valid published relative link, checks the builder version in
  `--check-stale`, and removes the obsolete MultiQC/PyYAML module remnants.
  Documentation no longer claims byte-identical Atlas output (the timestamp
  intentionally differs between builds, and the companion link is present
  only when the CAZyme report is part of the run).
- **Canonical data stage.** `CANONICAL_TABLES` module and `CANONICAL_DATA`
  subworkflow connect the parser and builder layers to the Nextflow DAG. A run
  now produces the eight canonical tables; previously the builders existed but
  no process invoked them.
- **Protein sequence identity.** `sequence`, `sequence_sha256` and
  `canonicalisation_version` in the canonical protein table, with frozen
  canonicalisation rules (`bin/builders/sequence_identity.py`). Invalid
  translations are rejected, never repaired.
- **Software provenance.** `pipeline_info/software_versions.yml`, collated from
  the processes that actually ran and explicitly marked when produced by a
  stub run.
- **Explicit QC gate policy.** `gate.pass_bands` in `assets/qc_thresholds.yml`
  separates the MIMAG band from the decision to analyse a genome.
- Genome-id manifest so builders take identity from the workflow's `meta` map
  rather than from staged filenames.
- Module-level nf-tests, `nextflow_schema.json`, `assets/schema_input.json`,
  `README.md`, `docs/usage.md`, `docs/output.md`, `LICENSE`, CI workflows.

- **InterProScan now consumes its configured database.** It was declared,
  staged and never referenced, so annotation ran against an unknown data
  directory while reporting success. The database is bind-mounted over the
  container's data directory and the module verifies the mount took effect.
- MIMAG classification no longer treats *missing* tRNA evidence as satisfying
  the >=18-tRNA high-quality criterion.
- Genomes classified `low_quality` no longer pass the hard gate by default; a
  0%-completeness genome previously did.
- Canonical tables no longer embed the Nextflow staging path, which made
  otherwise-identical runs produce byte-different output.
- `passed_genomes.tsv` (tab-separated) is no longer parsed with a comma
  delimiter.
- Removed silent failure masking: InterProScan's `mv ... || true`, and
  `merge_qc.py` substituting an empty `.xlsx` for a failed write.
- `params.skip_phylogeny` no longer sits in a ternary whose branches were
  identical.
- Removed stale `passed_genomes.tsv` / `failed_genomes.tsv` from the repository
  root and added them to `.gitignore`.

### Known issues

- **dbCAN**: the module's command line does not match its pinned version
  (5.1.2) and must be corrected against the installed CLI.
- No reference database has been validated against a real run.
- Container images are pinned by tag, not by digest.
- Marker-gene phylogenomics (MAFFT/TrimAl/IQ-TREE) has no upstream marker
  source and never executes; `--skip_phylogeny` and `--skip_network` are no-ops.
