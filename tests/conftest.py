"""Shared by all tests."""

import sys

import pytest


@pytest.fixture(autouse=True)
def _fresh_job_setup():
    """The calculation setup remembers the last settings of the session; a test must not see another one's."""
    module = sys.modules.get("orcanvas.gui.dialogs.job_setup")
    if module is not None:
        module._LAST_SPEC = None
    yield
