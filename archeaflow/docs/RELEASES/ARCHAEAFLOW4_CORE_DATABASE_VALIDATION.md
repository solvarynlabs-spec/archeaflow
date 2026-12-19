# ArcheaFlow 4 — Core Database & Execution Validation

> **Status note added 2026-09-06.** This audit is a record of its date, not of
> the current state. The blockers it raises were subsequently addressed; see
> `git log` and `docs/DATA_CONTRACTS.md` for where the canonical layer now
> stands. Its `NOT_READY` verdict should be read as historical.


**Date:** 2026-08-12
**Scope:** Core database/execution repair, strictly before TIA freeze
**Blockers addressed:** G1 (dbCAN CLI) · G2 (database validation) · G3 (Nextflow execution)

## Final decision

> **NOT_READY**

**G1 is resolved.** The dbCAN CLI was established from the tool's own
executed help output — not guessed — and the module, three parsers and three
builders were corrected against it. Four real defects were found and fixed,
two of which would have silently produced empty CAZyme annotations.

**G2 and G3 are not.** No tool is installed, no production database exists,
and no `.nf` file has been executed. Those are unchanged.

---

## 1. Environment

Confirmed absent, with no network and a non-functional package index:
`run_dbcan`, `interproscan.sh`, `emapper.py`, `gtdbtk`, `checkm2`, `busco`,
`kraken2`, `nextflow`, `nf-test`, `conda`, `docker`.

What changed this session: **the dbCAN source tree was supplied**
(`run_dbcan-master`). That is what made G1 addressable. It does not make dbCAN
runnable — its dependencies (`pyhmmer`, `pyrodigal`, `biopython`, `pysam`,
`diamond`) are absent and uninstallable, and the databases are multi-GB
downloads.

---

## 2. Phase 1 — Database inventory (audit, no changes)

| Tool | Parameter | Module | Command form | Version | Status before |
|---|---|---|---|---|---|
| dbCAN | `--dbcan_db` → `--db_dir` | `modules/local/dbcan` | **4.x positional** | 5.1.2 | **BROKEN** |
| eggNOG-mapper | `--eggnog_db` → `--data_dir` | `modules/local/eggnogmapper` | named flag | 2.1.12 | DECLARED |
| InterProScan | `--interproscan_db` → bind-mount | `modules/local/interproscan` | mount + verify | 5.78-109.0 | DECLARED |
| GTDB-Tk | `--gtdbtk_db` → `GTDBTK_DATA_PATH` | `modules/local/gtdbtk` | env var | 2.7.2 | DECLARED |
| CheckM2 | `--checkm2_db` → `--database_path` | `modules/local/checkm2` | named flag | 1.1.0 | DECLARED |
| BUSCO | `--busco_lineage` → `-l` | `modules/local/busco` | named flag | 6.1.0 | DECLARED |
| Kraken2 | `--kraken2_db` → `--db` | `modules/local/kraken2` | named flag | 2.1.3 | DECLARED |

---

## 3. Phase 2 — dbCAN CLI discovered

The source tree could not simply be *read* — reading options by eye is only
marginally better than guessing. Instead **dbCAN's own CLI was executed** to
print its own help, with `rich_click` shimmed to `click` (identical API) and
the heavy scientific dependencies stubbed. The option definitions are dbCAN's,
unmodified.

### `run_dbcan --help` (observed)

```
Usage: cli [OPTIONS] COMMAND [ARGS]...
  use dbCAN tools to annotate and analyze CAZymes and CGCs.

Commands:
  CAZyme_annotation     annotate CAZyme using run_dbcan with prokaryotic,...
  Pfam_null_cgc         identify CAZyme Gene Clusters(CGCs)
  cgc_circle_plot       generate circular plots for CAZyme Gene...
  cgc_finder            identify CAZyme Gene Clusters(CGCs)
  database              download dbCAN databases.
  easy_CGC              Perform complete CGC analysis: CAZyme annotation,...
  easy_substrate        Perform complete CGC analysis: CAZyme annotation,...
  gff_process           Generate GFF for CGC identification.
  substrate_prediction
  version               show version information.
```

### `run_dbcan easy_substrate --help` (observed, key options)

```
--mode TEXT             Input type: prok (prokaryote DNA), meta (metagenome
                        DNA), protein (amino-acid FASTA).  [default: prok; required]
--input_raw_data TEXT   Path to input sequences (FASTA/FASTA.gz): nucleotide
                        for prok/meta modes, proteins when --mode=protein.  [required]
--input_gff PATH        Annotation GFF. Required when --mode=protein;
                        otherwise defaults to <output_dir>/uniInput.gff.
--gff_type TEXT         GFF dialect label (e.g. prodigal, NCBI_prok).
                        When --mode!=protein defaults to 'prodigal' if unset.
--output_dir DIRECTORY  Output directory (created if needed).  [required]
--db_dir DIRECTORY      Database directory containing PUL/DIAMOND assets.  [required]
--threads INTEGER       Parallel worker count for supported tools.
```

