# tests/

Uses [nf-test](https://www.nf-test.com) (the current nf-core standard,
replacing pytest-workflow). Install and run:

```
conda install -c bioconda nf-test
nf-test test tests/subworkflows/local/assembly_qc/main.nf.test
```

Layout mirrors the pipeline: `tests/modules/local/<tool>/main.nf.test`
for a single module in isolation, `tests/subworkflows/local/<name>/main.nf.test`
for a subworkflow, and (once `main.nf` grows workflow-level tests)
`tests/workflow/main.nf.test` for the whole pipeline.

Currently covered (against small synthetic FASTAs under each test's own
`test_data/`, generated for the test only — not real haloarchaeal
sequence):
- `subworkflows/local/assembly_qc`
- `subworkflows/local/genome_qc`
- `subworkflows/local/qc`
- `subworkflows/local/functional_annotation`
- `modules/local/canonical_tables`
- `modules/local/multiqc_genomic` (`ATLAS_TABLES`)

Still needed:
- `tests/subworkflows/local/comparative_genomics` — the only one of the
  5 subworkflows with no nf-test yet. Its two tracks (Mash+FastANI
  distances; MAFFT->TrimAl->IQ-TREE phylogenomics) both operate on the
  whole genome collection at once rather than per-sample, so its test
  fixture needs at least 2-3 small genomes, not 1 — that's the main
  reason it hasn't been written alongside the others.
- more `tests/modules/local/*` isolation tests; canonical tables and the
  Atlas have one, but most modules are covered only by subworkflows.
- a `tests/workflow/main.nf.test` running the full `-profile test`
  end-to-end. Note `conf/test.config` as it stands doesn't set
  `skip_qc`/`skip_annotation` or any of the `*_db` params, so
  `-profile test,conda` will currently stop at `ARCHEAFLOW`'s
  `requireParams` check rather than actually running — decide whether
  the test profile should skip the DB-dependent stages or stub the DB
  params before writing this test, not after.
