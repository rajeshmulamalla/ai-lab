# ai-lab

Low-cost multi-purpose request receiver platform: a k3s Kubernetes cluster and a
GitHub Actions self-hosted runner on free-tier AWS EC2 instances, provisioned
with Terraform. A FastAPI app deployed to the cluster receives webhooks from a
chatbot client and a Teams AI assistant, and answers questions with **agentic
RAG** over documents stored in S3.

See the plans for architecture and design decisions:

- [Phase 1: free-tier cluster + runner](docs/plans/free-tier-k8s-plan.md)
- [Phase 2: agentic RAG with S3](docs/plans/agentic-rag-s3-plan.md)
- [RAG implementation walkthrough](docs/rag-implementation-walkthrough.md) — file-by-file code walkthrough, storage layout, and how a future MCP source (e.g. Atlassian) would fit
- [Deployment runbook](docs/deployment-runbook.md) — how to bootstrap: Terraform first (creates the runner), then GitHub Actions

See [CONTRIBUTING.md](CONTRIBUTING.md) for the contribution workflow — **never push directly to `main`**; all changes go through a pull request. AI agents: see [AGENTS.md](AGENTS.md) (`CLAUDE.md` links to it) — those rules are loaded automatically into agent context.

## Layout

```
infra/
├── backend/            # S3 + DynamoDB for Terraform remote state (apply first)
├── modules/
│   ├── network/        # VPC, public subnets, security groups
│   ├── k8s_node/       # EC2 (t3.micro) running k3s (+2GB swap)
│   ├── github_runner/  # EC2 (t3.micro) running the GitHub Actions runner
│   └── s3_documents/   # documents bucket + S3→SQS events + IAM (Phase 2)
├── k8s/                # app manifests: namespace, PVC, deployment, NodePort service
├── main.tf / variables / outputs / terraform.tfvars.example
app/
├── main.py             # webhooks + /ask, /files/upload, /documents endpoints
├── rag/                # agents (ingest + query), Chroma store, parsers, SQS worker
└── tests/              # offline unit tests (mocked LLM/embeddings/S3)
.github/workflows/      # ci.yml, deploy.yml (run on the self-hosted runner)
```

## Endpoints

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/healthz` | GET | none | liveness |
| `/webhook/chatbot` | POST | `X-Webhook-Secret` | chatbot messages; questions get a RAG answer |
| `/webhook/teams` | POST | `X-Webhook-Secret` | Teams messages; same |
| `/ask` | POST | `X-Webhook-Secret` | `{"question"}` → answer + citations |
| `/files/upload` | POST | `X-Webhook-Secret` | multipart upload (pdf/docx/txt/md/csv, ≤10 MB) → S3 → ingestion |
| `/documents` | GET | `X-Webhook-Secret` | list registry (status, chunk counts) |
| `/documents/{id}` | GET | `X-Webhook-Secret` | document detail + errors |
| `/documents/{id}/reingest` | POST | `X-Webhook-Secret` | re-ingest one document from S3 |
| `/documents/rescan` | POST | `X-Webhook-Secret` | re-ingest everything under `raw/` (recovery path) |

## Phase 1 — Cluster, runner, app deployment

### Prerequisites

- AWS account (free tier), `terraform` >= 1.0
- A GitHub repository (this one) with Actions enabled
- AWS credentials configured locally (`aws configure`)

### Step 1 — Terraform remote state (once)

```bash
cd infra/backend
terraform init
terraform apply
```

Then uncomment the `backend "s3"` block in `infra/main.tf` and run
`terraform init` again from `infra/`.

### Step 2 — GitHub runner registration token

GitHub → Settings → Actions → Runners → **New self-hosted runner**, copy the
token, then store it in SSM:

```bash
aws ssm put-parameter \
  --name /ai-lab/runner/registration-token \
  --type SecureString \
  --value "YOUR_RUNNER_REGISTRATION_TOKEN" \
  --region us-east-1
```

Do this **before** Step 3 — the runner instance fetches this token at boot.

### Step 3 — Provision the infrastructure

```bash
cd infra
cp terraform.tfvars.example terraform.tfvars   # edit github_owner / github_repo
terraform init
terraform apply
```

Outputs include the k8s node public IP, the runner public IP, the documents
bucket and the SQS queue URL. The runner is configured to read the bucket/queue
values from SSM (`/ai-lab/rag/bucket`, `/ai-lab/rag/queue-url`), which the
deploy workflow turns into the `rag-config` ConfigMap.

> **Applying Phase 2 changes replaces the k8s node** (the user_data change adds
> a 2 GB swap file). Documents survive in S3; the in-cluster registry/vector
> store is rebuilt via `POST /documents/rescan` after the next deploy.

### Step 4 — Build and push the app image

Update `image:` in `infra/k8s/deployment.yaml`, then:

```bash
cd app
docker build -t ghcr.io/<owner>/ai-lab-app:latest .
docker push ghcr.io/<owner>/ai-lab-app:latest
```

### Step 5 — GitHub secrets

Repo → Settings → Secrets and variables → Actions:

- `CHATBOT_WEBHOOK_SECRET`, `TEAMS_WEBHOOK_SECRET` — webhook secrets
- `OPENAI_API_KEY` — enables the RAG agents (gpt-4o-mini + text-embedding-3-small)
- Optional: `OPENAI_BASE_URL` (any OpenAI-compatible endpoint), `RAG_MODEL`, `EMBED_MODEL`

### Step 6 — Deploy

Push to `main` (or run the **Deploy** workflow manually). The workflow runs on
the self-hosted runner: kubeconfig from SSM, `rag-config` from SSM, secrets,
PVC, manifests, rollout.

### Step 7 — Test

```bash
NODE_IP=<k8s-node-public-ip>

# Health
curl http://${NODE_IP}:30080/healthz

# Upload a document → S3 → SQS → agentic ingestion
curl -X POST http://${NODE_IP}:30080/files/upload \
  -H "X-Webhook-Secret: <CHATBOT_WEBHOOK_SECRET>" \
  -F "file=@manual.pdf"

# Check ingestion status
curl http://${NODE_IP}:30080/documents \
  -H "X-Webhook-Secret: <CHATBOT_WEBHOOK_SECRET>"

# Ask a question (agentic RAG with citations)
curl -X POST http://${NODE_IP}:30080/ask \
  -H "X-Webhook-Secret: <CHATBOT_WEBHOOK_SECRET>" \
  -H "Content-Type: application/json" \
  -d '{"question": "how long is the battery warranty?"}'

# Chatbot webhook (question-shaped messages are answered by the RAG agent)
curl -X POST http://${NODE_IP}:30080/webhook/chatbot \
  -H "X-Webhook-Secret: <CHATBOT_WEBHOOK_SECRET>" \
  -H "Content-Type: application/json" \
  -d '{"text": "what does the manual say about the warranty?"}'
```

Files placed **directly** in `s3://<documents-bucket>/raw/...` are picked up too
(S3 event → SQS → ingestion worker), as long as the file type is supported.

## Cost (approximate, us-east-1, dev scale)

First 12 months ≈ **$0–1/mo** (two t3.micro in free tier, S3/SQS/EBS within
free allowances, OpenAI API cents at dev scale). Afterwards ≈ **$10–16/mo**.

## Teardown

```bash
cd infra && terraform destroy
```

Remove the runner from GitHub afterwards, and delete `~/.kube` leftovers if any.
