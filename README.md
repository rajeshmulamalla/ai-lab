# ai-lab

Low-cost multi-purpose request receiver platform: a k3s Kubernetes cluster and a
GitHub Actions self-hosted runner on free-tier AWS EC2 instances, provisioned
with Terraform. A FastAPI app deployed to the cluster receives webhooks from a
chatbot client and a Teams AI assistant.

See [docs/plans/free-tier-k8s-plan.md](docs/plans/free-tier-k8s-plan.md) for the
architecture and design decisions.

## Layout

```
infra/
├── backend/          # S3 + DynamoDB for Terraform remote state (apply first)
├── modules/
│   ├── network/      # VPC, public subnets, security groups
│   ├── k8s_node/     # EC2 (t3.micro) running k3s
│   └── github_runner/ # EC2 (t3.micro) running the GitHub Actions runner
├── k8s/              # Kubernetes manifests for the app (applied by CI/CD)
├── main.tf           # Root module wiring everything together
├── variables.tf
├── outputs.tf
└── terraform.tfvars.example
app/                  # FastAPI app + Dockerfile + tests
.github/workflows/    # ci.yml, deploy.yml (run on the self-hosted runner)
```

## Setup

### Prerequisites

- AWS account (free tier) and `terraform` >= 1.0
- A GitHub repository (this one) with Actions enabled
- AWS credentials configured locally (`aws configure`)

### Step 1 — Terraform remote state (once)

```bash
cd infra/backend
terraform init
terraform apply
```

Then uncomment the `backend "s3"` block in `infra/main.tf`, adjust the bucket
name if needed, and run `terraform init` again from `infra/`.

### Step 2 — GitHub runner registration token

Create a registration token for your repo:
GitHub → Settings → Actions → Runners → **New self-hosted runner** (copy the
token shown in the `./config.sh --token ...` command), then store it in SSM:

```bash
aws ssm put-parameter \
  --name /ai-lab/runner/registration-token \
  --type SecureString \
  --value "YOUR_RUNNER_REGISTRATION_TOKEN" \
  --region us-east-1
```

Do this **before** applying Step 3 — the runner instance fetches this token at
boot.

### Step 3 — Provision the infrastructure

```bash
cd infra
cp terraform.tfvars.example terraform.tfvars   # edit github_owner / github_repo
terraform init
terraform apply
```

Outputs give you the k8s node public IP and the runner public IP. k3s installs
itself on the node and publishes its kubeconfig to SSM at
`/ai-lab/k3s/kubeconfig`.

### Step 4 — Build and push the app image

Update `image:` in `infra/k8s/deployment.yaml` to point at your registry
(GHCR / Docker Hub), then build and push:

```bash
cd app
docker build -t ghcr.io/<owner>/ai-lab-app:latest .
docker push ghcr.io/<owner>/ai-lab-app:latest
```

### Step 5 — GitHub secrets

In your repo → Settings → Secrets and variables → Actions, add:

- `CHATBOT_WEBHOOK_SECRET` — secret chatbot clients must send in the
  `X-Webhook-Secret` header
- `TEAMS_WEBHOOK_SECRET` — same for the Teams AI assistant

The deploy workflow creates the Kubernetes secret `app-secrets` from these.

### Step 6 — Deploy

Push to `main` (or run the **Deploy** workflow manually). The workflow runs on
your self-hosted runner, fetches the kubeconfig from SSM, and applies
`infra/k8s/`.

### Step 7 — Test the endpoints

```bash
NODE_IP=<k8s-node-public-ip from terraform output>

# Health check
curl http://${NODE_IP}:30080/healthz

# Chatbot webhook
curl -X POST http://${NODE_IP}:30080/webhook/chatbot \
  -H "X-Webhook-Secret: <CHATBOT_WEBHOOK_SECRET>" \
  -H "Content-Type: application/json" \
  -d '{"text": "hello"}'

# Teams webhook
curl -X POST http://${NODE_IP}:30080/webhook/teams \
  -H "X-Webhook-Secret: <TEAMS_WEBHOOK_SECRET>" \
  -H "Content-Type: application/json" \
  -d '{"type": "message", "text": "hi"}'
```

Wrong or missing secrets return `401`.

## Teardown

```bash
cd infra && terraform destroy
```

The GitHub runner should be removed from GitHub (Settings → Actions → Runners)
afterwards.
