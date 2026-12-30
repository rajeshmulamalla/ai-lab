"""SBOM builder: deterministic, name+version-only, digest flips when the set changes."""

from __future__ import annotations

import importlib.metadata

from ai_lab_guard._sbom import build_sbom


def test_sbom_only_name_version(fake_distributions):
    fake_distributions(("requests", "2.31.0"), ("six", "1.16.0"), ("chromadb", "0.5"))
    sbom, digest = build_sbom()
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["specVersion"] == "1.5"
    assert [c["name"] for c in sbom["components"]] == ["chromadb", "requests", "six"]
    assert all(set(c) == {"name", "version"} for c in sbom["components"])

    # digest stable across rebuilds
    sbom2, digest2 = build_sbom()
    assert digest == digest2



def test_digest_flips_when_dependency_changes(fake_distributions):
    fake_distributions(("six", "1.16.0"))
    _, digest_before = build_sbom()

    fake_distributions(("six", "1.17.0"))
    _, digest_after = build_sbom()
    assert digest_before != digest_after


def test_duplicate_distributions_deduped(fake_distributions):
    fake_distributions(("six", "1.16.0"), ("six", "1.16.0"))
    sbom, _ = build_sbom()
    assert len(sbom["components"]) == 1
