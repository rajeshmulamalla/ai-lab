# Deployment runbook — Phase 2 agentic RAG

## The chicken-and-egg question: "I can't run GHA — there are no runners yet"

**You don't create the runner via GitHub Actions.** The runner is an EC2 `t3.micro` instance that **Terraform provisions from your laptop**, running GitHub's self-hosted runner app. It registers itself with your repo at boot via an SSM parameter. So the bootstrap order is fixed:

```
terraform apply (laptop) → runner EC2 boots → runner registers on GitHub
                                           ↓
                                  GHA workflows can now run on the runner
```

Until the runner appears as **Idle** in GitHub → Settings → Actions → Runners, **App Deploy** runs stay queued (CI runs on `ubuntu-latest` and does not need the self-hosted runner).

## Branch & Security Rules

See [CONTRIBUTING.md](../CONTRIBUTING.md) — **never push directly to `main`**, and never commit AWS account IDs, profile names, tokens, or secrets.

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

Get the token from GitHub → Settings → Actions → Runners → **New self-hosted runner** → copy the `--token` value (valid ~1 hour), then store it:

```bash
aws ssm put-parameter \
  --name /ai-lab/runner/registration-token \
  --type SecureString \
  --value <RUNNER_REGISTRATION_TOKEN> \
  --overwrite
```

⚠️ **The token expires ~1 hour after GitHub generates it.** Any `terraform apply` that (re)creates the runner needs a *fresh* token in this parameter — including every redeploy after a teardown.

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

Only then will queued **App Deploy** runs start executing.

## Step 6 — App image: nothing to build manually

The **App Deploy** workflow (`app-deploy.yml`) builds the image itself, on the runner — the **airgap pipeline** (no container registry, no stored credentials):

```
runner: docker build → docker save tar → upload to documents bucket (images/ prefix)
runner: SSM /ai-lab/app-image/latest = <tar key>
k8s node: import-app-image.timer (30s) downloads the tar, imports it into k3s
          containerd, publishes /ai-lab/app-image/imported
runner: waits for the imported marker → applies manifests → rollout restart
```

- The `images/*` tars auto-expire from the bucket after 7 days (only the newest is ever needed).
- Pods reference `docker.io/library/ai-lab-app:latest` with `imagePullPolicy: Never` — the cluster never pulls from a registry.
- Redeploy the app at any time (infra up): GitHub → Actions → **App Deploy → Run workflow** (`workflow_dispatch`, gated by `infra-ops`). ~2–4 min with warm docker layer cache; the first build after a teardown takes ~10–20 min on the t3.micro.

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

## Step 8 — Deploy the app manually

CI (`ci.yml`) runs on `ubuntu-latest` on every PR and push to `main`. **App Deploy** (`app-deploy.yml`) runs **only** when triggered manually (Actions → **App Deploy → Run workflow**, gated by the `infra-ops` environment):

- **App Deploy workflow**: fetches kubeconfig from SSM `/ai-lab/k3s/kubeconfig`, creates ConfigMap `rag-config` from SSM bucket/queue params, creates Secrets `rag-secrets` and `app-secrets` from GitHub secrets, builds and stages the app image (airgap pipeline, see Step 6), applies k8s manifests (`pvc.yaml`, `deployment.yaml`, `service.yaml`), restarts the rollout and waits for it.
- **Result**: app pod runs on the k8s node; Chroma (embedded library) + SQLite registry live on PVC `rag-data` mounted at `/data`; S3 bucket is the durable source of truth.

## Step 9 — Recovery after node rebuild

`local-path` storage lives on the node's disk. If the k8s node is replaced (e.g. user_data swap change forces recreation), `/data` is lost but S3 retains every document:

```bash
curl -X POST <APP_URL>/documents/rescan   # rebuilds Chroma index from S3
```

## Teardown — take everything down

### Re-run a deploy with the infra still up

