# Control plane (Patchless Mitigation Platform — Phase 2+)

Central management API + PostgreSQL inventory for autonomous CVE/KEV mitigation.
Scaffolded in Phase 1; implementation starts in Phase 2.

Layout mirrors the phased plan:

- `api/` — FastAPI / gRPC mTLS gateway
- `db/migrations/` — PostgreSQL migrations (nodes, workloads, profiles, deployments, audit_logs)
- `ingest/` — NVD, CISA KEV, GitHub Security Advisories feed workers
- `context-engine/` — AST parser + RAG/LLM reachability scorer
- `compiler/` — Policy/profile compiler, Ed25519 signer, rollout controller
- `rollout/` — Cohort scheduler (canary 1% -> 10% -> 50% -> 100%)
- `pr-bot/` — Automated dependency-bump / patch PR generator

Not wired into CI until Phase 2+ deliverables exist.
