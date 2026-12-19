import sys

import pytest


def pytest_collection_modifyitems(items):
    """Skip parent-boundary tests when pytest runs outside the pinned runtime.

    These tests deliberately assert the exact Python 3.12.4 preflight contract.
    Running them under an unrelated interpreter (for example a repo-root
    `python3 -m pytest -q` on Python 3.10) is expected to fail preflight; the
    authoritative run is:

        /Users/mohammedtayyib/.cache/archeaflow/runtime/parent-py312/bin/python \
          -m unittest discover -s tests/identity \
          -p test_parent_identity_helper.py -t .
    """
    if sys.version_info[:3] == (3, 12, 4):
        return
    skip = pytest.mark.skip(
        reason="requires exact Python 3.12.4 parent runtime; see conftest.py"
    )
    for item in items:
        if item.path.name == "test_parent_identity_helper.py":
            item.add_marker(skip)
