# Plan: Low-Cost Multi-Purpose Chatbot + Teams Assistant Platform (Terraform IaC)

> Status: **plan only** — no implementation yet. Confirm the open decisions in §2 before starting.

## 1. Goal

Provision on AWS (assumed `us-east-1`, free-tier eligible) using Terraform:

1. A small Kubernetes cluster (k3s, single node) on a free-tier EC2 instance (t3.micro) or, if the node is too small, a low-cost t3.small.
2. A free-tier EC2 instance (t3.micro) hosting a self-hosted **GitHub Actions runner**, used for CI/CD of the app and of the IaC itself.
3. A multi-purpose HTTP **request receiver** deployed on the cluster, exposing webhook endpoints consumed by:
   - a **chatbot client** (Slack / Discord / custom webhook — modeled as a generic webhook source), and
   - a **Microsoft Teams AI assistant** (Teams channel / Bot Framework inbound webhook).

The platform will accept inbound requests from both sources, validate them (per-source shared secret), and acknowledge them. Response/echo behaviour is deliberately source-agnostic so more sources can be added later.

## 2. Assumptions & open decisions

| # | Decision | Options | Default in plan |
|---|----------|---------|------------------|
| 1 | Cloud / region | AWS, any region | AWS, `us-east-1` (free tier eligible) |
| 2 | Kubernetes distribution | k3s on EC2 / EKS / kind | **k3s on a single t3.micro EC2** (EKS control plane is not free; kind has no real infra) |
| 3 | Node size | t3.micro (free tier) / t3.small (low cost) | t3.micro; switch to t3.small only if the node is too small |
| 4 | Runner instance | separate t3.micro / reuse the k8s node instance | separate t3.micro (clear separation; both fit in the free tier) |
| 5 | Chatbot platform | Slack / Discord / generic webhook | generic webhook (per-source secret) |
| 6 | Teams integration | Teams channel webhook / Bot Framework / Adaptive Cards via API | Teams channel webhook (per-source secret) |
| 7 | App language / framework | Python FastAPI / Node / Go | Python FastAPI (any stateless HTTP service works) |
| 8 | Deployment of the app | plain YAML + `kubectl apply` / Terraform `kubernetes_*` resources / Helm | plain YAML in git, applied by a GitHub Actions workflow on the self-hosted runner |
| 9 | DNS / TLS | none (NodePort HTTP) / Caddy / ALB / ACM | none in phase 1; add Caddy/ALB later if public HTTPS is required |

## 3. Architecture

```
Internet
  │
  ├─ Chatbot client ──POST /webhook/chatbot ─┐
  │                                          │
  └─ Teams AI assistant ──POST /webhook/teams─┼──► NodePort service on k8s node (NodePort 30080)
                                               │
GitHub Actions (workflows) ──► self-hosted runner EC2
                                 │  (kubeconfig via SSM Parameter)
                                 ▼
                          k8s (k3s, single t3.micro node)
                                 ▼
                          app (FastAPI, 1 replica)
                          GET  /healthz
                          POST /webhook/chatbot
                          POST /webhook/teams
```

Key points:

- The k8s node is an EC2 instance in a public subnet (auto public IP) with k3s installed via user_data (`curl -sfL https://get.k3s.io | sh -`).
- The app is exposed via a Kubernetes **Service of type NodePort** (e.g., NodePort `30080` → container port `8000`). External callers use `http://<k8s-node-public-ip>:30080/webhook/chatbot` etc. This keeps the design free-tier friendly (no ALB ~$16/mo).
- The GitHub Actions runner is a second EC2 instance (t3.micro) in the same VPC; workflows run on it and use the kubeconfig (published from the k8s node) to deploy the app.

## 4. Resource inventory (Terraform)

| Resource | Type | Config | Notes |
|---|---|---|---|
| VPC | `aws_vpc` | CIDR `10.0.0.0/16` | 1 IGW, 1 route table |
| Subnets | `aws_subnet` | 2 public subnets (one per instance) | one for k8s node, one for runner |
| Security groups | `aws_security_group` | – | node SG: egress all, ingress from runner SG on NodePort ports + NodePort range; runner SG: egress to node SG (TCP 6443), egress internet (443); node SG also allows NodePort ingress from anywhere (0.0.0.0/0) since the node has a public IP |
| k8s node EC2 | `aws_instance` | t3.micro, key pair, user_data installs k3s | single-node cluster |
| Runner EC2 | `aws_instance` | t3.micro, user_data installs GitHub Actions runner (runner tarball + `config.sh --unattended`) | runner name/labels configurable; registration token from Secrets Manager/SSM |
| kubeconfig | SSM Parameter (SecureString) | path e.g. `/ai-lab/k3s/kubeconfig` | published from the k8s node; used by the deploy workflow |
| Runner registration token | Secrets Manager / SSM | e.g. `/ai-lab/runner/registration-token` | stored securely, passed to `config.sh --token` |

App workload (Deployment + NodePort Service + ConfigMap + Secret for webhook secrets) is defined as plain YAML under `infra/k8s/` (see §6) and applied via `kubectl`.

## 5. Terraform design

Root of `infra/`:

