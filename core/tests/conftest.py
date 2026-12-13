"""Test setup: the local API guard (studio_api/security.py) is off for tests that are not about it, because the test
client calls the app as "testserver" without a token. Tests marked `guard` keep it on."""
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]


def pytest_configure(config):
    config.addinivalue_line("markers", "guard: keep the local API guard on for this test")


@pytest.fixture(autouse=True)
def _guard_off_unless_asked(request, monkeypatch):
    if request.node.get_closest_marker("guard"):
        return
    from studio_api import security
    monkeypatch.setattr(security, "enabled", lambda: False)
