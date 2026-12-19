# ArcheaFlow: Usage

**Current as of 2026-08-22.**

## Before you start

ArcheaFlow expects **assembled archaeal genomes** (nucleotide FASTA) and
**locally prepared reference databases**. It does not assemble reads and it
does not download databases at run time. Both are deliberate: assembly is a
separate problem with its own tooling, and silently fetching ~150 GB mid-run
makes provenance and reproducibility much harder to reason about.

## Samplesheet

`--input` takes a two-column CSV with this exact header:

```csv
sample_id,fasta_path
GCA_900110615,/data/genomes/Hfx_volcanii.fna
GCA_000025685,/data/genomes/Hbt_salinarum.fna.gz
```

| Column | Requirement |
|---|---|
| `sample_id` | Unique across the samplesheet. No spaces. **Becomes the genome's canonical `genome_id`** in every output table, so choose something you are willing to see in your final data — an accession is ideal. |
| `fasta_path` | Path to a nucleotide assembly FASTA (`.fa`, `.fas`, `.fna`, `.fasta`, optionally `.gz`). Must exist at launch. |

The pipeline fails at startup on a missing column, an empty `sample_id`, a
duplicate `sample_id`, or a FASTA that does not exist — before any compute is
spent. The formal contract is in [`assets/schema_input.json`](../assets/schema_input.json).

## Databases

Every database must be present on the execution host before you launch. Sizes
and per-database instructions are in [`DATABASE_SETUP.md`](DATABASE_SETUP.md);
in brief:

| Parameter | Tool | Approx. size | Needed when |
|---|---|---|---|
| `--checkm2_db` | CheckM2 | a few GB | QC enabled |
| `--gtdbtk_db` | GTDB-Tk | ~98 GB | QC enabled |
| `--kraken2_db` | Kraken2 | 50–100 GB | QC enabled |
| `--busco_lineage` | BUSCO | small | QC enabled — archaeal ODB, e.g. `archaea_odb12.2` |
| `--dbcan_db` | dbCAN | moderate | annotation enabled |
| `--eggnog_db` | eggNOG-mapper | ~4 GB | annotation enabled |
| `--interproscan_db` | InterProScan | 100+ GB | annotation enabled |

ArcheaFlow validates each path at startup: it must be a directory, and it must
not be empty. Where a tool's layout is stable enough to check confidently
(Kraken2), a missing marker file is a hard failure; where it varies across
versions, you get a warning naming what was expected. The intent is to fail in
the first thirty seconds rather than four hours in.

**InterProScan needs a container.** InterProScan 5.x has no command-line flag
for its data directory, so ArcheaFlow bind-mounts `--interproscan_db` over the
container's data directory. Under `-profile conda` that mount cannot happen and
the module fails with an explanatory error, rather than annotating against
whatever data the conda package shipped. If you must use conda, run with
`--skip_annotation true`.

## Running the pipeline

```bash
nextflow run . \
  --input samplesheet.csv \
  --outdir results \
  --checkm2_db /db/checkm2 --gtdbtk_db /db/gtdbtk \
  --kraken2_db /db/kraken2 --busco_lineage /db/busco/archaea_odb10 \
  --dbcan_db /db/dbcan --eggnog_db /db/eggnog \
  --interproscan_db /db/interproscan \
  -profile docker
```

### Wire-check first

```bash
nextflow run . -profile test,docker -stub
```

This runs every process's `stub:` block: no tool executes, no database is read.
It confirms the DAG connects and channels line up. **It proves nothing about
scientific correctness**, and the resulting `software_versions.yml` is stamped
`execution: stub` so it can never be mistaken for evidence that tools ran.

### Resuming

```bash
nextflow run . -profile docker -resume [...]
```

### Parameters in a file

```bash
nextflow run . -params-file params.yaml -profile docker
```

```yaml
input: samplesheet.csv
outdir: results
checkm2_db: /db/checkm2
gtdbtk_db: /db/gtdbtk
kraken2_db: /db/kraken2
busco_lineage: /db/busco/archaea_odb10
dbcan_db: /db/dbcan
eggnog_db: /db/eggnog
interproscan_db: /db/interproscan
```

## Profiles

Profiles are supplied with `-profile` (single hyphen — it is a Nextflow option,
not a pipeline parameter) and can be combined comma-separated, e.g.
`-profile test,docker`.

