# ArcheaFlow — Database Setup

**Current as of 2026-08-22.** Five of the seven databases have now been staged
for real and exercised by a full pipeline run; the dbCAN caveats below are
resolved. See the inventory for what remains outstanding.

> **Validate before you launch.** After preparing any database, run:
>
> ```bash
> bin/validate_databases.py --check-tools \
>     --dbcan-db /db/dbcan --eggnog-db /db/eggnog \
>     --interproscan-db /db/interproscan --gtdbtk-db /db/gtdbtk \
>     --checkm2-db /db/checkm2 --busco-lineage /db/busco/archaea_odb10 \
>     --kraken2-db /db/kraken2 -o db_validation
> ```
>
> It reports each database's state and exits non-zero if a **configured**
> database is broken. Databases you did not configure are reported, not
> failed — partial configuration is legitimate when stages are skipped.
>
> **It stops at `STRUCTURALLY_VALID` by design.** No directory inspection can
> establish `EXECUTED`, `OUTPUT_VALIDATED` or `PRODUCTION_READY`; only a real
> pipeline run can, and the tool says so rather than implying otherwise.

## Where databases live

Production databases stay **external to the repository**. Point the
`--*_db` parameters at them.

`tests/workflow/test_data/dummy_db/` is a **stub fixture tree of empty
placeholders** for wiring validation (`-stub` runs). Do not put a real
database there: it is ~150 GB across seven databases, and anything under that
path is inside the git working tree. The validator warns if it finds a
production-sized database there.

## dbCAN 5.1.2 — required components

Confirmed against the dbCAN source (`dbcan/constants/databases_constants.py`):

| Component | Needed for |
|---|---|
| `dbCAN.hmm` | **required** — CAZyme HMM search |
| `dbCAN-sub.hmm` | **required** — subfamily/substrate HMM |
| `CAZy.dmnd` | **required** — DIAMOND CAZy search |
| `PUL.dmnd`, `dbCAN-PUL.xlsx`, `fam-substrate-mapping.tsv` | substrate prediction |
| `STP.hmm`, `TF.hmm`, `TCDB.dmnd` | CGC identification |
| `sulfatlas_db.dmnd`, `peptidase_db.dmnd` | sulfatase / peptidase annotation |

Prepare with:

```bash
run_dbcan database --db_dir /db/dbcan
```

### pyHMMER pin — do not remove

dbCAN 5.1.2 declares `pyhmmer==0.11.0` in its own `pyproject.toml` and calls
`.decode()` on pyHMMER attributes that later versions return as `str`. With
pyHMMER 0.12.1 the run dies at the dbCAN-sub stage with
`AttributeError: 'str' object has no attribute 'decode'`.

`modules/local/dbcan/environment.yml` therefore pins both `pyhmmer=0.11.0`
and `python=3.12`. Conda does not read `pyproject.toml`, so without these pins
the solver is free to install an incompatible pyHMMER.


---

## Original per-database notes

ArcheaFlow's Git repository distributes **software only**. Reference
databases are never committed, never embedded in containers, and never
downloaded automatically on every run — you prepare them once, store
them wherever you like, and point ArcheaFlow at them with `--*_db` /
`--busco_lineage` parameters.

```
GitHub  ─(clone)─>  ArcheaFlow software  ─(you configure)─>  your database store  ─>  tool  ─>  parser  ─>  builder  ─>  canonical dataset
```

## Quick start

```bash
mkdir -p ~/ArcheaFlow_DB
# ... prepare each database into its own subdirectory (see below) ...

nextflow run . -profile conda \
    --input samplesheet.csv \
    --checkm2_db       ~/ArcheaFlow_DB/checkm2 \
    --gtdbtk_db        ~/ArcheaFlow_DB/gtdbtk \
    --kraken2_db       ~/ArcheaFlow_DB/kraken2 \
    --busco_lineage    ~/ArcheaFlow_DB/busco/archaea_odb10 \
    --dbcan_db         ~/ArcheaFlow_DB/dbcan \
    --eggnog_db        ~/ArcheaFlow_DB/eggnog \
    --interproscan_db  ~/ArcheaFlow_DB/interproscan \
    --outdir results
```

