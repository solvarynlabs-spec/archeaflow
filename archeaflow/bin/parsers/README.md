# bin/parsers/ — ArcheaFlow Parser Contract v1.0

Layer 3 (Data Layer) parsers. Every file here converts one tool's
native output into a canonical pandas-friendly table. See `common.py`'s
module docstring for the full frozen contract (rules A–J); the short
version:

- public interface is `parse(input_path, sample_id=None, ...) -> ParserResult`
- no positional column guessing for named-header formats (`cols[6]`,
  `df.columns[0]`) — explicit `COLUMN_ALIASES`, resolved by name
- `REQUIRED_COLUMNS` vs `OPTIONAL_COLUMNS` are explicit, never fabricated
- never silently drop biological information — return the full native
  record set, not a pre-filtered "top hit" or summary count
- preserve raw values alongside any normalized ones when normalization
  is lossy or opinionated
- same canonical schema whether the result is empty or not
- no matrices, no downstream statistics/scoring — that's engine/builder work
- `metadata["tool"]` always set

CLI wraps `parse()` and writes TSV to stdout:
`python <parser>.py --input <file> --sample-id <id>`

## Status

| Parser | Status | Notes |
|---|---|---|
| `common.py` | 🟢 frozen | shared `ParserResult`, alias/require helpers. Deliberately kept to one file — see its own docstring before adding a second. |
| `dbcan_overview.py` | 🟢 frozen | no open corrections from review round 2 |
| `dbcan_cgc.py` | 🟢 frozen | round-2 fix applied: CAZyme case is no longer force-uppercased, only the `_e12` e-value suffix is stripped |
| `dbcan_sulfatase.py` | 🟢 frozen | round-2 fix applied: `REQUIRED_COLUMNS`/`OPTIONAL_COLUMNS` now explicit instead of one flat required list |
| `quast.py` | 🟢 tested | rewrite. Real bug fixed: only exact-string "Total length" was recognised, so thresholded headers (`Total length (>= 0 bp)`) silently produced NA. Every QUAST column is now preserved, not just 6. |
| `checkm2.py` | 🟢 tested | rewrite. Real bug fixed: the original wrote `Completeness_Model_Used` (a categorical string like "Neural Network (Specific Model)") into a field it called `quality_score` — never a numeric score. No composite score is fabricated here; that's engine-layer work. |
| `busco.py` | 🟢 tested | rewrite. Three real regex bugs fixed — see the module docstring: `sample_id` extraction never matched real files, `complete_single` was silently assigned the *overall* Complete% instead of Single-copy%, and the total-BUSCOs regex never matched real files' `count<tab>label` ordering. |
| `barrnap.py` | 🟢 tested | rewrite. Full per-feature GFF3 table now returned instead of just per-type counts. |
| `trnascan.py` | 🟢 tested | rewrite. Full per-tRNA table now returned (coordinates, anticodon, intron bounds, score, pseudogene note) instead of just per-isotype counts. Header/separator detection made more robust. |
| `kraken2.py` | 🟢 tested | rewrite. Column indexing was already correct; the real fix is scope — the full report tree is returned instead of just the first S/S1 "top hit" row. |
| `gtdbtk.py` | 🟢 tested | rewrite. Original kept 4 of ~19 native columns (and mislabeled one). Full summary row now preserved, with cross-version column aliases (e.g. `closest_genome_reference` vs `fastani_reference`). v1.1.0 adds the `domain`/`phylum`/.../`species` rank-split columns required by ARCHITECTURE.md section 7 (syntactic split on GTDB-Tk's own `rank__` prefixes; original `classification` string still preserved unchanged alongside them). |
| `eggnog.py` | 🟢 tested | rewrite. Original discarded the real header and read COG category off a hardcoded `cols[6]`, which breaks across eggNOG-mapper versions. Now reads the file's own `#query...` header and returns the full per-gene row. |
| `interproscan.py` | 🟢 tested | rewrite. Original only counted hits per database. Full per-hit table now returned. Positional field parsing is intentional here (InterProScan's raw TSV genuinely has no header), but the field list is a named constant, handles the 11–15 variable-length row depending on `-iprlookup`/`--goterms`/`--pathways`. |
| `signalp.py` | 🟡 provisional | rewrite, **format corrected but not validated against a real run**. Original parsed a GFF3 assuming a `Signal_peptide` feature; SignalP 6.0's actual primary output is the tabular `prediction_results.txt` (prediction class + per-class probabilities + cleavage site), which this version parses instead. The SignalP module itself isn't wired into ArcheaFlow yet (DTU-licensed, no bioconda/biocontainer — see `modules/local/README.md`), so this hasn't been exercised against real output. Header-driven column parsing was chosen specifically to tolerate that uncertainty (class columns vary with `--organism`). Remove this note once it's been run against a real `prediction_results.txt`. |
| `prodigal.py` | 🟢 tested | new (no legacy version existed). Added because it was a genuine blocking gap, not a stylistic one: it's the only source for the Gene and Protein canonical entities (`docs/DATA_CONTRACTS.md`) — without it those two entities had no real data source at all. Parses Prodigal's `-f gff` output the same way `barrnap.py` parses its GFF3. Covered by `tests/bin/parsers/test_prodigal.py` (8 cases: valid data, empty file, missing file, malformed line, missing `ID=`, sample_id-optional, and a regression test for a real bug this suite caught — see below) — the first committed pytest coverage in this directory; every parser above this line is marked tested from prior manual/review verification, not a committed automated suite. |

Bug caught by writing `test_prodigal.py` (kept here so the failure mode
doesn't get silently reintroduced): Prodigal's own attributes column
carries a `score=` key that duplicates the native GFF score column
(column 6). An early version of `prodigal.py` listed `score` in both
places, producing two `score` columns in the output `DataFrame` and
breaking `pd.to_numeric` (`arg must be a list, tuple, 1-d array, or
Series` — the giveaway that `data["score"]` had silently become a
2-column `DataFrame`, not a `Series`). Fixed by dropping `score` from
`ATTRIBUTE_FIELDS`; the GFF column is kept as the single source. Worth
knowing before extending any parser that reads both a tool's structured
columns *and* a free-form attributes blob — check for name collisions
between the two before assuming column names are unique.

Not yet written (no legacy version was provided to revise): `seqkit`,
`cdhit`, `mash`, `fastani` parsers. None of these block the canonical
entities in `docs/DATA_CONTRACTS.md` the way `prodigal.py` did — see
that doc's "Known gaps" section for the reasoning on each.

## Design notes worth knowing before extending this directory

- **`sample_id` is always an explicit parameter, never derived from a
  filename or regexed out of file content.** Several of the bugs fixed
  in this round (`busco.py`'s dead regex especially) came from doing
  that. If a tool's own output states an identifier per row (QUAST's
  `Assembly` column, CheckM2's `Name`, GTDB-Tk's `user_genome`), that
  value is kept alongside as `assembly_name`, separate from the
  `sample_id` override — see the "differs from ... — both are kept"
  warning pattern in `quast.py`/`checkm2.py`/`gtdbtk.py`.
- **Headerless-but-documented formats (InterProScan TSV) get named
  positional constants; headered formats (everything else) get
  `COLUMN_ALIASES` resolved by name.** Don't reach for a hardcoded
  index just because a column "always seems to be there" — eggNOG-mapper's
  column set has changed release to release; assume others will too.
- **"Preserve everything" beats "summarize now."** Several of the
  original parsers pre-aggregated (top Kraken2 hit only, BUSCO/CheckM2
  cherry-picked fields, per-database counts instead of full hit
  tables). If you're tempted to compute a count, a percentage, or a
  "best" row inside a parser, that's a signal the logic belongs in an
  engine or builder instead.
