# ai_lab_guard — Python SDK plugin (Patchless Mitigation Platform — Phase 4)

Installable middleware for FastAPI/ASGI services. Reports runtime SBOM digests,
loaded-module graphs, call-graph reachability hints, and optional HTTP/route-level
virtual patching to the control plane.

Phase 1: minimal deliverable — CycloneDX-lite SBOM + 30 s heartbeats over mTLS,
allowlisted telemetry only (no prompts, user inputs, or payloads). Activated by
the `AI_LAB_GUARD` environment variable so the AWS-deployed chatbot is
unaffected.