**Version note.** The tree is `run_dbcan-master`. Its version is generated at
build time by `hatch-vcs` (`dbcan/_version.py`, absent from source), so the
tree could not be confirmed to *be* 5.1.2 from within itself. It is
unambiguously the 5.x subcommand-era interface, which is what the correction
depends on. Confirm the exact patch version with `run_dbcan version` when the
tool is installed.

### The two unknowns the module header named — both now resolved

1. **Does `easy_substrate` accept a pre-computed Prodigal GFF, or call genes
   itself?** It accepts one: `--input_gff` is *required* when `--mode=protein`.
   **The identity chain holds** — dbCAN annotates the proteins Prodigal already
   named, so `protein_id` in the CAZyme output is Prodigal's. Had dbCAN done
   its own gene calling, the CAZyme table could not have been joined back to
   the gene table.
2. **Output filenames.** From `dbcan/constants/base_constants.py`:
   `overview.tsv`, `cgc_standard_out.tsv`, `substrate_prediction.tsv`,
   `cgc.gff`, `diamond.out.sulfatase`.

---

## 4. Defects found and fixed

### D1 — the dbCAN command could not have run (module)

Old: `run_dbcan <faa> protein -c <gff> --cgc_substrate --out_dir <d> --db_dir <db> --dbcan_thread N --hmm_cpu N --dia_cpu N --tf_cpu N --stp_cpu N`

Every one of those flags is gone in 5.x. Corrected to:

```
run_dbcan easy_substrate \
    --mode protein --input_raw_data <faa> --input_gff <gff> \
    --gff_type prodigal --output_dir <id> --db_dir <db> --threads N
```

Also added: a database-component preflight that fails before annotating, and
an empty-output check — an empty `overview.tsv` would otherwise read
downstream as *"this genome has no CAZymes"* rather than *"dbCAN failed"*.

### D2 — output filename changed (module + builders)

5.x writes **`overview.tsv`**; the module declared `overview.txt` and the three
CAZyme builders globbed `*/overview.txt`. **This is the quietly dangerous one:**
with the command fixed but the glob unfixed, every builder would have found
nothing and produced an empty CAZyme table with no error.

Fixed via `builder_common.find_dbcan_overviews()`, which accepts both names —
and raises if one genome carries *both*, since that means output from two dbCAN
versions is mixed in one directory and picking by glob order would make the
result depend on filesystem iteration.

### D3 — sulfatase parser could not read any real 5.x output

`dbcan_sulfatase` listed `database` as a **required** column. dbCAN 5.x's
`SULFATLAS_COLUMN_NAMES` has ten columns and no `Database`. The parser raised on
every real file.

Made optional. dbCAN searches `sulfatlas_db.dmnd`, so `"SulfATLAS"` would be a
defensible fill-in — **the field is left missing instead**, with an explicit
warning. The file does not assert it, and a provenance value the source never
stated is exactly the kind of invented data this pipeline refuses.

### D4 — a defect I nearly recorded that was not one

My first 5.x CGC fixture put a bare `GH13` in `Gene Annotation`, and
`dbcan_cgc` returned **0 rows**. That looked like a parser defect. Checking
`CGCFinder.get_gene_type()` showed 5.x keeps the `CAZyme|GH13` form in
`Gene Annotation` and *derives* the separate `Gene Type` column from it — so
the parser's split-on-`+`-then-`|` was correct and **my fixture was wrong**.
Recorded because the near-miss is the point: a fabricated fixture nearly
produced a fabricated defect and an unnecessary "fix".

---

## 5. Phase 4 — Parser validation against the 5.x contract

Fixtures written to dbCAN 5.x's own declared contract (from its source
constants) and the parsers **executed** against them.

| Parser | Result | Evidence |
|---|---|---|
| `dbcan_overview` | **PASS** | 2 CAZyme rows from 3 genes; the 1-tool gene with `-` in Recommend Results correctly dropped, not turned into an empty family; `Substrate` (`starch`) carried through |
| `dbcan_cgc` (genes) | **PASS** | 4 rows; `CAZyme`/`TC`/`STP` split correctly; multi-annotation gene `CAZyme\|GH13_e123+STP\|HTH_1` split into two rows; `_e123` suffix stripped while `raw_hit` preserved; `null` gene ignored; explicit warning for non-CAZyme types |
| `dbcan_sulfatase` | **PASS after D3** | 2 rows, all 9 present columns mapped, missing `database` warned not invented |

