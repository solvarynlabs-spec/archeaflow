#!/usr/bin/env python3
"""
archeaflow_build.py — entry point for the canonical builders.

WHY THIS EXISTS (it is not an extra layer for its own sake):

Nextflow stages the whole `bin/` tree into a task's environment but adds
only `bin/` itself to PATH — **not** subdirectories. The builders live in
`bin/builders/`, so `build_protein_table.py` is present in the task but
not executable by name, and a module calling it directly would fail with
"command not found". That is a real defect the CANONICAL_TABLES module hit.

The alternatives were: move eight builders up into `bin/` (a restructure
that would break every existing import of `builder_common` and
`sequence_identity`, and flatten a deliberate layout), or write eight
near-identical shim scripts (duplication of exactly the kind the
architecture rules forbid). This is one file that forwards argv to the
real builder, which keeps `bin/builders/` intact and adds no logic.

Usage:
    archeaflow_build.py <builder> [builder args...]

    archeaflow_build.py protein_table --faa-dir prodigal_faa -o out.tsv

`<builder>` is the module name with or without the `build_` prefix and
`.py` suffix, so `protein_table`, `build_protein_table` and
`build_protein_table.py` all work.
"""

import runpy
import sys
from pathlib import Path

__version__ = "1.0.0"

BUILDERS_DIR = Path(__file__).resolve().parent / "builders"


def available():
    return sorted(
        p.stem.replace("build_", "", 1)
        for p in BUILDERS_DIR.glob("build_*.py")
    )


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        print("Available builders:")
        for name in available():
            print(f"  {name}")
        return 0 if len(sys.argv) >= 2 else 2

    requested = sys.argv[1]
    stem = requested[:-3] if requested.endswith(".py") else requested
    if not stem.startswith("build_"):
        stem = f"build_{stem}"

    target = BUILDERS_DIR / f"{stem}.py"
    if not target.exists():
        print(
            f"archeaflow_build: no such builder {requested!r} "
            f"(looked for {target}).\nAvailable: {', '.join(available())}",
            file=sys.stderr,
        )
        return 2

    # The builders import their siblings (`builder_common`,
    # `sequence_identity`) by bare name, so bin/builders must be on
    # sys.path exactly as it is when one is run directly from that
    # directory. builder_common resolves bin/parsers itself from __file__.
    sys.path.insert(0, str(BUILDERS_DIR))

    # Hand the builder the argv it would have seen if invoked directly,
    # and run it as __main__ so its `if __name__ == "__main__"` fires.
    sys.argv = [str(target)] + sys.argv[2:]
    runpy.run_path(str(target), run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
