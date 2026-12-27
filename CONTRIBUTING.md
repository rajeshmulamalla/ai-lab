# Contributing to ai-lab

## 🚫 Never push directly to `main`

**All changes must go through a pull request.** Commits pushed directly to `main` bypass review and will be reverted. This applies to everyone — including repo owners and AI agents.

### Required workflow

1. **Create a feature branch** from the latest `main`:

   ```bash
   git checkout main
   git pull
   git checkout -b task/<short-description>   # e.g. task/deployment-runbook
   ```

2. **Commit your changes** on that branch with a clear message.

3. **Push the branch** to origin:

   ```bash
   git push -u origin task/<short-description>
   ```

4. **Open a pull request** against `main` on GitHub, describe the change, and wait for review/CI.

5. **Merge via GitHub** (PR merge button). Do not `git push origin main` locally.

### Why

- Direct pushes to `main` skip CI (`.github/workflows/ci.yml`) and the Deploy workflow review.
- Reviewable PRs keep history clean: every change is traceable to a reviewed PR (see `git log --merges`).
- This rule is also recorded in `docs/deployment-runbook.md` so it travels with the deployment docs.

### Enforcement

`main` is protected by a GitHub **ruleset** named `protect-main`, applied by the [Setup branch protection on main](.github/workflows/setup-branch-protection.yml) workflow (`workflow_dispatch` — run it once from the Actions tab; it's idempotent). The ruleset:
- ✅ Requires a pull request before merging (0 approvals needed — solo-friendly)
- ✅ Requires the `test` CI check to pass
- ✅ Blocks force pushes and branch deletion
- ✅ Applies to repository admins too — a direct `git push origin main` is rejected by GitHub

If a commit lands on `main` by accident, revert it via a **revert PR** (see PR #4 for an example) rather than force-pushing.

## 🔒 No sensitive information in docs or code

**Never commit real credentials, account identifiers, or environment-specific secrets** to this repo — including in docs, `.md` files, code comments, and commit messages. Assume everything committed is public.

Do **not** include:

- AWS account IDs (e.g. in prose, comments, or examples)
- Local AWS profile names
- Real tokens, API keys, passwords, or PATs (even "stale" ones)
- Hostnames, IPs, or bucket names tied to a real account, when avoidable

Instead:

- Use placeholders in examples: `export AWS_PROFILE=<your-profile>`, `YOUR_RUNNER_REGISTRATION_TOKEN`, `ghcr.io/<owner>/ai-lab-app`
- Keep real values in your shell, `~/.aws/config`, SSM, or GitHub repo secrets
- If sensitive data was committed, rotate the credential immediately — removing it from the current revision is not enough (it stays in git history)
