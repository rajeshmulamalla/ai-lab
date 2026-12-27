# AGENTS.md

Instructions for AI agents (OpenCode, Claude Code, and similar) working in this repository.

## Non-negotiable rules

1. **Never push directly to `main`.** All changes flow through: feature branch → push branch → pull request → merge on GitHub. Direct pushes bypass CI and review and get reverted (see PR #4 for an example). `main` is protected by the `protect-main` ruleset — GitHub rejects direct pushes.
2. **Never commit sensitive information.** No AWS account IDs, local profile names, tokens, API keys, passwords, or account-specific bucket names — in docs, `.md` files, code comments, or commit messages. Use placeholders (`<your-profile>`, `ghcr.io/<owner>/...`, `YOUR_..._TOKEN`). If something leaks, rotate the credential — it stays in git history forever.
3. **No destructive operations without explicit user approval:** force pushes, history rewrites, branch deletions, `terraform apply` against AWS.

## Workflow

- Branch from latest `main`; name it `task/<short-description>`.
- Stage only the files you actually changed — never `git add -A` blindly (the working tree may hold unrelated local changes).
- After pushing a branch, open a PR against `main` and leave it open for review. Do not self-merge unless asked.
- Tests: `cd app && pytest -v` (offline, mocked). CI requires them to pass before merge.

## Layout

- `infra/` — Terraform: `backend/` (remote state, apply first), `modules/`, `k8s/`, root module.
- `app/` — FastAPI app: `main.py`, `rag/` (agents, store, parsers), `tests/`.
- `docs/` — plans, walkthroughs, `deployment-runbook.md` (bootstrap order: Terraform → runner → GitHub Actions).

Full policy: [CONTRIBUTING.md](CONTRIBUTING.md)
