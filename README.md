# ai-lab

Low-cost multi-purpose request receiver platform: a k3s Kubernetes cluster and a
GitHub Actions self-hosted runner on AWS EC2, provisioned with Terraform. A
FastAPI app deployed to the cluster receives webhooks from a chatbot client and
a Teams AI assistant, and answers questions with **agentic RAG** over documents
stored in S3.

## Documentation

| Document | Purpose |
|---|---|
| [Deployment runbook](docs/deployment-runbook.md) | **Single source of truth** for bootstrap, `infra.yml`, `app-deploy.yml`, teardown, recovery, and cost |
| [RAG implementation walkthrough](docs/rag-implementation-walkthrough.md) | File-by-file code walkthrough, storage layout, and future MCP extension notes |
| [Phase 1 plan](docs/plans/free-tier-k8s-plan.md) | Architecture and design decisions for the EC2/k3s cluster + runner |
| [Phase 2 plan](docs/plans/agentic-rag-s3-plan.md) | Architecture and design decisions for agentic RAG with S3/SQS |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Branch rules, PR workflow, and security policy (never push directly to `main`) |
| [AGENTS.md](AGENTS.md) | Rules loaded automatically by AI coding agents (`CLAUDE.md` symlinks to it) |

## Repository Layout

```
.github/
├── actions/
│   └── terraform-setup/  # Composite action: OIDC login, backend injection, terraform init
└── workflows/
    ├── ci.yml            # Offline pytest suite + frontend build (ubuntu-latest)
    ├── infra.yml         # Terraform plan/apply/destroy (ubuntu-latest via OIDC, infra-ops gate)
    ├── app-deploy.yml    # Build, stage, and roll out the app (manual workflow_dispatch, infra-ops gate)
    └── frontend-deploy.yml # Build React SPA, sync to S3, invalidate CloudFront (ubuntu-latest, infra-ops gate)
infra/
├── backend/              # S3 + DynamoDB for Terraform remote state (apply first)
├── github_oidc/          # GitHub Actions OIDC provider + IAM role for infra/frontend workflows
├── modules/
│   ├── network/          # VPC, public subnets, security groups
│   ├── k8s_node/         # EC2 (t3.micro) running k3s (+2GB swap)
│   ├── github_runner/    # EC2 (t3.micro) running the self-hosted runner
│   ├── s3_documents/     # Documents bucket + S3→SQS events + IAM
│   └── frontend_site/    # Private S3 bucket + CloudFront OAC for the React chatbot SPA
├── k8s/                  # Namespace, PVC, Deployment, NodePort Service
└── main.tf / outputs.tf / terraform.tfvars.example
app/
├── main.py               # FastAPI webhooks + /ask, /files/upload, /documents endpoints
├── rag/                  # Agents (ingest + query), Chroma store, parsers, SQS worker
└── tests/                # Offline unit tests (mocked LLM/embeddings/S3)
frontend/                 # React + Vite chatbot UI (/ask with inline citations)
docs/                     # Runbook, walkthrough, and architecture plans
```

## CI/CD Workflows

| Workflow | Runner | Trigger | Approval Gate | Purpose |
|---|---|---|---|---|
| `ci.yml` | `ubuntu-latest` | Push to `main`, PRs | Fork PRs require approval | Runs `pytest -v` in `app/` |
| `infra.yml` | `ubuntu-latest` (OIDC) | Manual (`workflow_dispatch`) | `infra-ops` environment | Runs `terraform plan` first, then gated `apply` or `destroy` |
| `app-deploy.yml` | `self-hosted` | Manual (`workflow_dispatch`) | `infra-ops` environment | Builds/stages app image (airgap S3 pipeline) and rolls out to k3s |
| `frontend-deploy.yml` | `ubuntu-latest` (OIDC) | Manual (`workflow_dispatch`) | `infra-ops` environment | Builds `frontend/`, syncs `dist/` to S3, invalidates CloudFront |

> **Roadmap:** All workflows are moving to `ubuntu-latest` alongside a planned migration from EC2/k3s to EKS + ECR.

## Endpoints

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/healthz` | GET | none | Liveness / readiness probe |
| `/webhook/chatbot` | POST | `X-Webhook-Secret` | Chatbot messages; questions get a RAG answer |
| `/webhook/teams` | POST | `X-Webhook-Secret` | Teams messages; same |
| `/ask` | POST | `X-Webhook-Secret` | `{"question"}` → answer + citations |
| `/files/upload` | POST | `X-Webhook-Secret` | Multipart upload (pdf/docx/txt/md/csv, ≤10 MB) → S3 → ingestion |
| `/documents` | GET | `X-Webhook-Secret` | List registry (status, chunk counts) |
| `/documents/{id}` | GET | `X-Webhook-Secret` | Document detail + errors |
| `/documents/{id}/reingest` | POST | `X-Webhook-Secret` | Re-ingest one document from S3 |
| `/documents/rescan` | POST | `X-Webhook-Secret` | Re-ingest everything under `raw/` (recovery path) |

## Quick Start

Follow the step-by-step instructions in the [Deployment runbook](docs/deployment-runbook.md):

1. **Bootstrap remote state** (`infra/backend/`), **OIDC role** (`infra/github_oidc/`), and store `AWS_INFRA_ROLE_ARN` in GitHub Actions variables.
2. **Store secrets** in GitHub (`OPENAI_API_KEY`, `CHATBOT_WEBHOOK_SECRET`, `TEAMS_WEBHOOK_SECRET`) and the runner registration token in SSM.
3. **Provision infrastructure:** Actions → **Infra** → Run workflow (`plan`, `apply`, or `destroy`).
4. **Deploy the app:** Actions → **App Deploy** → Run workflow.
5. **Run tests locally:** `cd app && pytest -v` (offline, mocked).

### Smoke Test

```bash
NODE_IP=<k8s-node-public-ip>

curl http://${NODE_IP}:30080/healthz

curl -X POST http://${NODE_IP}:30080/files/upload \
  -H "X-Webhook-Secret: <CHATBOT_WEBHOOK_SECRET>" \
  -F "file=@manual.pdf"

curl -X POST http://${NODE_IP}:30080/ask \
  -H "X-Webhook-Secret: <CHATBOT_WEBHOOK_SECRET>" \
  -H "Content-Type: application/json" \
  -d '{"question": "how long is the battery warranty?"}'
```

Files placed directly in `s3://<documents-bucket>/raw/...` are also picked up automatically (S3 event → SQS → ingestion worker).
