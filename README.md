# Colab GPU Studio — private workspace

Source for the personal Windows installation of Colab GPU Studio, based on upstream **v0.2.15** with local Windows compatibility fixes. The original project is [TizenryA/colab-gpu-studio](https://github.com/TizenryA/colab-gpu-studio); the original [README](https://github.com/TizenryA/colab-gpu-studio/blob/761f6bb2086ff852e078c37ca8e3e18aee4237d2/README.md) and [English guide](https://github.com/TizenryA/colab-gpu-studio/blob/761f6bb2086ff852e078c37ca8e3e18aee4237d2/README.en.md) are available at the imported commit.

## Current setup

- Models and the ComfyUI environment are configured to persist in **Google Drive**. Colab supplies temporary compute when enabled.
- **Model installation is deferred.** No model weights are included in this repository.
- **Real GPU use is disabled** until a model, CU rate, and spending budget are selected.
- Google Drive and Colab OAuth connections were verified in the local installation. Credentials and the account database remain on that machine and are not backed up by Git.
- The source checkout's **Compute** page shows Studio's daily and monthly budgets and the configured destinations for outputs and model caching. Select a connected Colab account and choose **Check balance** to request its balance from Google. The check works in normal Studio mode with real GPU execution disabled. Some Web OAuth accounts receive only a plan tier. In that case, use the Google Colab link to view the balance on the account.

See [docs/LOCAL_WINDOWS_SETUP.md](docs/LOCAL_WINDOWS_SETUP.md) for configuration and validation details.

## Windows fixes

- Defer the Linux-only `fcntl` import until the remote Colab worker actually uses it.
- Use Windows byte-range locks for local SQLite dispatch, admission, and upload coordination; keep POSIX file locks on Linux.
- Write Unicode-safe launcher logs, initialize the database before starting child processes, and return a failing startup status when a child exits unexpectedly.
- The frontend builds on case-insensitive Windows filesystems. Offline API tests allow Windows asyncio's internal socket pair while keeping external HTTP and socket connections blocked.
- `start.bat` supports both the packaged installation and a prepared source checkout. With no arguments it reopens an existing Studio on port 8788; explicit arguments are forwarded to the launcher. It preserves the launcher's exit status and works from other directories, including paths containing spaces.
- New configurations default to Drive storage and model caching with real GPU use disabled. Generated passwords remain in `.env` and are not printed in launcher logs. Existing configuration is preserved.

## Open the installed app

Use the desktop shortcut or run `%USERPROFILE%\Apps\Colab-GPU-Studio\start.bat`. The active installation has its own credentials and runtime. Updates to this source checkout are synced to GitHub; they must be deployed separately to change the installed app.

## Run from source

Requires Python 3.11+, Node.js/npm, and Git. The installed standalone app is separate from this checkout.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
npm.cmd --prefix web ci
npm.cmd --prefix web run build
.\.venv\Scripts\python.exe scripts/init_env.py
```

The generated `.env` uses `http://127.0.0.1:8788`, `GPU_STORAGE=drive`, `GPU_MODEL_CACHE=drive`, and `GPU_REAL_ENABLED=0`. The initialization script generates private passwords and encryption keys and refuses to overwrite existing configuration. Read the login password from `STUDIO_PASSWORD` in that file. Then start the local app:

```powershell
.\start.bat
```

Use a free local port if the standalone installation is already running on port 8788. For example, initialize a new checkout with `scripts/init_env.py --site-url http://127.0.0.1:8789`, then run `.\start.bat --port 8789`. If `.env` already exists, edit its `SITE_URL` to match that port. A separate installation also needs its own matching OAuth callback configuration; this repository does not contain the active installation's credentials or database.

## Local verification

Run the focused setup and launcher regressions after installing the Python dependencies:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_local_scripts.py -v
npm.cmd --prefix web run test:contract
```

Run the full offline gate under Linux or WSL. Some artifact tests require the POSIX `fcntl` module. Set up the optional Python test dependencies, frontend dependencies, and Playwright Chromium in that environment:

```bash
python -m pip install -e ".[test]"
npm --prefix web ci
python -m playwright install chromium
python scripts/verify_offline.py
```

The browser scripts use Playwright's installed Chromium by default. Set `OFFLINE_CHROMIUM` only to use a specific existing executable. Evidence directories are recreated automatically, paths are anchored to this checkout, and reports use UTF-8. The full gate launches isolated Mock servers with real GPU execution disabled and records results under `docs/offline-evidence/`; it does not use your Google account or allocate Colab compute. Historical upstream results do not establish that the full gate passes on this Windows checkout.

## Source control

Keep `.env`, Google OAuth JSON, tokens, databases, runtime packages, model weights, logs, and generated outputs out of Git. `.gitignore` and `.dockerignore` cover the local installation artifacts. Only source code, dependency locks, configuration examples, upstream reference material, and sanitized setup documentation are synced.

Sync completed, verified task changes to the private repository after routine cleanup. GitHub Actions is disabled for this repository; verification runs locally. Generated validation reports and test screenshots are ignored so repeated checks do not create sync churn. Historical upstream reports remain accessible at the pinned source commit.

Project instructions in [AGENTS.md](AGENTS.md) carry forward automatic cleanup and task-end sync. Cleanup happens as part of each task; there is no background cleanup schedule.

Upstream provenance is recorded in [UPSTREAM.md](UPSTREAM.md). The upstream **AGPL-3.0** license and notices are preserved in [LICENSE](LICENSE).
