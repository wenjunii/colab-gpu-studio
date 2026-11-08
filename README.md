# Colab GPU Studio — private workspace

Source for the personal Windows installation of Colab GPU Studio, based on upstream **v0.2.15** with local Windows compatibility fixes. The original project is [TizenryA/colab-gpu-studio](https://github.com/TizenryA/colab-gpu-studio); the original [README](https://github.com/TizenryA/colab-gpu-studio/blob/761f6bb2086ff852e078c37ca8e3e18aee4237d2/README.md) and [English guide](https://github.com/TizenryA/colab-gpu-studio/blob/761f6bb2086ff852e078c37ca8e3e18aee4237d2/README.en.md) are available at the imported commit.

## Current setup

- Models and the ComfyUI environment are configured to persist in **Google Drive**. Colab supplies temporary compute when enabled.
- **Model installation is deferred.** No model weights are included in this repository.
- **Real GPU use is disabled** until a model, CU rate, and spending budget are selected.
- Google Drive and Colab OAuth connections were verified in the local installation. Credentials and the account database remain on that machine and are not backed up by Git.
- The current web UI shows app spending budgets, not the account's live remaining Colab credit balance. The connected Web OAuth subscription response can report the plan tier without a remaining balance.

See [docs/LOCAL_WINDOWS_SETUP.md](docs/LOCAL_WINDOWS_SETUP.md) for configuration and validation details.

## Windows fixes

- Defer the Linux-only `fcntl` import until the remote Colab worker actually uses it.
- Use Windows byte-range locks for local SQLite dispatch, admission, and upload coordination; keep POSIX file locks on Linux.
- Write Unicode-safe launcher logs, initialize the database before starting child processes, and return a failing startup status when a child exits unexpectedly.
- Preserve the packaged Windows `start.bat`, which reopens an already running instance. It requires the standalone distribution's Python runtime and executable; those binaries are deliberately excluded from this source repository.

## Run from source

Requires Python 3.11+, Node.js/npm, and Git. The installed standalone app is separate from this checkout.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
npm.cmd --prefix web ci
npm.cmd --prefix web run build
.\.venv\Scripts\python.exe scripts/init_env.py --site-url http://127.0.0.1:8788
```

Edit the generated `.env` to set `GPU_STORAGE=drive` and `GPU_MODEL_CACHE=drive`; leave `GPU_REAL_ENABLED=0`. The initialization script generates private passwords and encryption keys and intentionally does not overwrite an existing configuration. Then start the local app:

```powershell
.\.venv\Scripts\python.exe -m app.launcher
```

Use a free local port if the standalone installation is already running on port 8788. A separate installation also needs its own matching OAuth callback configuration; this repository does not contain the active installation's credentials or database.

## Source control

Keep `.env`, Google OAuth JSON, tokens, databases, runtime packages, model weights, logs, and generated outputs out of Git. `.gitignore` and `.dockerignore` cover the local installation artifacts. Only source code, dependency locks, configuration examples, upstream reference material, and sanitized setup documentation are synced.

Sync completed, verified task changes to the private repository after routine cleanup. GitHub Actions is disabled for this repository; verification runs locally. Generated validation reports and test screenshots are ignored so repeated checks do not create sync churn. Historical upstream reports remain accessible at the pinned source commit.

Project instructions in [AGENTS.md](AGENTS.md) carry forward automatic cleanup and task-end sync. Cleanup happens as part of each task; there is no background cleanup schedule.

Upstream provenance is recorded in [UPSTREAM.md](UPSTREAM.md). The upstream **AGPL-3.0** license and notices are preserved in [LICENSE](LICENSE).
