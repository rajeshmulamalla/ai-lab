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

GitHub branch protection on `main` should be enabled (Settings → Branches → Add rule for `main`):
- ✅ Require a pull request before merging
- ✅ Require status checks to pass (CI workflow)
- ✅ Block force pushes and deletions

If a commit lands on `main` by accident, revert it via a **revert PR** (see PR #4 for an example) rather than force-pushing.
