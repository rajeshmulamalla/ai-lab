"""CycloneDX-lite SBOM of the running process's installed distributions.

Components carry only name + version (no licenses, no hashes of other files,
no dependency graph) — enough to match against advisory feeds, nothing more.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json

SBOM_SPEC_VERSION = "1.5"


def build_sbom() -> tuple[dict, str]:
    """Return (sbom_document, sha256_hexdigest). Deterministic ordering."""
    components = []
    seen: set[tuple[str, str]] = set()
    for dist in importlib.metadata.distributions():
        name = dist.metadata.get("Name")
        version = dist.version
        if not name:
            continue
        key = (name, version)
        if key in seen:
            continue
        seen.add(key)
        components.append({"name": name, "version": version})
    components.sort(key=lambda c: (c["name"], c["version"]))

    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": SBOM_SPEC_VERSION,
        "components": components,
    }
    digest = hashlib.sha256(
        json.dumps(sbom, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return sbom, digest
