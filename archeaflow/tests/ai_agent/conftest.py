"""Wire the synthetic fixture factories into pytest's fixture registry.

``fixtures.py`` is a helper module, not a plugin, so its ``@pytest.fixture``
functions would not be discovered on their own. Re-exporting them here makes
them available by name to every test in this directory.
"""

from __future__ import annotations

import pytest

from ai_agent.state import RunVerification  # noqa: F401
from fixtures import (  # noqa: F401
    drift_run,
    run_dir_factory,
    unverified_run,
    verified_run,
)


@pytest.fixture
def verified_run_state():
    """The state of a run whose gate record is present."""
    return RunVerification.PIPELINE_VERIFIED
