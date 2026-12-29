# Local Windows setup

## Installation and source checkout

The standalone app is installed under `%USERPROFILE%\Apps\Colab-GPU-Studio`. Syncing the source checkout leaves that installation unchanged. Run these checks from the checkout to inspect the installed dashboard, backup tools, and bundled libraries.

```powershell
py -3.11 scripts\update_standalone.py --check
py -3.11 scripts\update_standalone.py --backup-tools --check
py -3.11 scripts\update_standalone_runtime.py --check
```

The first check looks for the Colab balance check, rolling CU estimates, and the [CU calculator](../README.md#estimate-a-colab-session). If only the calculator is missing, apply the [credits dashboard update](../README.md#credits-dashboard). The bundled Python libraries and backup tools have separate updaters.

The dashboard updater verifies the installed web files and rolling totals automatically. To [repeat that check offline](../README.md#verify-the-installed-dashboard), run the following command from the checkout. It uses sample records and works with a blank `GPU_UNIT_RATE` in the installed app.

```powershell
py -3.11 scripts\update_standalone.py --verify-dashboard
```

To test the installed CU calculator with simulated balances, [set up Playwright](../README.md#test-the-installed-cu-calculator) and run this separate check. Studio can stay closed.

```powershell
.\.venv\Scripts\python.exe scripts\update_standalone.py --verify-calculator
```

Set `OFFLINE_CHROMIUM` to the path of an existing Chrome or Edge executable if needed.

The desktop shortcut starts or reopens the standalone app at `http://127.0.0.1:8788/`. Its access password is the `STUDIO_PASSWORD` value in the installed app's private `.env`.

## Google Drive and Colab

The local installation uses a personal Google Cloud OAuth Web application with this callback:

```text
http://127.0.0.1:8788/api/gpu/auth/google/callback
```

Google Drive API and Colab API must be enabled in the Google Cloud project. The OAuth app remains in External/Testing mode with the owner's account as a test user. Required scopes:

```text
https://www.googleapis.com/auth/drive.file
https://www.googleapis.com/auth/colaboratory
```

Import the private Web client JSON through Studio's Google app configuration, add an account alias, and authorize Drive and Colab separately. The active installation stores client and refresh-token secrets encrypted in its local database. Preserve its `.env` encryption key when backing up that database privately; neither belongs in Git.

Safe configuration values for this setup:

```dotenv
SITE_URL=http://127.0.0.1:8788
GPU_STORAGE=drive
GPU_MODEL_CACHE=drive
GPU_REAL_ENABLED=0
GPU_MAX_RUNTIME_MINUTES=30
GPU_DAILY_UNITS=10
GPU_MONTHLY_UNITS=100
GPU_MAX_JOB_UNITS=5
GPU_UNIT_RATE=
BIND_IP=127.0.0.1
BIND_PORT=8788
```

The CU limits are Studio defaults for the last 24 hours and 31 days. With `GPU_UNIT_RATE` blank, the [usage panel](../README.md#track-studio-usage) shows a dash for each estimate. The selected Google account's balance is available separately through **Check balance**. Review the limits and set an appropriate CU-per-minute rate before enabling real compute.

The app creates its model cache at `AI-Studio/owner/models` and environment cache at `AI-Studio/owner/runtime-cache` in Drive. These folders are ready in the active installation. **Models will be selected and installed later**; preparing model caches or running GPU smoke tests is not part of the repository sync.

## Windows compatibility changes

- `api/app/gpu/runtime_worker.py`: import `fcntl` inside the Linux worker's lock context rather than when a Windows controller imports the module.
- `api/app/file_locks.py` and `api/app/db.py`: retain cross-process exclusion using `msvcrt` on Windows and `fcntl` on POSIX.
- `api/app/launcher.py`: configure UTF-8 logs, initialize the schema before starting API/worker/watchdog processes, and report startup failures with a nonzero exit status.
- `start.bat`: reopen an existing Studio on port 8788 when no arguments are supplied; use the packaged executable or a source checkout's `.venv`, forward explicit arguments, and preserve exit status.
- Source setup and first-launch defaults use Drive storage and model caching with real GPU execution disabled; newly generated credentials are not echoed to logs.
- Offline browser checks use Playwright's platform browser or an explicit `OFFLINE_CHROMIUM` executable, recreate evidence folders after cleanup, and write UTF-8 reports. The offline gate resolves `npm.cmd` on Windows.

The original compatibility fixes were applied to the installation and source snapshot. Later source updates require a separate deployment; the active installation's private configuration and runtime are preserved. Upstream updates may need these fixes reapplied until equivalent changes are included upstream.

## Verification already completed

- The standalone Windows download matched its published SHA-256 digest.
- Launcher self-test printed `SELF_TEST_OK`; homepage and health endpoint returned HTTP 200.
- Separate processes verified exclusion and release for dispatch, admission, and upload locks.
- Drive and Colab OAuth connections were verified in the app.
- Drive cache folders were created and a read-only Colab runtime-spec request succeeded.
- No Colab runtime was allocated and no model weights were downloaded during setup.

The installed app displays the configured model cache and output destinations on **Compute**. **Check balance** reads the selected account's Colab subscription without allocating a runtime or consuming CU. If Studio requests reauthorization, use the **Colab** row in **Settings → Google accounts** and sign in to the same Google account. If Google provides only the plan tier, Studio shows the plan and links to Colab. The Studio daily and monthly budgets appear separately from that account balance.
