"""
Architecture invariants for ArcheaFlow.

These tests do not check that the pipeline produces correct science. They check
that the repository still has the shape described in docs/ARCHITECTURE.md, so
that the laws in that document remain mechanically true rather than aspirational.

Each test cites the law it enforces (AF-n). When a test fails, read the cited
section of docs/ARCHITECTURE.md before changing either the code or the test.

Design notes
------------
* Every check degrades to a skip when the directory it inspects does not exist,
  so the suite is usable in a partially built tree.
* Known, deliberate departures from a law live in the EXCEPTIONS table below,
  with a reason. An exception is a decision on the record; a silently passing
  test is not.
* Source inspection uses the `ast` module rather than regular expressions
  wherever the question is about code structure (imports, calls). Regular
  expressions are used only where the question is genuinely about text
  (a filename appearing in a string literal).

Run with:  pytest tests/architecture -v
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import pytest


# ---------------------------------------------------------------------------
# Repository layout
# ---------------------------------------------------------------------------

def find_repository_root(start: Path) -> Path:
    """
    Walk upward from `start` until a directory containing main.nf is found.

    Falls back to three levels up from this file (tests/architecture/ -> repo
    root), which is the expected layout, so the suite still works if main.nf is
    temporarily absent.
    """
    for candidate in [start, *start.parents]:
        if (candidate / "main.nf").is_file():
            return candidate
    return start.parents[1]


REPO_ROOT = find_repository_root(Path(__file__).resolve().parent)

BIN_DIR = REPO_ROOT / "bin"
PARSERS_DIR = BIN_DIR / "parsers"
BUILDERS_DIR = BIN_DIR / "builders"
DISPATCHER = BIN_DIR / "archeaflow_build.py"

DOCS_DIR = REPO_ROOT / "docs"
DATA_CONTRACTS = DOCS_DIR / "DATA_CONTRACTS.md"

ORCHESTRATION_DIRS = [
    REPO_ROOT / "modules",
    REPO_ROOT / "subworkflows",
    REPO_ROOT / "workflows",
]


# ---------------------------------------------------------------------------
# Recorded exceptions
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RecordedException:
    """A deliberate, documented departure from an architectural law."""

    law: str
    path: str            # repository-relative path of the offending file
    marker: str          # the specific symbol or string that is allowed
    reason: str


EXCEPTIONS: tuple[RecordedException, ...] = (
    RecordedException(
        law="AF-4",
        path="bin/builders/build_cazyme_matrix.py",
        marker="build_cazyme_table",
        reason=(
            "Shared derivation, not a shared output file. The matrix builder "
            "imports build_cazyme_table.build() so that the eCAMI family-token "
            "split is fixed in one place. Tracked as OPEN-7: adding "
            "--from-table would remove the need for this import."
        ),
    ),
)

# NOTE: a former AF-3 exception (build_cazyme_table / "overview")
# is now resolved: the builder's native filenames (diamond.out,
# dbCAN_hmm_results.tsv, dbCANsub_hmm_results.tsv) are sourced from the
# parsers' NATIVE_FILENAME constants, and dbCAN overview discovery in
# builder_common reads its names from dbcan_overview.NATIVE_FILENAMES. The
# table above therefore records no AF-3 exception.


def is_excepted(law: str, path: Path, marker: str) -> bool:
    """Return True when this exact (law, file, marker) combination is recorded."""
    relative = path.relative_to(REPO_ROOT).as_posix()
    for exception in EXCEPTIONS:
        if exception.law != law:
            continue
        if exception.path != relative:
            continue
        if exception.marker in marker:
            return True
    return False


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def python_files_in(directory: Path) -> list[Path]:
    """All Python source files directly relevant to a layer, sorted for stable output."""
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.rglob("*.py")
        if "__pycache__" not in path.parts
    )


def parse_source(path: Path) -> ast.Module:
    """Parse a Python file, failing the test with a useful message if it is invalid."""
    text = path.read_text(encoding="utf-8")
    try:
        return ast.parse(text, filename=str(path))
    except SyntaxError as error:  # pragma: no cover - a syntax error is its own failure
        pytest.fail(f"{path.relative_to(REPO_ROOT)} does not parse: {error}")


def imported_module_names(tree: ast.Module) -> list[str]:
    """
    Every module name referenced by an import statement.

    Both `import a.b` and `from a.b import c` produce "a.b".
    """
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None:
                names.append(node.module)
    return names


def string_literals(tree: ast.Module) -> list[str]:
    """Every string constant in the file, for checks that are genuinely about text."""
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def non_docstring_string_literals(tree: ast.Module) -> list[str]:
    """
    String constants that are not prose.

    A docstring — the first statement of a module, class, or function body,
    an `Expr(Constant(str))` with no assignment — is documentation, not code.
    AF-3 is about executable native-format handling, so only non-docstring
    literals are examined there. This deliberately excludes module/class/
    function docstrings but keeps every other string: pattern constants,
    error messages, globs and argument values are all still scanned.
    """
    docstring_nodes: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(body, list) or not body:
            continue
        first = body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            docstring_nodes.add(id(first.value))

    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstring_nodes
    ]


def called_function_names(tree: ast.Module) -> list[str]:
    """
    Dotted names of every call site, e.g. "subprocess.run", "requests.get".

    Attribute chains are flattened; a call on a computed expression yields "".
    """
    names: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        names.append(dotted_name(node.func))
    return names


def dotted_name(node: ast.AST) -> str:
    """Flatten an attribute chain into a dotted string, or "" if it is not one."""
    parts: list[str] = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
        return ".".join(reversed(parts))
    return ""


def describe(paths: Iterable[Path]) -> str:
    """Repository-relative, newline-separated list for readable assertion messages."""
    return "\n".join(f"  - {path.relative_to(REPO_ROOT).as_posix()}" for path in paths)


# ---------------------------------------------------------------------------
# AF-2 / AF-3 — evidence flows one way, native knowledge stays in parsers
# ---------------------------------------------------------------------------

def test_parsers_do_not_import_builders():
    """
    AF-2. The parser layer sits below the builder layer.

    A parser that imports a builder has inverted the direction of the system:
    the native-format boundary would then depend on a canonicalization decision,
    and a change to a contract could silently change how a file is read.
    """
    parsers = python_files_in(PARSERS_DIR)
    if not parsers:
        pytest.skip(f"no parsers found under {PARSERS_DIR}")

    offenders: list[Path] = []
    for path in parsers:
        modules = imported_module_names(parse_source(path))
        if any("builder" in module for module in modules):
            offenders.append(path)

    assert not offenders, (
        "AF-2 violated: parsers must not import builders.\n"
        f"{describe(offenders)}\n"
        "See docs/ARCHITECTURE.md section 3, AF-2."
    )


# The native artefacts that only a parser is allowed to know about by name.
NATIVE_FILENAME_MARKERS = (
    "overview.tsv",
    "overview.txt",
    "cgc_standard_out",
    "total_cgc_info",
    "diamond.out",
    "substrate_prediction",
    "emapper.annotations",
    ".command.",
)


def test_builders_do_not_name_native_files():
    """
    AF-3. Native-format knowledge is contained in parsers.

    A native filename in a builder is how version drift spreads: when dbCAN
    renamed cgc_standard_out_summary.tsv, every place that knew the name had to
    change. There should be exactly one such place per format, and it should be
    a parser.
    """
    builders = python_files_in(BUILDERS_DIR)
    if not builders:
        pytest.skip(f"no builders found under {BUILDERS_DIR}")

    findings: list[str] = []
    for path in builders:
        # Prose (docstrings) is documentation, not native-format handling.
        # Only the executable literals are scanned here, so a build_*.py that
        # merely *explains* an upstream file in its docstring is not conflated
        # with one that locates or names it in code.
        for literal in non_docstring_string_literals(parse_source(path)):
            for marker in NATIVE_FILENAME_MARKERS:
                if marker not in literal:
                    continue
                if is_excepted("AF-3", path, literal):
                    continue
                relative = path.relative_to(REPO_ROOT).as_posix()
                findings.append(f"  - {relative}: {literal!r}")

    assert not findings, (
        "AF-3 violated: native filenames must live in bin/parsers/, not in builders.\n"
        + "\n".join(sorted(set(findings)))
        + "\nAdd a recorded exception only if the alternative is worse."
    )


VERSION_BRANCH_PATTERN = re.compile(
    r"\b(?:tool_version|dbcan_version|version)\s*(?:==|!=|>=|<=|>|<)\s*['\"]?\d"
)


def test_builders_do_not_branch_on_tool_version():
    """
    AF-3. Version-specific behaviour belongs to the parser that absorbs the
    version, not to every builder that consumes its output.
    """
    builders = python_files_in(BUILDERS_DIR)
    if not builders:
        pytest.skip(f"no builders found under {BUILDERS_DIR}")

    offenders: list[str] = []
    for path in builders:
        source = path.read_text(encoding="utf-8")
        for line_number, line in enumerate(source.splitlines(), start=1):
            if VERSION_BRANCH_PATTERN.search(line):
                relative = path.relative_to(REPO_ROOT).as_posix()
                offenders.append(f"  - {relative}:{line_number}: {line.strip()}")

    assert not offenders, (
        "AF-3 violated: builders must not branch on an external tool version.\n"
        + "\n".join(offenders)
    )


# ---------------------------------------------------------------------------
# AF-4 — builders are pure canonicalization
# ---------------------------------------------------------------------------

FORBIDDEN_CALL_PREFIXES = (
    "subprocess.",
    "os.system",
    "os.popen",
    "requests.",
    "urllib.request",
    "httpx.",
)


def test_builders_do_not_execute_tools_or_reach_the_network():
    """
    AF-4. A builder transforms canonical evidence into a canonical artifact.

    Running a tool makes the artifact non-reproducible from archived inputs;
    reaching the network makes it non-reproducible at all.
    """
    builders = python_files_in(BUILDERS_DIR)
    if not builders:
        pytest.skip(f"no builders found under {BUILDERS_DIR}")

    offenders: list[str] = []
    for path in builders:
        for call in called_function_names(parse_source(path)):
            if call.startswith(FORBIDDEN_CALL_PREFIXES):
                relative = path.relative_to(REPO_ROOT).as_posix()
                offenders.append(f"  - {relative}: {call}()")

    assert not offenders, (
        "AF-4 violated: builders must not invoke tools or use the network.\n"
        + "\n".join(sorted(set(offenders)))
    )


def test_builders_do_not_import_each_other():
    """
    AF-4. Two builders sharing output logic means one truth with two places to
    drift. The single recorded exception is a shared *derivation*, not a shared
    output file, and is listed in EXCEPTIONS.
    """
    builders = python_files_in(BUILDERS_DIR)
    if not builders:
        pytest.skip(f"no builders found under {BUILDERS_DIR}")

    # A builder is an artifact-producing build_*.py module. Shared utilities
    # that happen to live in bin/builders/ (builder_common.py,
    # sequence_identity.py) are not peer builders: importing them is importing
    # infrastructure, not importing another builder's canonicalization logic.
    builder_stems = {path.stem for path in builders if path.stem.startswith("build_")}
    offenders: list[str] = []

    for path in builders:
        for module in imported_module_names(parse_source(path)):
            leaf = module.split(".")[-1]
            if leaf == path.stem:
                continue
            if leaf not in builder_stems:
                continue
            if is_excepted("AF-4", path, leaf):
                continue
            relative = path.relative_to(REPO_ROOT).as_posix()
            offenders.append(f"  - {relative} imports {leaf}")

    assert not offenders, (
        "AF-4 violated: builders must not import one another.\n"
        + "\n".join(sorted(set(offenders)))
    )


# ---------------------------------------------------------------------------
# AF-1 — identity is assigned, never inferred
# ---------------------------------------------------------------------------

IDENTITY_INFERENCE_MARKERS = (
    "_CGC_output",   # the legacy folder-name-stripping identity scheme
    "work/",         # a Nextflow work path has no biological meaning
)


def test_no_identity_inference_from_paths():
    """
    AF-1. genome_id comes from the id manifest. Deriving it from a folder name
    or a work path is the silent-misattribution class of defect: nothing errors,
    and every downstream row is attached to the wrong organism.
    """
    sources = python_files_in(BUILDERS_DIR) + python_files_in(PARSERS_DIR)
    if not sources:
        pytest.skip("no builders or parsers found")

    offenders: list[str] = []
    for path in sources:
        for literal in string_literals(parse_source(path)):
            for marker in IDENTITY_INFERENCE_MARKERS:
                if marker in literal:
                    relative = path.relative_to(REPO_ROOT).as_posix()
                    offenders.append(f"  - {relative}: {literal!r}")

    assert not offenders, (
        "AF-1 violated: identity must come from the id manifest.\n"
        + "\n".join(sorted(set(offenders)))
    )


# ---------------------------------------------------------------------------
# AF-5 — orchestration goes through the dispatcher
# ---------------------------------------------------------------------------

def nextflow_files() -> list[Path]:
    """Every .nf file in the orchestration layer."""
    found: list[Path] = []
    for directory in ORCHESTRATION_DIRS:
        if directory.is_dir():
            found.extend(sorted(directory.rglob("*.nf")))
    main = REPO_ROOT / "main.nf"
    if main.is_file():
        found.append(main)
    return found


def test_nextflow_calls_the_dispatcher_not_individual_builders():
    """
    AF-5. Nextflow calls `archeaflow_build.py <artifact>`.

    One entrypoint means builder discovery is testable in one place, and adding
    a builder does not require editing the DAG.
    """
    files = nextflow_files()
    if not files:
        pytest.skip("no Nextflow files found")

    offenders: list[str] = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for line_number, line in enumerate(text.splitlines(), start=1):
            # A comment that says "bin/builders/" is prose explaining the
            # dispatcher design, not a direct invocation. Only executable
            # lines are checked, so omission of a comment never hides a real
            # by-path builder call.
            if line.lstrip().startswith(("//", "#")):
                continue
            if "builders/build_" in line or "bin/builders" in line:
                relative = path.relative_to(REPO_ROOT).as_posix()
                offenders.append(f"  - {relative}:{line_number}: {line.strip()}")

    assert not offenders, (
        "AF-5 violated: Nextflow must call archeaflow_build.py, not a builder directly.\n"
        + "\n".join(offenders)
    )


# NOTE: builder reachability through bin/archeaflow_build.py is NOT checked
# here. It is already covered by the dispatcher's own regression tests, one of
# which asserts that every builder on disk is reachable — so a new builder
# cannot be added and silently left unwired. Duplicating that check would give
# two places to update and two places to disagree.


def test_dispatcher_has_no_hardcoded_builder_count():
    """
    AF-5. A hard-coded expected count re-introduces the historical-count
    invariant that was deliberately replaced by the property above.
    """
    if not DISPATCHER.is_file():
        pytest.skip(f"dispatcher not found at {DISPATCHER}")

    text = DISPATCHER.read_text(encoding="utf-8")
    suspicious = re.findall(r"len\s*\([^)]*builder[^)]*\)\s*==\s*\d+", text, re.IGNORECASE)

    assert not suspicious, (
        "AF-5 violated: the dispatcher asserts a fixed builder count.\n"
        + "\n".join(f"  - {item}" for item in suspicious)
    )


# ---------------------------------------------------------------------------
# AF-11 — no fabricated biological values
# ---------------------------------------------------------------------------

FABRICATED_SEQUENCE_PATTERN = re.compile(r"[ACGTNacgtn]{20,}")


def test_modules_contain_no_literal_biological_sequences():
    """
    AF-11. No artificial sequence is permitted in any module, in any mode.

    A stub that emitted a 100-nucleotide poly-A "16S" record produced an
    artifact that outlived the fix on disk in two places, one of them inside a
    git-ignored directory where `git status` could not see it.

    Twenty residues is the threshold: long enough that no realistic identifier,
    label or option string reaches it by accident.
    """
    files = nextflow_files()
    if not files:
        pytest.skip("no Nextflow files found")

    offenders: list[str] = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for line_number, line in enumerate(text.splitlines(), start=1):
            for match in FABRICATED_SEQUENCE_PATTERN.findall(line):
                relative = path.relative_to(REPO_ROOT).as_posix()
                preview = match[:30] + ("..." if len(match) > 30 else "")
                offenders.append(f"  - {relative}:{line_number}: {preview}")

    assert not offenders, (
        "AF-11 violated: a literal nucleotide-like sequence appears in the "
        "orchestration layer.\n"
        + "\n".join(offenders)
        + "\nIf this is a legitimate constant, move it to a named fixture under "
          "tests/ and reference it by path."
    )


# ---------------------------------------------------------------------------
# AF-8 — every canonical artifact is registered
# ---------------------------------------------------------------------------

#: build_*.py modules whose output is deliberately NOT a canonical artifact.
#: AF-8 requires a DATA_CONTRACTS entry only for canonical producers; these
#: named exceptions are reporting adapters or boundary utilities whose output
#: never lands in canonical/ and that downstream analysis must not depend on
#: as canonical data. Each is documented in docs/DATA_CONTRACTS.md. Add to this
#: set only together with that documentation — an exclusion without a written
#: reason is how an artifact silently stops being canonical.
NON_CANONICAL_BUILDERS = frozenset({"multiqc_rna_qc"})


def test_every_builder_has_a_data_contract_entry():
    """
    AF-8. An artifact that is not registered in DATA_CONTRACTS.md is not
    canonical, and downstream analysis must not depend on it.

    This checks registration, not correctness: it confirms that a contract was
    written, which is the precondition for anyone being able to check the rest.
    """
    if not DATA_CONTRACTS.is_file():
        pytest.skip(f"contract registry not found at {DATA_CONTRACTS}")
    builders = python_files_in(BUILDERS_DIR)
    if not builders:
        pytest.skip(f"no builders found under {BUILDERS_DIR}")

    contracts_text = DATA_CONTRACTS.read_text(encoding="utf-8")

    unregistered: list[str] = []
    for path in builders:
        if not path.stem.startswith("build_"):
            continue
        artifact = path.stem.removeprefix("build_")
        if artifact in NON_CANONICAL_BUILDERS:
            continue
        if artifact in contracts_text or path.name in contracts_text:
            continue
        unregistered.append(artifact)

    assert not unregistered, (
        "AF-8 violated: builders produce artifacts with no registered contract.\n"
        + "\n".join(f"  - {artifact}" for artifact in sorted(unregistered))
        + "\nAdd an entry to docs/DATA_CONTRACTS.md section 2 declaring row "
          "universe, column universe, key, value domain, sort order, "
          "missing-value semantics, identity source and provenance."
    )


def test_architecture_documents_are_present():
    """
    The four normative documents are part of the architecture, not commentary.
    Losing one silently is how a repository forgets why it is shaped this way.
    """
    required = [
        DOCS_DIR / "ARCHITECTURE.md",
        DOCS_DIR / "DATA_CONTRACTS.md",
        DOCS_DIR / "VALIDATION.md",
        DOCS_DIR / "ARCHITECTURE_MAP.md",
        DOCS_DIR / "LAYER_OWNERSHIP.md",
    ]
    missing = [path for path in required if not path.is_file()]

    assert not missing, (
        "Normative architecture documents are missing:\n" + describe(missing)
    )