```
infra/
├── main.tf          # providers (aws, kubernetes if used), backend (S3 + DynamoDB for state)
├── variables.tf
├── outputs.tf       # node public IPs, kubeconfig location, runner info
├── terraform.tfvars # prod values
└── modules/
    ├── network/     # VPC, subnets, IGW, route tables, SGs
    ├── k8s_node/    # EC2 (t3.micro) + user_data installing k3s
    └── github_runner/ # EC2 (t3.micro) + user_data installing GitHub Actions runner
```

App deployment stays as YAML (`infra/k8s/`) — alternatives considered: Terraform `kubernetes_*` resources (full IaC but kubeconfig/auth plumbing is heavier), Helm (overkill for one small app). Revisit if the app grows.

## 6. App design (multi-purpose request receiver)

- Framework: Python FastAPI (3.11 slim image). Stateless; single replica (the cluster is single-node).
- Endpoints:
  - `GET /healthz` → `{"status":"ok"}`
  - `POST /webhook/chatbot` → expects a chatbot payload (Slack/Discord-style JSON), validates the shared secret (`X-Webhook-Secret: <CHATBOT_WEBHOOK_SECRET>` header), returns `200 {"received": true, "source": "chatbot"}`.
  - `POST /webhook/teams` → same pattern with `TEAMS_WEBHOOK_SECRET`.
  - Unknown `/webhook/*` → `404`.
- Configuration: env vars for the two webhook secrets, supplied via a Kubernetes Secret (`app-secrets`) created from SSM parameters or out-of-band (`kubectl create secret generic app-secrets ...`).
- Service: `type: NodePort`, port `30080` → container port `8000`. External callers use `http://<node-ip>:30080/webhook/<source>`.

## 7. GitHub Actions design (self-hosted runner)

- `.github/workflows/ci.yml` — on push/PR; runs on the self-hosted runner (`runs-on: self-hosted`); steps: checkout, setup Python, install deps, run tests/lint.
- `.github/workflows/app-deploy.yml` — manual (`workflow_dispatch`); needs the k8s kubeconfig (fetched via `aws ssm get-parameter --with-decryption`); steps: setup kubectl, `kubectl apply -f infra/k8s/`, `kubectl rollout status deployment/app`.
- Runner must be registered with labels (e.g., `self-hosted`, `linux`) so it picks up workflow jobs.

## 8. Phases

- **Phase 0 – Foundations:** repo layout (`.github/workflows/`, `infra/`), Terraform backend (S3 + DynamoDB) or local state for the first run, `terraform init/validate`.
- **Phase 1 – Network & compute:** VPC, subnets, SGs; k8s node EC2 (k3s via user_data); runner EC2 (GitHub Actions runner via user_data, token from Secrets Manager/SSM); outputs (public IPs).
- **Phase 2 – Kubernetes app:** YAML for Deployment/Service/ConfigMap/Secret under `infra/k8s/`; publish kubeconfig to SSM Parameter; deploy once (manually or via workflow).
- **Phase 3 – CI/CD:** ci.yml (ubuntu-latest) + app-deploy.yml (manual); verify webhook endpoints with test payloads (correct secret → 200, wrong secret → 401/403).
- **Phase 4 – Harden:** TLS (Caddy / ALB + ACM) if public HTTPS is needed; swap t3.micro → t3.small for the k8s node if RAM-bound; observability (metrics/logging); consider single-instance reuse as a cost optimization.

## 9. Validation checklist

- `terraform validate` / `terraform plan` / `terraform apply` succeed.
- On the k8s node: `kubectl get nodes`, `kubectl get pods -A` (k3s components + app pod Running).
- From the runner (or locally with kubeconfig): `kubectl apply -f infra/k8s/` works; rollout complete.
- Webhook tests: `curl -X POST http://<node-ip>:30080/webhook/chatbot -H "X-Webhook-Secret: <secret>" -d '{"text":"hi"}'` → 200; wrong secret → rejected.
- GitHub Actions workflow appears as "run" on the self-hosted runner in the Actions UI.

## 10. Cost estimate (us-east-1, on-demand, Linux; approximate)

| Resource | First 12 months | After free tier |
|---|---|---|
| 2 × t3.micro | $0 (750 h/mo free tier each) | ~$7.6/mo each → ~$15/mo total |
| Egress / other | negligible | negligible |
| Optional: t3.small for k8s node (if t3.micro too small) | $0 (still within free tier) | ~$15/mo |

Total: **$0 for the first 12 months**; ~**$15/month** afterwards (or ~$7.6/mo if a single instance is reused for both k8s and the runner).

## 11. Risks & open items to confirm

1. Region must be free-tier eligible (assume `us-east-1`).
2. t3.micro RAM may be tight for k3s + running the app + the GitHub runner on one machine — if the k8s node can't fit, move to t3.small (low cost).
3. Chatbot platform specifics (Slack signing secret vs. generic secret) and Teams channel vs. Bot Framework details affect only the secret/payload handling in §6.
4. TLS/DNS: NodePort gives HTTP only; public HTTPS requires Caddy/ALB/ACM (future phase).
5. Secret flow for the webhook secrets (SSM → k8s Secret) and for the GitHub runner registration token.