`~/ArcheaFlow_DB/` is a suggestion, not a requirement — nothing in
ArcheaFlow hard-codes it (verified: `grep -rn "ArcheaFlow_DB"` across
the repo returns nothing outside this doc). Point the `--*_db` params
at wherever you actually keep them, on any OS.

## Why there's no database manifest file

The hardening brief this document responds to asks for "a single
coherent mechanism... prefer an nf-core-inspired database manifest
**when multiple databases must be selected/configured independently**."
ArcheaFlow's actual need doesn't meet that bar: 7 databases, each used
by exactly one tool, each supplied as exactly one path, with no
per-run choice among *multiple* candidate GTDB-Tk releases or Kraken2
builds to select between. The 7 `--*_db`/`--busco_lineage` parameters
already ARE that single coherent mechanism, and they're simpler to
read, set, and debug than a CSV/YAML layer that would just re-express
the same 7 name→path pairs with more ceremony. Building one anyway
would be exactly the over-engineering the brief also explicitly warns
against. If ArcheaFlow ever needs to support *choosing between*
multiple database versions/sources at runtime, that's when a manifest
earns its complexity — not before.

What a manifest would have bought — explicit per-database version
tracking — is handled below (per-database `_version` parameters)
without the extra indirection.

## Database inventory

Built from the actual current pins in `modules/local/*/environment.yml`
and `nextflow.config`, not assumed.

| Tool | Process | Pinned version | DB required? | Passed as | Acquisition |
|---|---|---|---|---|---|
| CheckM2 | `CHECKM2` | 1.1.0 | Required (`skip_qc=false`) | `--database_path` | Tool-native: `checkm2 database --download` |
| GTDB-Tk | `GTDBTK` | 2.7.2 | Required (`skip_qc=false`) | `GTDBTK_DATA_PATH` env var | Manual download (official archive) |
| Kraken2 | `KRAKEN2` | 2.1.3 | Required (`skip_qc=false`) | `--db` | Tool-native: `kraken2-build`, or a pre-built index |
| BUSCO | `BUSCO` | 6.1.0 | Required (`skip_qc=false`) | `-l` (offline lineage dir) | Tool-native: `busco --download` |
| dbCAN | `DBCAN` | 5.1.2 | Required (`skip_annotation=false`) | `--db_dir` | Tool-native (see caveat below) |
| eggNOG-mapper | `EGGNOGMAPPER` | 2.1.12 | Required (`skip_annotation=false`) | `--data_dir` | Tool-native: `download_eggnog_data.py` |
| InterProScan | `INTERPROSCAN` | 5.78_109.0 | Required (`skip_annotation=false`) | **Not currently wired — see caveat** | Manual download (official archive) |