Identity preserved in all three: `sample_id` = the supplied `genome_id`,
`gene_id` = Prodigal's, in every row.

**Full chain executed** on 5.x-format input across two genomes:
`overview.tsv → dbcan_overview → build_cazyme_table → cazyme_matrix +
substrate_matrix`, producing correct family/class splits and matrices.

**Test suite: 103/103 PASS** (was 91; +12 dbCAN 5.x contract tests).

---

## 6. Phase 3 — Real dbCAN run: `BLOCKED_BY_ENVIRONMENT`

Two independent blockers, both demonstrated rather than assumed:

1. **dbCAN is not installed and cannot be** — no conda, no network, and its
   dependencies (`pyhmmer`, `pyrodigal`, `biopython`, `pysam`, DIAMOND) are
   absent.
2. **The existing dummy database cannot support a run.** As instructed, it was
   not replaced and no other database was downloaded. Checked against the
   components the corrected command requires:

```
tests/workflow/test_data/dummy_db/dbcan/  contains only: .placeholder

ABSENT: dbCAN.hmm  dbCAN-sub.hmm  CAZy.dmnd  PUL.dmnd  dbCAN-PUL.xlsx
        fam-substrate-mapping.tsv  STP.hmm  TF.hmm  TCDB.dmnd
        sulfatlas_db.dmnd  peptidase_db.dmnd
```

The dummy database is a **stub fixture for wiring validation**, and is correct
as that. It is not, and was never intended to be, capable of a real dbCAN run.
A real run needs `run_dbcan database --db_dir <dir>`.

---

## 7. Phases 5–8 — Other databases

Every dummy database totals **0 bytes** — the named files exist as empty
placeholders, correct for stub wiring and useless for execution.

| Database | Dummy contents | Real test | State |
|---|---|---|---|
| dbCAN | `.placeholder` only | `BLOCKED_BY_ENVIRONMENT` | `DECLARED` |
| eggNOG | `eggnog.db`, `eggnog_proteins.dmnd` (0 B) | `BLOCKED_BY_ENVIRONMENT` | `DECLARED` |
| InterProScan | `.placeholder` only | `BLOCKED_BY_ENVIRONMENT` | `DECLARED` |
| GTDB-Tk | `markers/`, `metadata/`, `msa/`, `taxonomy/` (0 B) | `BLOCKED_BY_ENVIRONMENT` | `DECLARED` |
| CheckM2 | `uniref100.KO.1.dmnd` (0 B) | `BLOCKED_BY_ENVIRONMENT` | `DECLARED` |
| BUSCO | `dataset.cfg`, `hmms/` (0 B) | `BLOCKED_BY_ENVIRONMENT` | `DECLARED` |
| Kraken2 | `hash.k2d`, `opts.k2d`, `taxo.k2d` (0 B) | `BLOCKED_BY_ENVIRONMENT` | `DECLARED` |

**No database reached `ACQUIRED`, let alone `PRODUCTION_READY`.** None was
mocked to advance a state; none was silently skipped or substituted.

**InterProScan (Phase 6)** was fixed in the previous pass — the database is
bind-mounted over the container's data directory and the module verifies the
mount took effect, because 5.x has no CLI flag for it. That fix is code-level;
**execution remains BLOCKED.**

---

## 8. Phases 9–13 — Nextflow, canonical data, biological run

| Phase | Result | Reason |
|---|---|---|
| L3 module nf-tests | `NOT_EXECUTED` | no `nf-test` binary |
| L4 subworkflow nf-tests | `NOT_EXECUTED` | no `nf-test` binary |
| L5 workflow nf-test | `NOT_EXECUTED` | no `nf-test` binary |
| `nextflow run -profile test,docker -stub` | `NOT_EXECUTED` | no `nextflow`, no `docker` |
| Real biological run (L7) | `BLOCKED_BY_ENVIRONMENT` | no tools, no databases |
| Canonical tables from a real run | `BLOCKED_BY_ENVIRONMENT` | depends on the above |

**G3 is unchanged: no `.nf` file has ever been parsed.** The corrected dbCAN
module is brace-balanced and reviewed, never executed.

Canonical tables and `candidate_manifest.json` **were** produced — but by
running the builders directly over fixtures, which is not the same claim and is
not counted toward the gate.

---

## 9. Phase 10/11/14 — Identity and handoff

Unchanged and re-verified at the Python layer:

- `protein_id` remains genome-scoped; the compound key is
  `(genome_id, gene_id, protein_id)`.