| Profile | Effect |
|---|---|
| `docker` | Run tools in Docker containers. **The only path verified end to end.** |
| `singularity` | Singularity/Apptainer containers, for HPC. **Never executed** — see below. |
| `conda` | Conda environments. **Does not work on macOS**, and cannot run InterProScan anywhere — see below. |
| `mamba` | As `conda`, using mamba to solve. Same limitations. |
| `real` | Points every database parameter at a prepared local tree, sets `qc_gate_mode report_only`, and carries per-process resource overrides. **Does not by itself enable containers** — combine it: `-profile real,docker`. |
| `test` | Minimal synthetic inputs and dummy database paths, for stub runs only. |
| `debug` | Verbose output, no cleanup. |

Container images are pinned by tag. They are **not** pinned by digest, so an
upstream retag would change what runs; if you need bit-level reproducibility,
pin digests in your own config.

### What each profile has actually been run on

Stated because "supported" and "tested" are different claims, and only one of
these has produced a validated result.

**`docker`** — the reference path. Every canonical table, contract check and
report in this repository was produced under it.

**`singularity`** — images verified to exist (17 of 18 resolved on Galaxy
Depot; the eighteenth, InterProScan, pointed at a tag that returns 404 and now
uses the official image via `docker://`). **The profile itself has never been
executed.** Expect to debug it the first time.

**`conda` / `mamba` on Linux** — untested. The packages that fail on macOS have
working linux-64 builds, so it is plausible; it is not verified.

**`conda` / `mamba` on macOS — does not work**, for reasons outside this
pipeline:

- bioconda's osx-64 `kraken2` links against OpenMP but neither ships
  `libomp.dylib` nor depends on it, so `classify` aborts on load.
- bioconda publishes no osx-64 `interproscan` at all.
- GTDB-Tk needs `pplacer`, which is Linux-only.

Both broken packages have working linux-64 builds. Use Docker on macOS.

**`slurm` and other executor profiles** — never run. Site-specific settings
(partition, account, time limits) cannot be known in advance; supply them with
`-c`.

### Conda channels

Both profiles pin `conda-forge`, `bioconda` and `nodefaults`. The last matters:
mamba **merges** the host `~/.condarc` channels with the environment file's
rather than replacing them, so without `nodefaults` a machine configured with
`channels: [defaults]` pulls from Anaconda's commercially licensed
`repo.anaconda.com` regardless of what the profile declares.

## Skipping stages

| Flag | Effect |
|---|---|
| `--skip_qc` | Skips QC, taxonomy and their canonical tables |
| `--skip_annotation` | Skips gene prediction and annotation — **removes the protein, gene and CAZyme tables**, i.e. the records downstream analysis consumes |
| `--skip_comparative` | Skips Mash/FastANI |
| `--skip_phylogeny` | Currently a no-op — the phylogenomics track has no upstream marker source and never runs |
| `--skip_network` | Currently a no-op — not implemented in Core |
| `--skip_atlas` | Skips the end-of-run Genomic Atlas report only (QC MultiQC and CAZyme report unaffected) |

The last two are retained as forward-looking toggles and documented as
unavailable rather than removed or faked.

## QC gating

`--qc_gate_mode` controls what happens to genomes that fail QC:

- `report_only` (default) — record the verdict, analyse everything.
- `hard_gate` — only genomes whose MIMAG band appears in `gate.pass_bands`
  continue to annotation and comparative genomics.

`gate.pass_bands` lives in `assets/qc_thresholds.yml` and defaults to
`[high_quality, medium_quality]`. This is deliberately explicit: the band a
genome falls in and whether it should be analysed are different questions.
To retain low-quality genomes, add `low_quality` to that list — a decision you
make, rather than one the code makes for you.

```yaml
gate:
  pass_bands:
    - high_quality
    - medium_quality
    - low_quality   # retain marginal genomes
```

Override the whole file with `--qc_thresholds my_thresholds.yml`.

## Resources

Resource requests are capped by `--max_cpus`, `--max_memory` and `--max_time`,
which feed `process.resourceLimits`.

**Read this before running on anything smaller than a server.** The per-process
resource labels are inherited nf-core defaults and are far above measured need:

| Process | Measured peak RSS | Label requests |
|---|---|---|
| CheckM2 | 7.7 GB | 10 GB — about right |
| dbCAN | 2.8–3.4 GB | 72 GB (`process_high`) |
| Kraken2 | 2.3–3.4 GB | 9 GB |
| BUSCO | 0.34–0.57 GB | 10 GB |

