# Deployment runbook — Phase 2 agentic RAG

## The chicken-and-egg question: "I can't run GHA — there are no runners yet"

**You don't create the runner via GitHub Actions.** The runner is an EC2 `t3.micro` instance that **Terraform provisions from your laptop**, running GitHub's self-hosted runner app. It registers itself with your repo at boot via an SSM parameter. So the bootstrap order is fixed:

```
terraform apply (laptop) → runner EC2 boots → runner registers on GitHub
                                           ↓
                                  GHA workflows can now run on the runner
```

Until the runner appears as **Idle** in GitHub → Settings → Actions → Runners, CI and Deploy runs stay queued — that's exactly what you're seeing.

## ⚠️ Branch rule — never push directly to `main`

All changes to this repo, including this runbook, must flow through a **pull request**. Do not push commits directly to `main`.

1. Create a feature branch from `main` (e.g. `task/<description>`).
2. Commit your changes on that branch.
3. Push the branch to `origin`.
4. Open a PR against `main` and get it reviewed/merged.

This keeps `main` clean, reviewable, and protected from accidental direct pushes (see `CONTRIBUTING.md`).

## Prerequisites

- AWS credentials: a working local AWS profile. **Never commit profile names, account IDs, or credentials to this repo** — use placeholders in docs and keep real values in your shell or `~/.aws/config`.
- GitHub repo: `rajeshmulamalla/ai-lab`, default branch `main`.
- Terraform v1.3.6 (already installed); providers pre-downloaded under `infra/.terraform`.

## Step 0 — AWS profile

```bash
export AWS_PROFILE=<your-profile>
aws sts get-caller-identity   # verify the expected account before applying
```

## Step 1 — Terraform backend (one-time)

Remote state: S3 bucket + DynamoDB locking table.

```bash
cd infra/backend
terraform init
terraform apply   # bucket ai-lab-terraform-state, table ai-lab-terraform-locks
cd ..
```

Point the main module at that backend: uncomment the `backend "s3"` block in `infra/main.tf` (bucket `ai-lab-terraform-state`, key `ai-lab/main.tfstate`, region `us-east-1`, table `ai-lab-terraform-locks`), then:

```bash
cd infra
terraform init -migrate-state
cd ..
```

## Step 2 — GitHub runner registration token

Terraform does **not** create this — the runner `user_data` fetches it from SSM at boot.

1. Create a GitHub personal access token (classic, `repo` scope) at github.com/settings/tokens.
2. Store it:

```bash
aws ssm put-parameter \
  --name /ai-lab/runner/registration-token \
  --type SecureString \
  --value <YOUR_PAT>
```

## Step 3 — Terraform variables

```bash
cp infra/terraform.tfvars.example infra/terraform.tfvars
# edit: github_owner / github_repo (see terraform.tfvars.example)
```

## Step 4 — terraform apply (creates everything)

```bash
cd infra
terraform plan -out tfplan.binary
terraform apply tfplan.binary
cd ..
```

Provisions: VPC + 2 public subnets, **k8s node** (`t3.micro`, k3s install + 2 GB swap, publishes kubeconfig to SSM `/ai-lab/k3s/kubeconfig`), **GitHub runner** (`t3.micro`, installs + registers self-hosted runner app), S3 documents bucket, SQS queue + DLQ, IAM on the node role, SSM params `/ai-lab/rag/bucket` and `/ai-lab/rag/queue-url`.

## Step 5 — Wait for runner registration

First boot takes a few minutes (`yum update`, Docker, runner download). Confirm:

GitHub → Settings → Actions → Runners → `ai-lab-github-runner` shows **Idle**.

Only then will queued CI/Deploy runs start executing.

## Step 6 — Build/push app image + fix deployment.yaml

`infra/k8s/deployment.yaml` contains `image: ghcr.io/REPLACE_WITH_YOUR_IMAGE:latest`.

```bash
cd app
docker build -t ghcr.io/<owner>/ai-lab-app:latest .
docker push ghcr.io/<owner>/ai-lab-app:latest
cd ..
```

Then edit `infra/k8s/deployment.yaml` to point at your image and commit the change — on a branch, via a PR (see the branch rule above).

## Step 7 — GitHub repo secrets

Settings → Secrets and variables → Actions:

| Secret | Required? | Notes |
|---|---|---|
| `OPENAI_API_KEY` | Yes | Without it `/ask` returns 503; ingestion falls back to deterministic-only |
| `CHATBOT_WEBHOOK_SECRET` | Yes | Webhook HMAC validation |
| `TEAMS_WEBHOOK_SECRET` | Yes | Webhook HMAC validation |
| `OPENAI_BASE_URL` | No | OpenAI-compatible endpoint override |
| `RAG_MODEL` | No | defaults to `gpt-4o-mini` |
| `EMBED_MODEL` | No | defaults to `text-embedding-3-small` |

## Step 8 — Merge a PR to `main` to deploy

CI (tests) and Deploy both run on the self-hosted runner, triggered when a PR merges into `main`:

- **Deploy workflow**: fetches kubeconfig from SSM `/ai-lab/k3s/kubeconfig`, creates ConfigMap `rag-config` from SSM bucket/queue params, creates Secrets `rag-secrets` and `app-secrets` from GitHub secrets, applies k8s manifests (`pvc.yaml`, `deployment.yaml`, `service.yaml`), waits for rollout.
- **Result**: app pod runs on the k8s node; Chroma (embedded library) + SQLite registry live on PVC `rag-data` mounted at `/data`; S3 bucket is the durable source of truth.

## Step 9 — Recovery after node rebuild

`local-path` storage lives on the node's disk. If the k8s node is replaced (e.g. user_data swap change forces recreation), `/data` is lost but S3 retains every document:

```bash
curl -X POST <APP_URL>/documents/rescan   # rebuilds Chroma index from S3
```

## Cost sanity (us-east-1, free tier / low-cost)

| Resource | Tier | Cost |
|---|---|---|
| t3.micro ×2 | Free tier (750 hrs/mo, first year) | $0 after free tier |
| S3 / SQS / SSM | Pay-per-request | Pennies at lab scale |
| DynamoDB | Pay-per-request | Pennies |
| EBS | Not used | $0 (root volumes only, local-path for PVC) |
