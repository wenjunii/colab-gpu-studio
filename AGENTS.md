# Project working preferences

## Sync and verification

- Keep regular sync to `wenjunii/colab-gpu-studio`. After completing a task, run checks appropriate to the changes, clean disposable task artifacts, then commit and push the related changes together.
- Use the maintainer's GitHub noreply address for commits. Run `scripts/sync_github.py` from the tested topic branch to merge the pull request and fast-forward local `main`. For manual GitHub CLI merges, pass the noreply address explicitly with `--author-email`. Check the history before pushing from an older checkout.
- Review the diff and staged files before committing. Preserve unrelated user changes, and exclude credentials, account data, model weights, generated media, runtime bundles, and local environments.
- GitHub Actions is disabled for this repository. Prefer local checks; do not enable automatic push, pull request, or scheduled workflows unless the user requests them. Do not force-push or rewrite remote history as routine maintenance.

## Automatic cleanup after tasks

- The user authorizes routine cleanup of known disposable task files after verification, without asking again. This includes one-off validation scripts, scratch files, completed installation archives, abandoned partial downloads, regenerable reports and test screenshots, and redundant task copies when no longer needed.
- Verify each exact target and its dependencies before removal. Age or absence from the current workflow alone does not establish that a file is unused. Keep reusable validation tools and tests.
- Preserve active or shared models, required tools and environments, source files, reference inputs, credentials, account databases, and user outputs unless removal is authorized.
- When the user retires a workflow, remove models downloaded exclusively for it only after checking for shared dependencies.
- Prefer the Recycle Bin when practical. Do not empty it or delete unrelated files. Briefly report material cleanup, approximate size when useful, and recoverability.
- Perform cleanup as part of task completion. These instructions do not create a background schedule. Keep regenerated disposable outputs ignored by Git.

## Current operating scope

- The running standalone installation is separate from this source checkout at `%USERPROFILE%\Apps\Colab-GPU-Studio`. Preserve its private configuration, runtime, and data.
- Model installation is deferred and real GPU use remains disabled. Do not install models, allocate Colab runtimes, enable real GPU execution, or spend credits until requested.
