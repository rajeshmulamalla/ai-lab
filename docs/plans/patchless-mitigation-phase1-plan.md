# Plan: Patchless Mitigation Platform — Phase 1 (Foundation, Central Inventory & Python SDK)

> Status: **plan only** — no implementation yet. Confirm the open decisions in §2 before starting.
>
> Source documents: [`docs/AI-Lab Patchless Mitigation Platform - Phased Implementation Plan.docx`](../AI-Lab%20Patchless%20Mitigation%20Platform%20-%20Phased%20Implementation%20Plan.docx)
> (authoritative) and the architecture diagram JPG in `docs/`. Phase 1 = "Foundation, Central
> Inventory & Python SDK" (weeks 1–2 of the phased plan). Phases 2–4 (CVE ingestion & reachability,
> read-only host agent, enforcement/rollouts/PR loop) are out of scope here.

## 1. Goal

Establish the multi-plane repository layout, cryptographic node identity (mTLS), the central
PostgreSQL inventory, and live telemetry flowing from `apps/rag-chatbot` and at least one Linux
host — **without breaking the existing chatbot, CI, or the AWS deployment pipeline.**

Three planes, communicating over a versioned policy contract (later signed — Phase 3):

| Plane | Location | Phase 1 content |
|-------|----------|-----------------|
| Control plane | `control-plane/` | FastAPI API + PostgreSQL 16 (local compose lab) |
| Host plane | `agent/host-daemon/` | Enrollment/heartbeat **stub only** (no eBPF until Phase 3) |
| App plane | `sdk/python-plugin/` | `ai_lab_guard` FastAPI/ASGI middleware |

**Phase 1 runs entirely in a local docker-compose lab** (laptop). The AWS/k3s stack is untouched —
no free-tier impact, no Terraform changes.

## 2. Adaptations & open decisions (differences vs. the source document)