Nothing to tear down: GitHub → Actions → **App Deploy → Run workflow**. Rebuilds the image, re-imports it on the node, rolls the pods (~2–4 min warm, ~10–20 min if the runner's docker cache was wiped).

### Full infrastructure teardown

⚠️ **Data loss — permanent.** `terraform destroy` deletes:

- the **S3 documents bucket** (`force_destroy = true`): every uploaded document and image tar — this was the durable copy,
- the **PVC** with the Chroma index + SQLite registry (lives on the k8s node's root volume),
- both EC2 instances and their root volumes.

There is no backup of any of it. If you care about the documents, download them from the bucket first (e.g. `aws s3 sync s3://<documents-bucket>/raw/ ./backup/`).

```bash
export AWS_PROFILE=<your-profile>
cd infra
terraform destroy     # ~5–10 min: VPC, both EC2 instances, IAM roles, documents bucket, SQS, rag SSM params
```

Prefer running it from GitHub instead? Actions → **Infra** → Run workflow → `action: destroy` (see "Operating infrastructure from GitHub Actions" below) — it also cleans up the `/ai-lab/app-image/*` parameters for you.

What survives the destroy (not Terraform-managed):

| Survives | What to do |
|---|---|
| SSM `/ai-lab/app-image/latest` + `/ai-lab/app-image/imported` | **Delete them**, else the next node's importer timer errors every 30s (the tar key points into the old, deleted bucket) until the first deploy:<br>`aws ssm delete-parameter --name /ai-lab/app-image/latest`<br>`aws ssm delete-parameter --name /ai-lab/app-image/imported` |
| SSM `/ai-lab/runner/registration-token` | The value expires ~1 h anyway — **put a fresh one before the next `apply`** (Step 2) |
| SSM `/ai-lab/k3s/kubeconfig` | Stale until the new node republishes at boot. Nothing to do. |
| **Terraform state backend** (S3 + DynamoDB, `infra/backend/`) | **Keep it** — it's what makes redeploy fast. Cost while idle ≈ pennies. For true ground-zero: `cd infra/backend && terraform destroy`, then redo Step 1 + `terraform init -migrate-state` on the next deploy. |
| GitHub runner registrations | The old runner lingers as **Offline**: GitHub → Settings → Actions → Runners → remove it. |

While the infra is down, CI still passes on `ubuntu-latest`. Avoid triggering **App Deploy** until the runner is back online.

## Redeploy after teardown

```bash
export AWS_PROFILE=<your-profile>

# 1. Fresh registration token (Step 2 — the old one has long expired)
aws ssm put-parameter --name /ai-lab/runner/registration-token \
  --type SecureString --value <FRESH_TOKEN> --overwrite

# 2. Recreate everything (state backend kept, so this is one command)
cd infra
terraform apply
#    ...or from GitHub: Actions -> Infra -> Run workflow -> apply

# 3. Wait for the runner: GitHub → Settings → Actions → Runners → Idle
#    (first boot: yum update, Docker, swap, python3.11, runner install — a few minutes)

# 4. Deploy: Actions → App Deploy → Run workflow (manual, gated by infra-ops)
```

Everything else self-heals on redeploy: the k8s node publishes a fresh kubeconfig, the runner picks up jobs, and the first Deploy builds + stages + imports the app image end-to-end (see Step 6 — expect ~10–20 min for that first build).

## Operating infrastructure from GitHub Actions — the `Infra` workflow

`terraform plan / apply / destroy` can also be run entirely from GitHub: Actions → **Infra → Run workflow**. Jobs run on **GitHub-hosted** runners via OIDC, so they work even while your infra is down — including the destroy itself, which runs remotely instead of dying with the self-hosted runner it deletes. No AWS keys are stored in GitHub (short-lived OIDC tokens only).

### One-time bootstrap

```bash
export AWS_PROFILE=<your-profile>
cd infra/github_oidc
terraform init
terraform apply      # creates the GitHub OIDC provider + role ai-lab-github-infra
```

Copy the `role_arn` output, then in GitHub → Settings → Secrets and variables → **Actions → Variables** add:

| Variable | Value |
|---|---|
| `AWS_INFRA_ROLE_ARN` | the `role_arn` output above |

Required gate: GitHub → Settings → **Environments** → `infra-ops` → add **required reviewers** and restrict **deployment branches** to `main`. All jobs in `infra.yml` (both `plan` and `apply`/`destroy`) and `app-deploy.yml` run in that environment, so every execution waits for human approval. When `apply` or `destroy` is selected, `plan` runs first so you can review the exact changes before approving execution.

### Using it

Actions → **Infra** → **Run workflow** (from `main`) → choose:

| Input | Meaning |
|---|---|
| `action: plan` | preview pending changes (read-only) |
| `action: apply` | create/update the whole stack |
| `action: destroy` | tear the stack down — also requires typing `destroy` into `confirm_destroy` |

Notes:

- The OIDC trust policy pins access to this repo's `main` branch and the `infra-ops` environment — dispatch from `main` (the default).
- An `apply` that recreates the runner needs a **fresh registration token** in SSM (they expire ~1 h). Either put one there manually (Step 2) before running, or store a PAT with `repo` scope as the Actions secret **`GH_PAT_RUNNER_ADMIN`** — the workflow then refreshes the token automatically before applying.
- `destroy` auto-deletes the `/ai-lab/app-image/*` SSM parameters; remove the stale **Offline** runner entry in GitHub → Settings → Actions → Runners at your leisure.
- Instance `user_data` changes do **not** force instance replacement (`user_data_replace_on_change = false`) — bootstrap only runs at first boot anyway, so `apply` stays idempotent. Rebuild an instance deliberately with `terraform apply -replace=module.github_runner.aws_instance.runner` (or `module.k8s_node.aws_instance.k8s_node`) — a runner rebuild needs a fresh registration token first, and a node rebuild wipes its PVC (recover with `/documents/rescan`).
- The role is lab-grade (`AdministratorAccess`, but assumable only by this repo's workflows via short-lived OIDC tokens). For a tighter setup, replace the AWS-managed policy in `infra/github_oidc/` with a scoped one.

## Frontend deployment (S3 + CloudFront)

The React + Vite chatbot UI (`frontend/`) is hosted as a static site on a **private S3 bucket** behind **CloudFront with Origin Access Control (OAC)** (`infra/modules/frontend_site/`). It adds zero load to the k3s EC2 node and serves over HTTPS.

1. Wire `module "frontend_site"` into `infra/main.tf` and expose `module.frontend_site.url` in `infra/outputs.tf`, then run **Actions → Infra (`apply`)**.
   - This creates the private S3 bucket, CloudFront OAC + distribution (`403`/`404` → `/index.html` SPA fallback), and publishes `/ai-lab/frontend/{bucket,distribution-id,url}` to SSM.
2. Run **Actions → Frontend Deploy → Run workflow** (gated by `infra-ops`).
   - Runs on **`ubuntu-latest`** via OIDC — it only needs Node 20 to build `frontend/dist/` and the AWS API (S3 + CloudFront), **not** access to the private VPC or k3s API, so it avoids the `t3.micro` runner's memory limits and works even when the EC2 runner is stopped.
   - Optionally pass `api_base_url` (or set repo variable `VITE_API_BASE_URL`).
3. **HTTPS / CORS note:** CloudFront serves the UI over `https://`. Browsers block `fetch()` from an HTTPS page to a plain `http://<node-ip>:30080` backend (mixed content). For live browser-to-backend calls, place the backend behind HTTPS (e.g. CloudFront/ALB/Ingress TLS) and set `CORS_ORIGINS` on the FastAPI app to the CloudFront origin.

## Cost sanity (us-east-1, free tier / low-cost)

| Resource | Tier | Cost |
|---|---|---|
| t3.micro ×2 | Free tier (750 hrs/mo, first year) | $0 after free tier |
| EBS 20 GB gp3 ×2 (root volumes) | Free tier includes 30 GB EBS | $0 in year one |
| S3 / SQS / SSM | Pay-per-request | Pennies at lab scale |
| DynamoDB (locks) | Pay-per-request | Pennies |
| Surplus CPU credits (t3 "unlimited") | Only during long docker builds | A few cents per build |