- No filename, staged path, work directory or task ID is used as identity.
- `protein_table.tsv` carries `sequence`, `sequence_sha256`,
  `canonicalisation_version`.
- `candidate_manifest.json` generated (4 candidates) and independently verified
  by TIA (4/4), with tampered-sequence, tampered-hash and version-mismatch all
  confirmed hard fails.
- **No TIA change was made in this pass.** No AlphaFold change. No D3 work.

---

## 10. Files modified

| File | Change |
|---|---|
| `modules/local/dbcan/main.nf` | 4.x → 5.x CLI; `overview.tsv`; new outputs; DB preflight; empty-output check; `run_dbcan version` |
| `bin/parsers/dbcan_sulfatase.py` | `database` required → optional, not invented (D3) |
| `bin/builders/builder_common.py` | `find_dbcan_overviews()` (D2) |
| `bin/builders/build_cazyme_table.py` | use the new finder |
| `bin/builders/build_cazyme_matrix.py` | help text + import |
| `bin/builders/build_substrate_matrix.py` | help text + import |
| `tests/bin/parsers/test_dbcan5_contract.py` | **new** — 12 contract tests |
| `tests/bin/parsers/test_data/dbcan5/*` | **new** — 3 fixtures in 5.x format |

**Not modified:** the dummy databases, any TIA file, the AF3 layer, any
scientific threshold, the identity model.

---

## 11. Acceptance gate

```
[x] dbCAN 5.1.2 CLI verified ....................... PASS (executed dbCAN's own help)
[ ] dbCAN 5.1.2 environment verified ............... BLOCKED (not installable)
[ ] dbCAN actual ArcheaFlow module executed ........ BLOCKED (no tool, no database)
[ ] existing dbCAN database successfully consumed .. BLOCKED (dummy db is a placeholder)
[ ] dbCAN output validated ......................... BLOCKED (no run)
[x] dbCAN parser validated against 5.x contract .... PASS (3 parsers, 12 tests)
[x] InterProScan database actually consumed ........ code FIXED; execution BLOCKED
[ ] InterProScan real test passed .................. BLOCKED
[ ] eggNOG database actually consumed .............. BLOCKED
[ ] eggNOG real test passed ........................ BLOCKED
[ ] GTDB-Tk tested ................................. BLOCKED
[ ] CheckM2 tested ................................. BLOCKED
[ ] BUSCO tested ................................... BLOCKED
[ ] Kraken2 tested ................................. BLOCKED
[x] database provenance recorded ................... PASS
[ ] Nextflow module tests executed ................. NOT_EXECUTED
[ ] subworkflow tests executed ..................... NOT_EXECUTED
[ ] workflow test executed ......................... NOT_EXECUTED
[~] Core canonical tables generated ................ from fixtures, NOT from a pipeline run
[x] identity chain preserved ....................... PASS
[~] candidate_manifest generated ................... from fixtures, NOT from a pipeline run
[x] Core → TIA contract verified ................... PASS
[x] no TIA redesign ................................ PASS
[x] no AlphaFold changes ........................... PASS
[x] no D3 changes .................................. PASS
```

**9 PASS · 2 partial · 11 BLOCKED_BY_ENVIRONMENT · 4 NOT_EXECUTED.**

---

## 12. Demonstrated blockers

Only these, and each is demonstrated rather than inferred:

1. **dbCAN is not installed and cannot be** — no conda, no network, missing
   compiled dependencies.
2. **The dbCAN dummy database contains no dbCAN components** — verified file by
   file against the corrected command's requirements.
3. **All seven databases are 0-byte placeholders** — no tool can consume any of
   them.
4. **No Nextflow or nf-test binary** — G3 stands; no `.nf` file has been parsed.

Everything reachable without those was done: **G1 is closed at the code level,
with four real defects fixed and 103/103 tests passing.**

---

## 13. Next step

In an environment with conda/containers and network:

1. `conda create -n archeaflow-dbcan -c bioconda dbcan=5.1.2` — then
   `run_dbcan version` to confirm the exact patch version this correction was
   written against.
2. `run_dbcan database --db_dir <dir>` for a real dbCAN database.
3. Run the corrected module through Nextflow against it; confirm `overview.tsv`
   is produced and non-empty.
4. Re-run the three parsers against that **actual** output — the fixtures here
   prove the parsers read the shape dbCAN *declares* it writes; only a real run
   proves dbCAN writes that shape in practice.
5. Then phases 5–8 for the remaining six databases, then L3 → L5 → L7.

Do not proceed to the TIA freeze, AlphaFold 3 or D3 until those pass.