| # | Topic | Source doc says | This repo's reality / proposed default |
|---|-------|-----------------|----------------------------------------|
| 1 | `infra/` layout | `infra/` = certs + docker-compose | `infra/` is the **Terraform AWS stack** here. Deviation: local lab compose lives at repo root (`compose.yaml`); CA scripts in `infra/certs/` are fine (Terraform only reads `*.tf`, shell scripts are ignored by it). |
| 2 | Chatbot location | `apps/rag-chatbot/` | The app currently lives at `app/`. Move with `git mv` (history preserved) **in the first PR**, updating every reference (§3.1). |
| 3 | Control-plane language | "FastAPI / Go" | **FastAPI (Python)** — matches the existing team stack; revisit Go only if perf demands it. |
| 4 | DB migrations | "Alembic / SQL" | **Alembic** (SQLAlchemy ecosystem, standard with FastAPI). |
| 5 | SBOM generation | "CycloneDX-lite" | Implement **in-SDK minimal CycloneDX-compatible JSON** from `importlib.metadata` — no heavy external SBOM dependency in the guest app. |
| 6 | Dev CA tooling | — | Small **openssl script + Makefile** in `infra/certs/` (root key + generated client certs stay **gitignored** — per the source doc's §7 hygiene note). |
| 7 | Heartbeat cadence | 30 s | Keep 30 s (configurable via env). |
| 8 | "At least one Linux host online" | — | Phase 1 has no host agent yet → ship a **stub enroller** (§3.5): enroll + heartbeat host facts only (kernel version, BTF presence), runnable on a laptop or the k8s node. eBPF arrives in Phase 3. |

## 3. Workstreams

### 3.1 PR 1 — Repository restructuring (no behavior change)

- `git mv app apps/rag-chatbot` (keeps git history; Dockerfile's internal `COPY` paths are
  relative and keep working).
- Update **every reference** to the old path:
  - `.github/workflows/ci.yml` — `defaults.run.working-directory: apps/rag-chatbot`
  - `.github/workflows/app-deploy.yml` — `docker build ... apps/rag-chatbot/`
  - `docs/deployment-runbook.md` — app path references (Steps 6/8/9)
  - any docs/tests mentioning `app/`
- **Exit gate: CI green on the PR** — this is the "without breaking runtime or tests" criterion,
  proven by the existing 36-test suite running on the moved path.
- Scaffold empty module dirs (each with a README stating its Phase): `control-plane/`,
  `agent/host-daemon/`, `sdk/python-plugin/`, `schemas/profiles/`.

### 3.2 PR 2 — Local lab: control plane + PostgreSQL 16 (compose)

- `compose.yaml` at repo root:
  - `db`: postgres:16 (volume-backed), healthcheck
  - `control-plane`: FastAPI app, Alembic migrations run on boot, depends_on db healthy
  - `rag-chatbot`: the reference app, SDK-enabled, depends_on control-plane
- `control-plane/api/`: FastAPI skeleton, settings via env, SQLAlchemy async engine,
  `/healthz` + structured logging.
- `control-plane/db/migrations/`: Alembic; initial schema per the source doc:

  | Table | Key columns (from source doc §2.1) |
  |-------|------------------------------------|
  | `nodes` | host metadata, kernel version, `btf_supported`, mTLS fingerprint, status, last_seen |
  | `workloads` | workload id, host mapping, runtime, `sbom_digest`, `sbom_json`, reachable CVEs (nullable — unused until Phase 2) |
  | `profiles` | version, mode, rules, Ed25519 signature (schema only — populated in Phase 3/4) |
  | `deployments` | desired vs applied version, status, error code (unused until Phase 3) |
  | `audit_logs` | append-only event log |

### 3.3 PR 3 — mTLS identity & enrollment endpoints

- `infra/certs/`: `Makefile` + `init-ca.sh` — dev CA, server cert, and a helper to mint node
  client certs (SAN per host id). **Root key + issued certs are gitignored**; only scripts +
  a README are committed.
- FastAPI behind an mTLS-terminating layer for the `/v1/*` surface (uvicorn `--ssl-certfile`
  /`--ssl-keyfile` + `--ssl-ca-certs` with `ssl_cert_reqs=CERT_REQUIRED`), local-only listener.
- Endpoints (source doc §2.1):
  - `POST /v1/enroll` — node registration (host id, kernel, BTF), returns node record; rejects
    unknown/untrusted client certs at the TLS layer already
  - `POST /v1/heartbeats` — freshness, PID/python/kernel facts, SBOM digest (updates `last_seen`)
  - `POST /v1/workloads/register` — initial SBOM upload (digest + JSON)
  - `GET /v1/inventory` — live inventory: nodes with online/offline (heartbeat freshness window),
    their workloads and digests

### 3.4 PR 4 — Python SDK `ai_lab_guard` + reference-app integration

- `sdk/python-plugin/`: installable wheel (`pip install -e sdk/python-plugin` in compose build).
- FastAPI/ASGI middleware + background thread:
  - enumerate installed distributions at startup → CycloneDX-lite SBOM JSON → SHA-256 digest
  - register with control plane (`/v1/workloads/register`), then 30 s heartbeats
  - reports only: app name/version, PID, Python version, kernel info, SBOM digest
- **Privacy guardrail (source doc §2.1)**: telemetry is an allowlist — no prompts, user inputs,
  payloads, or env contents ever leave the process. Enforced by a fixed dataclass; anything
  else is dropped.
- Integrate into `apps/rag-chatbot` behind a feature flag (`AI_LAB_GUARD=1` in compose), so the
  AWS/k3s deployment is unaffected (no env var set there → middleware inert).

### 3.5 PR 4 (same) — Host stub enroller

- `agent/host-daemon/`: a ~100-line Python script (no daemonization yet): enroll + heartbeat
  (hostname, kernel version, BTF presence via `/sys/kernel/btf/vmlinux` check) over mTLS.
  Runnable on any Linux box, including the k8s node later.

## 4. Exit criteria → concrete verification

| Source-doc criterion | How we verify |
|----------------------|---------------|
| `apps/rag-chatbot` + ≥1 Linux host online in `GET /v1/inventory` | `make lab-up` then `curl /v1/inventory` shows both entries `online` |
| mTLS rejects unauthenticated / expired client certs | scripted checks: no-cert → TLS handshake failure; expired cert → rejected; valid cert → 200 |
| Dependency change ⇒ changed `sbom_digest` on next heartbeat | add a dummy dep to `apps/rag-chatbot`, rebuild compose, observe digest flip in `/v1/inventory` within ≤30 s |

All three verifications go into a `make verify-phase1` target (used later by CI on GitHub-hosted
runners — no self-hosted/AWS involvement needed).

## 5. Risks & guardrails (Phase-1-relevant, from source doc §6)

| Risk | Mitigation |
|------|------------|
| Repo move breaks CI/deploy | Move is PR 1 in isolation; CI green is the merge gate; `app-deploy.yml` updated in the same PR; deploy verified by dispatch after merge |
| Secret/CA leakage into git | CA keys, issued certs, compose volumes → `.gitignore`; only scripts committed (source doc §7) |
| Privacy overreach in SDK | Fixed-field telemetry dataclass + unit test asserting the serialized payload key set |
| SDK drift between compose app and k3s app | Feature-flagged (`AI_LAB_GUARD`); the k3s deployment sets nothing → unchanged behavior |
| Postgres state in compose | Named volume; `make lab-down -v` for a clean slate |

## 6. Out of scope (tracked for later phases)

- CVE/KEV/GHSA ingestion, AST + LLM reachability (Phase 2)
- eBPF/LSM probes, signed profile sync, dashboard (Phase 3)
- Enforcement hooks, cohort rollouts, auto-rollback, PR remediation bot (Phase 4)
- Any AWS/Terraform change (the platform lab is local-compose until a later phase explicitly
  decides where the control plane runs in the cloud)
