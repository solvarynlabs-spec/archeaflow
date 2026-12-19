# lib/

Nextflow autoloads any `.groovy` classes placed in this directory — it's
for **pipeline-internal Groovy utility code**: parameter validation
helpers, custom exceptions, small classes shared across `main.nf` and
the subworkflows. This is the same role `lib/` plays in the nf-core
template (`WorkflowMain.groovy`, `NfcoreTemplate.groovy`, etc.).

It is **not** the place for Python scripts. Nextflow doesn't autoload
or execute anything from `lib/` other than Groovy classes — a
`validators.py` or `parser.py` dropped in here would just sit unused.

If a process needs a helper script (Python, R, awk, whatever), it goes
in **`bin/`** at the pipeline root instead. Nextflow adds `bin/` to
`$PATH` for every process, so a script placed there can be called
directly from a module's `script:` block (e.g. `parse_qc_report.py
$tsv`) without any extra `path` input wiring — as long as it's
executable (`chmod +x`) and has a shebang line.

TODO: add the first Groovy utility class here once there's a concrete
need — e.g. a `WorkflowArcheaflow.groovy` that validates
`params.qc_thresholds` against a schema before the pipeline starts.
