"""SDK unit tests: no network, no FastAPI required for the allowlist test."""

from __future__ import annotations

import importlib.metadata

import pytest


@pytest.fixture()
def fake_distributions(monkeypatch):
    class FakeDist:
        def __init__(self, name: str, version: str):
            self.metadata = {"Name": name}
            self.version = version

    def _install(*dists):
        monkeypatch.setattr(
            importlib.metadata,
            "distributions",
            lambda: [FakeDist(name, version) for name, version in dists],
        )
        return

    return _install
