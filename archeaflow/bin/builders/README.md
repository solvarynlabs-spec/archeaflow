# ArcheaFlow builders

Turns canonical parser output (`bin/parsers/`) into the stable,
deterministic datasets `docs/DATA_CONTRACTS.md` defines. See
`docs/ARCHITECTURE.md` §2 for what a builder is and isn't allowed to
do, and `builder_common.py`'s own docstring for the shared conventions
(A–F) every builder here follows.

Every builder is independently runnable from the CLI (`--help` for
exact args) and importable as a module (`from build_x_table import
build`) — the matrix builders use the latter to layer on top of
`build_cazyme_table.py` rather than re-parsing dbCAN output a third
time (see those two files' own docstrings).

## Status

| Builder | Status | Notes |
|---|---|---|
| `build_genome_table.py` | 🟢 tested | QUAST (primary) + CheckM2. See `docs/DATA_CONTRACTS.md` "GENOME" for why CheckM2's own `genome_size`/`gc_content`/`total_contigs` are deliberately *not* pulled in here. |
| `build_gene_table.py` | 🟢 tested | Prodigal only — the sole gene-calling tool in this pipeline. Computes `gene_length`; everything else is Prodigal's own attributes, passed through. |
| `build_protein_table.py` | 🟢 tested | Prodigal `.faa` only. Stops at `sequence_length` — MW/pI/GRAVY/composition are Priority-16 (Python analysis layer), not builder work. No biopython dependency (a two-line FASTA read isn't worth one). |
| `build_taxonomy_table.py` | 🟢 tested | GTDB-Tk only. Kraken2 is deliberately excluded — see `docs/ARCHITECTURE.md` §7. |
| `build_qc_table.py` | 🟢 tested | The most complex builder — joins 5 tools and applies the MIMAG gate from `assets/qc_thresholds.yml`. Read `docs/DATA_CONTRACTS.md` "QC" → "Relationship to `merge_qc.py`" before touching either this or that file — they currently coexist, not agree by construction. |
| `build_cazyme_table.py` | 🟢 tested | dbCAN overview only. Implements the `cazyme_family` → `cazy_class`/`family`/`subfamily` split. A CGC-cluster-id join was attempted and removed — see the module docstring and `docs/DATA_CONTRACTS.md` "Known gaps" for exactly why (the underlying parser doesn't capture that column yet). |
| `build_cazyme_matrix.py` | 🟢 tested | Genome × CAZy-family/class count matrix, built on `build_cazyme_table.py`'s output. `--level cazyme_family` (default) or `--level cazy_class`. |
| `build_substrate_matrix.py` | 🟢 tested | Genome × substrate count matrix, same layering. Caught a real bug in testing — see below. |
| `build_funcscan_tables.py` | 🟢 tested | The first adapter-sourced builder (stage 2G-C). Registers validated normalized FUNCScan handoffs into `amp_table`/`arg_table`/`bgc_table` (see `docs/DATA_CONTRACTS.md` "FUNCSCAN"). No `bin/parsers/` counterpart — the summary shape is owned by the child's `normalizer.py`. |

All 9 are covered by `tests/bin/builders/` (71 tests: unit tests for the
genuinely non-obvious pieces of logic — the MIMAG gate, the
`cazyme_family` splitter, and the loud-failing validation of
`build_funcscan_tables.py` (manifest/identity agreement, exact-width
records, evidence rules, all-or-nothing registration, C-ABS
presence/absence) — plus `test_integration.py`, which runs all
8 native builders together against one committed 2-sample fixture tree
(`test_data/`) and checks the outputs agree with each other: same
`genome_id` set everywhere, `GENE`/`PROTEIN` key identically, every
`CAZYME` row traces back to a real gene, a genome missing one tool
still gets a row with `NA` rather than being dropped. This is the
closest thing to a Section-22-style end-to-end test available without
a real Nextflow run.

## Bugs caught by writing these tests

Kept here so they don't get silently reintroduced — each one only
showed up when the code was actually run, not on inspection:

1. **Module-name collision.** `bin/builders/common.py` and
   `bin/parsers/common.py` both importable as `common` — whichever
   loads first wins the name in `sys.modules`, and any builder that
   needs both (every builder does) got the wrong one silently.
   Fixed by naming this file `builder_common.py` instead of touching
   the 13 already-frozen parsers.
2. **Kraken2 "top hit" rule let a trivial domain-level row win.**
   `build_qc_table.py`'s first version excluded only `U`
   (unclassified) and `R` (root) from consideration; `D` (domain, e.g.
   "Archaea") fell through and, being near-100% for any correctly-
   classified sample, drowned out a real, more specific genus-level
   hit in testing. Fixed with an explicit most-specific-first rank
   search (S → G → F → O → C → P → K → D). See
   `tests/bin/builders/test_build_qc_table.py`'s two `kraken2_top_hit`
   tests — the one that fails without the fix is
   `test_kraken2_top_hit_falls_back_when_no_species_level`.
3. **Column-name collision in the CAZyme builder.** `dbcan_overview.py`
   already has a column called `raw_cazyme_hit` (the fully-uncleaned
   token, coordinates and all) distinct from `cazyme_family` (the
   cleaned token). An early version of `build_cazyme_table.py` renamed
   `cazyme_family` to `raw_cazyme_hit` for its own output, colliding
   with the parser's own column of that name and producing two
   same-named columns in one `DataFrame`. Fixed by splitting from
   `cazyme_family` directly and keeping both parser columns as
   pass-through under their original names.
4. **Empty string vs. `NA`.** `dbcan_overview.py` normalizes dbCAN's
   "no substrate predicted" marker (raw `"-"`) to an empty string, not
   `NaN`. `build_substrate_matrix.py`'s first version used plain
   `.dropna(subset=["substrate"])`, which doesn't catch empty strings
   — a bare `""` showed up as its own matrix column. Fixed by checking
   for both. See `test_substrate_matrix_excludes_empty_string_not_just_nan`.

The pattern across all four: every one involves two pieces of code
that each look correct on their own, and only produce a wrong result
where they meet. Worth remembering before adding the next builder.

## Not built in this pass

`build_supermatrix.py` (single-copy-ortholog marker extraction for the
comparative-genomics phylogenomics track — see `docs/ARCHITECTURE.md`
§11's `ch_marker_fastas` note) and anything for Mash/FastANI distance
output (no canonical entity defined for pairwise genome-genome
distances yet — see `docs/DATA_CONTRACTS.md` "Known gaps").