Two consequences follow, and both look like other problems when they happen:

1. **Nextflow refuses to schedule** a task whose request exceeds the machine:
   `Process requirement exceeds available memory -- req: 72 GB; avail: 16 GB`,
   with the task never launching.
2. **Under Docker, the same request becomes `--memory 73728m`**, which the
   daemon refuses before the container's entrypoint runs — surfacing as
   **exit 125**. That looks exactly like a broken image, a bad mount or a
   permissions problem, and is none of them.

Cap both, from the command line rather than inside a profile:

```bash
nextflow run . -profile real,docker --max_cpus 8 --max_memory 12.GB
```

`params.max_cpus`/`max_memory` reach `resourceLimits` from CLI flags, but
**not** when set inside the same profile that activates them — config
evaluation order. A profile must override the `withLabel` blocks directly.

Bound the executor in aggregate too, or Nextflow will co-schedule containers
that individually fit and collectively don't:

```groovy
executor { name = 'local'; cpus = 10; memory = 10.GB }
```

`--max_time` behaves normally. Note that all labels scale with `task.attempt`,
so a single retry doubles the request.

**GTDB-Tk typically needs 64–128 GB of memory.** Setting `--max_memory` below
that will cause it to fail, usually well into the run. Size the cap to your
hardware and to GTDB-Tk's needs, not to the smallest process.

For institutional clusters, supply your own config with `-c my.config` setting
executor, queue and resource limits.

### macOS notes

- Nextflow needs `JAVA_HOME` set explicitly, e.g.
  `JAVA_HOME=/opt/miniconda3/envs/nextflow/lib/jvm`.
- **`-profile conda` does not work on macOS at all** — not only GTDB-Tk. See
  the profile notes above for which packages fail and why. Docker is the only
  route to a full multi-tool run locally; Apptainer on Linux/HPC is the
  intended deployment target, though that path has not yet been exercised.
- Under Docker on Apple Silicon, amd64 biocontainers run under emulation:
  expect roughly 1.5× the conda wall time (dbCAN across five genomes: 12m55s
  conda, 20m10s Docker). Results are unaffected — the dbCAN `overview.tsv` is
  byte-identical between the two.
- The warning *"Task runtime metrics are not reported when using macOS without
  a container engine"* is misleading: `peak_rss` **is** reported when Docker is
  active.

## Troubleshooting

**"is an empty directory"** — the database path exists but nothing is in it.
Usually an archive extracted into a nested subdirectory; point the parameter at
that subdirectory.

**"does not match the database supplied via --interproscan_db"** — the
bind-mount did not take effect, so InterProScan would read the container's own
data. Check you are running with `-profile docker` or `singularity`.

**"duplicate sample_id(s) in samplesheet"** — `sample_id` is the canonical
genome identifier and must be unique; duplicates would silently merge two
genomes' results.

**`exit 125` from a container that never starts** — the process asked for more
memory than the Docker VM has, and the daemon refused the `docker run` before
the entrypoint. Not a mount, image or permissions problem. Cap with
`--max_cpus` / `--max_memory` (see Resources).

**`Unknown configuration profile`** when running a test script directly —
Nextflow loads `nextflow.config` from the launch directory and from the
script's own directory, neither of which is the repository root. Launch from
the repository root, or pass `-c`.

**A module behaves differently in an isolated test than in a real run** — a
standalone run outside the repository root never loads `conf/modules.config`,
so every process executes with empty `task.ext.args`. trimAl silently becomes a
no-op, IQ-TREE runs without bootstraps, Prodigal without `-p single`. Check the
config actually loaded before investigating the tool.

**`'str' object has no attribute 'decode'` from dbCAN** — dbCAN 5.1.2 pins
`pyhmmer==0.11.0` in its `pyproject.toml`, which conda does not read, so the
solver may install 0.12.1, which returns `str` where dbCAN calls `.decode()`.
`modules/local/dbcan/environment.yml` pins `pyhmmer=0.11.0` and `python=3.12`;
do not relax it.

**`-with-trace <path>` appears not to write** — the trace lands at
`<outdir>/pipeline_info/execution_trace_*.txt` regardless of the path given.

**Internal stop codon errors during canonical table building** — a predicted
protein contains a stop codon mid-sequence, meaning the translation is wrong.
ArcheaFlow refuses to strip it, because doing so would fabricate a protein the
genome does not encode. Investigate the assembly or gene call for that genome.