Every one of these is gated by `requireParams()` (fails immediately,
by name, if the param wasn't supplied at all) and then
`checkIfExists: true` (fails immediately if the path doesn't exist) —
both run before any compute starts. Several also get a deeper
`validateDatabase()` check (existence of specific expected files, not
just the directory) — see "Validation" below for exactly which, and
why not all seven.

**Both previously-confirmed problems are now resolved:**

- **dbCAN's module CLI — FIXED, and the module has since run for real.**
  Two separate faults, found in that order. First, `conf/modules.config` carried
  `ext.args '--cgc_substrate'`, which is run_dbcan 4.x syntax; 5.1.2's click
  `easy_substrate` rejects it outright (*"No such option '--cgc_substrate'.
  Did you mean '--substrate_scors'?"*, exit 2 in seconds). The correct value is
  **empty** — `easy_substrate` performs substrate prediction by design. Second,
  the pyHMMER pin below. With both fixed, `PRODIGAL → DBCAN` completed on all
  five reference genomes.

  Two cosmetic upstream quirks you will see and can ignore: dbCAN 5.1.2 emits
  click `UserWarning`s that `--output_dir` and `--db_dir` are declared more than
  once in its own option list, and its own option name is misspelled
  `--substrate_scors`.

- **InterProScan's database — FIXED.** InterProScan 5.x has no data-directory
  flag (`--datadir` belongs to InterProScan 6, a different pipeline), so the
  database is **bind-mounted over the container's data directory** via
  `containerOptions`. The module refuses to run blind: no container engine →
  fail; mount target missing or empty → fail; mounted contents ≠ supplied
  contents → fail, printing both listings. Consequence: annotation requires
  docker or singularity. Under `-profile conda`, use `--skip_annotation true`.

**Remaining caveat, new:** the InterProScan database itself has not been staged
or validated against a real run — the mechanism is fixed, the data is still
`DECLARED`.

## Per-database setup

### CheckM2 (~/ArcheaFlow_DB/checkm2)
```bash
checkm2 database --download --path ~/ArcheaFlow_DB/checkm2
```
Tool-native download (Zenodo-hosted, DOI-versioned). Expected layout:
`CheckM2_database/uniref100.KO.1.dmnd` under the path you give — this
pipeline's `validateDatabase()` checks for exactly that. Alternative:
set the `CHECKM2DB` environment variable instead of `--checkm2_db`, if
you'd rather manage it that way outside ArcheaFlow (`--checkm2_db`
still needs to be set for `requireParams` either way).

### GTDB-Tk (~/ArcheaFlow_DB/gtdbtk)
```bash
wget https://data.gtdb.ecogenomic.org/releases/latest/auxillary_files/gtdbtk_package/full_package/gtdbtk_data.tar.gz
tar xvzf gtdbtk_data.tar.gz -C ~/ArcheaFlow_DB/gtdbtk --strip-components=1
```
**~98 GB** for Release 232 (the current release as of this pass —
down from 198 GB in earlier releases after GTDB-Tk 2.7.0 switched to a
pre-sketched skani format; confirm you're matching the release your
pinned GTDB-Tk version — 2.7.2 here — actually expects, since GTDB-Tk
enforces this compatibility itself and will refuse an incompatible
release). No tool-native downloader is bundled; the archive comes as
one file or a split multi-part archive from the official mirror. This
pipeline sets `GTDBTK_DATA_PATH` from `--gtdbtk_db` for you — you
don't set that variable yourself.

### Kraken2 (~/ArcheaFlow_DB/kraken2)
```bash
kraken2-build --standard --db ~/ArcheaFlow_DB/kraken2
# or, much faster: download a pre-built index from
# https://benlangmead.github.io/aws-indexes/k2 and extract it here
```
Standard RefSeq-based db is roughly **50-100 GB** depending on exactly
which set you build; pre-built indexes from the Langmead lab mirror
(linked above) include smaller, faster-to-obtain options (e.g.
`k2_standard_08gb`) that may suit a QC-screening use case better than
the full standard build — worth considering since Kraken2's role here
is contamination screening (`docs/ARCHITECTURE.md` §5), not primary
taxonomy. Expected layout: `hash.k2d`, `opts.k2d`, `taxo.k2d` directly
in the directory — both acquisition paths produce this.

### BUSCO lineage (~/ArcheaFlow_DB/busco/archaea_odb10)
```bash
busco --download archaea_odb10 --download_path ~/ArcheaFlow_DB/busco
```
Tool-native download. Point `--busco_lineage` at the resulting
`archaea_odb10/` directory specifically (not the parent
`--download_path`), matching `modules/local/busco/main.nf`'s `-l
$lineage_dataset --offline` invocation. `archaea_odb10` is the
sensible default for haloarchaea; override via `task.ext.args` in
`conf/modules.config` if you ever need a different lineage.

### dbCAN (~/ArcheaFlow_DB/dbcan)

**Verified complete on 2026-08-14** at `~/db/archeaflow/dbcan`, ~4.9 GB total.
The module's three-tier preflight passes against exactly this content:

```
CAZy.dmnd            2.1 G      dbCAN-sub.hmm        2.3 G
dbCAN.hmm            124 M      peptidase_db.dmnd    318 M
sulfatlas_db.dmnd     99 M      TCDB.dmnd             14 M
STP.hmm               11 M      PUL.dmnd, TF.dmnd, TF.hmm
dbCAN-PUL.xlsx                  fam-substrate-mapping.tsv
```

**A partial download will not announce itself.** An earlier copy at
`$HOME/dbcan_db_5.1.2` was missing `dbCAN-sub.hmm` and `TF.dmnd` — enough to
start, not enough to finish. Check for all of the above, not just for a
non-empty directory.

Keep the tree **outside the repository**. It must never sit at the stub fixture
path (`tests/workflow/test_data/dummy_db/dbcan/`), where CI's 5 MB file check
would either fail or, worse, pass because the tree is gitignored.

Acquisition method not re-verified in this pass beyond confirming the
tool has a `database` subcommand (`run_dbcan database --help`) — given
the module's invocation is already confirmed broken independent of the
database question, resolve that first (see `modules/local/dbcan/
main.nf`), then re-check the current database acquisition step against
whatever subcommand/invocation you land on.

### eggNOG-mapper (~/ArcheaFlow_DB/eggnog)
```bash
download_eggnog_data.py --data_dir ~/ArcheaFlow_DB/eggnog -y
```
Tool-native download. This pipeline runs eggNOG-mapper in `-m diamond`
mode (`modules/local/eggnogmapper/main.nf`), which only needs
`eggnog.db` + `eggnog_proteins.dmnd` (**~4 GB** total) — the optional
per-taxonomic-level HMM databases (up to ~80 GB) are for `-m hmmer`
mode and aren't needed here; don't download them unless you change
that mode. Expected layout: `eggnog.db` and `eggnog_proteins.dmnd`
directly in the directory.

### InterProScan (~/ArcheaFlow_DB/interproscan)
Manual download from the official InterProScan 5.x release archive
matching the pinned version (5.78-109.0) — **100+ GB** uncompressed
for the full member-database set. **Do not spend time on this until
the module's wiring problem above is fixed** — the database isn't
reaching the tool regardless of how carefully it's prepared right now.

## Local storage & Git safety

`.gitignore` already excludes `__pycache__/`, `.pytest_cache/`,
Nextflow `work/`/`.nextflow/`/results dirs, and nf-test's cache
(added in the previous pass). It does **not** need entries for
`~/ArcheaFlow_DB/` or similar — that directory lives outside the
repository entirely by construction (it's a `--param` value, never a
path under the repo), so there's nothing for Git to accidentally pick
up. Verified by search: nothing under the repo tree currently writes
into or reads from a repo-relative database path — every `--*_db`
default is `null`, forcing an explicit, external path every time.

The one thing worth double-checking yourself before a real run: if you
ever *do* stage a database temporarily under the repo (e.g. while
testing), `git status` before committing — `.gitignore`'s existing
`work/`/`results/` patterns won't catch an arbitrarily-named database
directory sitting somewhere else in the tree.

## Validation ("preflight")

Implemented in `workflows/archeaflow.nf` (`validateDatabase()`),
calibrated to actual confidence in each tool's layout — not every
database gets the same strictness, and that's a deliberate,
documented choice, not an oversight:

| Database | Checked | On failure |
|---|---|---|
| Kraken2 | `hash.k2d`, `opts.k2d`, `taxo.k2d` | **Hard fail** — this convention is long-stable and well-documented |
| CheckM2 | `uniref100.KO.1.dmnd` or `CheckM2_database/` | Warn, continue |
| GTDB-Tk | `taxonomy/`, `markers/`, `metadata/`, `msa/` | Warn, continue |
| BUSCO lineage | `dataset.cfg`, `hmms/` | Warn, continue |
| eggNOG-mapper | `eggnog.db`, `eggnog_proteins.dmnd` | Warn, continue |
| dbCAN | Three tiers, in `modules/local/dbcan/main.nf` | **Tier 1 hard fail** on the step-1 databases (`CAZy.dmnd`, `dbCAN.hmm`, `dbCAN-sub.hmm`); **tier 2 hard fail** on the CGC databases; **tier 3 warn** on substrate databases |
| InterProScan | Mount target exists, non-empty, and its contents match `--interproscan_db` | **Hard fail**, printing both listings |
| All databases | Directory is non-empty | **Hard fail** |

Warn-vs-hard-fail is about confidence in the check being *correct*
across tool versions, not about how important the database is — a
wrong hard-fail (rejecting a genuinely valid database organized
slightly differently than expected) is worse than a missed warning.

**dbCAN's tier 1 is the exception that proves the rule, and it is hard-fail for
a specific reason.** Without its step-1 databases dbCAN does not exit non-zero:
it logs an error and writes an **empty `overview.tsv`**, which reads downstream
as *"this genome has no CAZymes"* — a plausible, entirely wrong biological
result. A hard fail is the only way to distinguish that from the real zero-hit
case. The module accordingly treats a *missing* `overview.tsv` as a hard
failure and a *header-only* one as a valid biological result, which are
genuinely different situations.

The empty-directory check exists for the same reason at a coarser grain: the
failure that actually happens in practice is a mount that did not attach, or an
archive that extracted into a nested subdirectory.
Tested against both a complete and a deliberately incomplete Kraken2
database (`tests/workflow/main.nf.test`) — the hard-fail path is
verified, not just written.

Every check runs during DAG setup, before any task is submitted — a
bad database fails in seconds, not after a multi-hour tool run.

## Provenance

Tool versions: every module already writes `versions.yml`
(standard nf-core convention, unchanged by this pass) — collected
pipeline-wide, one source of truth, not duplicated per data row (see
`docs/DATA_CONTRACTS.md`'s own provenance note for the parallel
reasoning at the data-contract layer).

Database versions are a different problem: unlike tool versions, most
of these databases don't expose a version string a script can reliably
extract (a GTDB-Tk release number or a Kraken2 build date isn't
embedded in a queryable way inside the database directory itself).
Rather than guess at auto-detection and risk a wrong version being
silently recorded, database version is **user-tracked**: note what
release you downloaded (e.g. "GTDB-Tk R232") wherever you record your
run's parameters — a README next to your `~/ArcheaFlow_DB/`, a run
notebook, or your own lab's convention. This document's per-database
sections above give you the version each pinned tool actually expects,
so you know what to write down.

## Test vs. production

`tests/workflow/test_data/dummy_db/` are placeholder directories with
empty marker files matching each tool's expected layout closely enough
to pass `validateDatabase()` and `-stub-run` — **not real databases,
not usable for a real result**. `conf/test.config` points at them and
says so in its own header comment. Never point a production `--*_db`
flag at anything under `tests/`.

## Resumability

Checked directly (`grep -rln "wget\|curl\|download" modules/local/*/main.nf`):
no module downloads anything itself — every database arrives as a
pre-supplied, already-prepared path (`checkIfExists: true` on all of
them). `-resume` therefore can't trigger a redundant database
download, because none of these processes ever download one in the
first place; database preparation (the commands in "Per-database
setup" above) is a step you run once, entirely outside Nextflow, before
`nextflow run` ever starts.

## Offline use

Once every database is prepared locally, ArcheaFlow needs no network
access to run — every `path` input above is a local file/directory,
and no module's `script:` block makes a network call. Internet access
is only needed for: initial database preparation (this document),
initial conda environment creation (`-profile conda`, first run per
tool — cached afterward in `.nextflow`'s conda cache, not
re-fetched by `-resume` or subsequent runs), and container image pulls
(`-profile singularity`/`-profile docker`, also cached locally after
the first pull).

## Licensing

Redistribution status, checked against each tool's own documentation
rather than assumed — this pipeline doesn't redistribute any of these
regardless, since none are committed to Git, but knowing the terms
matters if you plan to share a prepared `~/ArcheaFlow_DB/` with
collaborators:
- **CheckM2**, **GTDB-Tk**, **Kraken2** (via NCBI RefSeq/GenBank),
  **BUSCO** (OrthoDB-derived), **eggNOG-mapper**: openly redistributable
  research data, no special access restrictions.
- **dbCAN**: openly available, no restriction found.
- **InterProScan**: bundles member databases (Pfam, PANTHER, etc.)
  with heterogeneous individual licenses — check the official
  InterProScan distribution's own licensing notes before redistributing
  a prepared copy, rather than assuming.

Not a substitute for reading each tool's actual license — this is a
starting point for what to check, not a legal determination.

## Checksums

Not fabricated for any database here — per the hardening brief's own
instruction ("where the official source does not provide checksums, do
not invent them"). Where the official source publishes one (GTDB-Tk's
release archives are the most likely to; check the download page for
the release you use), record it alongside your own version notes
(see "Provenance" above). None are hard-coded into this pipeline's
validation — `validateDatabase()` checks structure, not archive
integrity, deliberately (checksumming a 100GB directory on every run
would be a real performance cost for a check that only matters once,
at download time).

## Final acceptance checklist

Mapped against the hardening brief's own 29-item checklist, honestly —
unchecked items are unchecked, not reworded to look closer to done
than they are.

- [x] Actual database dependencies inventoried (table above, built from real pins, not assumed)
- [x] Speculative databases excluded (7 listed = 7 actually used; none invented)
- [x] Production databases external (every `--*_db` defaults to `null`, forces an explicit external path)
- [x] Databases not committed to Git (verified: repo is 1.7MB, no file >10MB)
- [x] Databases not embedded in containers (standard bioconda/biocontainers reliance; databases always external `path` inputs)
- [x] Acquisition strategy defined per database (per-database sections above)
- [x] Database versions explicit (documented per-database; GTDB-Tk enforces compatibility itself)
- [ ] Tool/database compatibility fully verified — verified for GTDB-Tk/CheckM2/eggNOG-mapper (current docs checked); **not** verified for dbCAN (CLI confirmed broken) or InterProScan (wiring confirmed broken)
- [x] Database configuration user-controlled (plain `--param`, no hard-coding)
- [x] No developer-specific paths exist (checked directly, none found)
- [x] Database validation/preflight works (`validateDatabase()`, tested both pass and fail paths)
- [x] Missing database failures are clear (`checkIfExists` + `validateDatabase` messages, both tested)
- [x] Test resources separated from production (`tests/workflow/test_data/dummy_db/` vs. `~/ArcheaFlow_DB/`, documented)
- [x] Test profile doesn't require huge production databases (dummy fixtures + `-stub-run`)
- [ ] Parser tests use actual tool output where possible — true for the 13 pre-existing parsers (per their own README) and the new `prodigal.py`; not newly re-verified against real dbCAN/InterProScan output this pass, since those tools' invocations are confirmed broken first
- [x] Builder tests use actual parsed output (35 passing tests, `tests/bin/builders/`)
- [ ] GTDB-Tk integration validated — CLI/database requirements confirmed via current docs; **not** run for real (no database in this environment)
- [ ] dbCAN integration validated — confirmed broken, not validated as working
- [ ] CheckM2 integration validated — CLI/database requirements confirmed via current docs; **not** run for real
- [ ] Kraken2 integration validated — same as CheckM2
- [x] Other database-dependent tools audited (BUSCO, eggNOG-mapper, InterProScan all reviewed; InterProScan's bug found this way)
- [x] Identifiers survive parser/builder transitions (verified by `tests/bin/builders/test_integration.py`'s identity-chain assertions)
- [~] Database provenance retained — tool-version provenance yes (`versions.yml`); database-version provenance is documented-as-manual, not automated (see "Provenance" above)
- [x] Database source/version documented (this document)
- [x] Database setup documentation exists (this document)
- [x] Normal-PC usage documented (Quick start above; no HPC/cloud assumed anywhere)
- [x] Git repository clean of production databases (verified)
- [x] nf-test passes (3/3, `tests/workflow/main.nf.test`)
- [ ] Real integration test passes — not executed, no real tools available in this environment
- [ ] Real end-to-end test passes for the currently implemented chain — same reason

**9 of 29 unchecked or partial**, all for the identical underlying
reason: no real bioinformatics tool has executed in this environment,
and 2 of 7 database-dependent modules are confirmed broken independent
of that. Nothing on this list is unchecked because it wasn't attempted
— each one is unchecked because it genuinely can't be honestly checked
without either real tool/database access or the two module fixes this
document points at precisely.

---

## Database fingerprinting

ArcheaFlow records a content fingerprint for every reference database it uses.
The fingerprint travels with the results in `canonical/provenance.yml`, so a
report or a canonical table can be traced to the exact database contents that
produced it.

### Why a fingerprint rather than a version

Most reference databases do not carry a machine-readable version. dbCAN ships
a dated tarball, CheckM2's is embedded in a file the tool does not expose,
Kraken2's depends on when the index was built. Recording "dbCAN 13" would be a
claim the files do not support.

A fingerprint makes no claim about which release a database is. It states that
these files, at these sizes, produced these results — and that a later run
either used the same files or did not.

### How it is computed

`bin/fingerprint_database.py` builds a manifest of `filename size` for every
file in the database directory, sorted, then hashes it. The first 16 characters
are recorded.

Contents rather than mtimes, so a re-download of identical files fingerprints
identically. Sizes rather than full checksums, so a 98 GB GTDB-Tk database does
not take an hour to stamp.

### Stamping a database

```bash
python3 bin/fingerprint_database.py --db-dir ~/db/archeaflow/dbcan --name dbcan
```

Writes `.archeaflow_fingerprint.json` into the database directory. Do this once
per database after downloading; the pipeline reads the stamp rather than
recomputing it.

Stamp all configured databases:

```bash
for db in dbcan checkm2 kraken2 busco eggnog; do
  python3 bin/fingerprint_database.py --db-dir ~/db/archeaflow/$db --name $db
done
```

### What appears in provenance

```yaml
databases:
  dbcan:
    path: /Users/you/db/archeaflow/dbcan
    status: FINGERPRINTED
    fingerprint: 5966cc0b03815c8c
    n_files: 14
    total_bytes: 5624831234
```

`status` is `FINGERPRINTED` when a stamp was found, `ABSENT` when the directory
was not present, and `UNSTAMPED` when it exists but has no stamp.

**An `ABSENT` record is not a failure by itself** — a skipped tool has no
database. It is a failure when the tool ran, and the canonical validator checks
that at least one database is fingerprinted for any run that produced
annotation.

### Verifying a database has not changed

```bash
python3 bin/fingerprint_database.py --db-dir ~/db/archeaflow/dbcan --name dbcan --check
```

Recomputes and compares against the stored stamp. A mismatch means the contents
changed since stamping — which invalidates the comparability of any results
carrying the old fingerprint.

### What the fingerprint does not do

It does not verify integrity. Sizes catch replacement and truncation; they do
not catch a corrupted byte inside a file of unchanged length. For integrity, use
the checksums the database provider publishes.

It does not identify a release. Two people with fingerprint `5966cc0b` have the
same files. Neither of them knows from that which dbCAN version it is.
