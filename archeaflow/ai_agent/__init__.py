"""Parent Agent for ArcheaFlow.

V1 is read-only. This package inspects completed run directories and
summarises validated evidence. It never executes the pipeline, never mutates
a run directory, and never becomes a second authority for any ArcheaFlow
contract.

The scientific authority is ArcheaFlow itself. Every module here reuses an
existing deterministic component rather than reimplementing it; see the
module docstrings for the specific artefact each tool is authoritative for.
"""

__version__ = "0.1.0"