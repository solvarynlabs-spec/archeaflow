#!/usr/bin/env bash
#
# One command, one verdict. Runs every check a release candidate must pass and
# prints PASS or FAIL per suite.
#
#   bin/run_release_tests.sh                       # code checks only
#   bin/run_release_tests.sh <canonical-dir>       # plus data checks
#
set -uo pipefail

# Resolve the argument BEFORE changing directory: a relative path given on the
# command line means relative to where the user is, not to the repository root.
CANONICAL="${1:-}"
[ -n "$CANONICAL" ] && CANONICAL="$( cd "$CANONICAL" 2>/dev/null && pwd || echo "$CANONICAL" )"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO"
RUN_DIR=""

pass=0; fail=0; skip=0
line() { printf '%s\n' "------------------------------------------------------------"; }
ok()   { printf '  PASS  %s\n' "$1"; pass=$((pass+1)); }
no()   { printf '  FAIL  %s\n' "$1"; fail=$((fail+1)); }
sk()   { printf '  SKIP  %s — %s\n' "$1" "$2"; skip=$((skip+1)); }

run() {                      # run <name> <command...>
    local name="$1"; shift
    if "$@" > /tmp/.rt.$$ 2>&1; then ok "$name"; else
        no "$name"; sed 's/^/        /' /tmp/.rt.$$ | tail -12
    fi
    rm -f /tmp/.rt.$$
}

line; echo "ArcheaFlow release tests"; line

echo
echo "Syntax"
for f in bin/*.py bin/builders/*.py bin/parsers/*.py; do
    [ -e "$f" ] || continue
    python3 -m py_compile "$f" 2>/dev/null || { no "compile $f"; continue; }
done
ok "all Python compiles"

echo
echo "Unit tests"
if command -v pytest > /dev/null 2>&1 || python3 -c "import pytest" 2>/dev/null; then
    for suite in tests/bin tests/bin/builders tests/bin/parsers; do
        [ -d "$suite" ] || continue
        run "pytest $suite" python3 -m pytest "$suite" -q --no-header
    done
else
    sk "pytest suites" "pytest not installed"
fi

echo
echo "Architecture invariants"
if [ -f docs/test_architecture_invariants.py ]; then
    run "architecture invariants" python3 docs/test_architecture_invariants.py
else
    sk "architecture invariants" "docs/test_architecture_invariants.py absent"
fi

echo
echo "Executable bits"
# A script in bin/ without the execute bit is staged by Nextflow and then
# fails at run time with 'bad interpreter'. Cheap to check, easy to forget.
missing=""
for f in bin/*.py bin/*.sh; do
    [ -e "$f" ] || continue
    [ -x "$f" ] || missing="$missing $f"
done
[ -z "$missing" ] && ok "every bin/ script is executable" \
                  || no "not executable:$missing"

echo
echo "Workflow"
if command -v nextflow > /dev/null 2>&1; then
    run "stub run (test,docker)" bash -c \
        "nextflow run . -profile test,docker -stub 2>&1 | grep -q 'Status *: SUCCESS'"
else
    sk "stub run" "nextflow not on PATH"
fi

echo
echo "Canonical data"
if [ -z "$CANONICAL" ]; then
    sk "canonical validation" "no canonical directory given"
    sk "report generation" "no canonical directory given"
else
    # Accept either the run directory or its canonical/ subdirectory.
    if [ -d "$CANONICAL/canonical" ]; then
        RUN_DIR="$CANONICAL"; CANONICAL="$CANONICAL/canonical"
    else
        RUN_DIR="$( dirname "$CANONICAL" )"
    fi
fi
if [ -n "$CANONICAL" ] && [ ! -d "$CANONICAL" ]; then
    no "canonical directory $CANONICAL does not exist"
else
    run "validate_canonical" python3 tests/contracts/validate_canonical.py "$RUN_DIR"
    run "report generates" python3 bin/build_cazyme_report.py \
        --canonical-dir "$CANONICAL" --output /tmp/.rt_report.$$.html
    if [ -f "/tmp/.rt_report.$$.html" ]; then
        if grep -q 'src="http' "/tmp/.rt_report.$$.html"; then
            no "report is self-contained"
        else
            ok "report is self-contained"
        fi
        rm -f "/tmp/.rt_report.$$.html"
    fi
fi

echo
line
printf '%d passed, %d failed, %d skipped\n' "$pass" "$fail" "$skip"
line
[ "$fail" -eq 0 ]
