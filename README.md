# Colab GPU Studio

Colab GPU Studio based on upstream **v0.2.15** with Windows compatibility fixes and a Colab credits dashboard. The original project is [TizenryA/colab-gpu-studio](https://github.com/TizenryA/colab-gpu-studio). Its [README](https://github.com/TizenryA/colab-gpu-studio/blob/761f6bb2086ff852e078c37ca8e3e18aee4237d2/README.md) and [English guide](https://github.com/TizenryA/colab-gpu-studio/blob/761f6bb2086ff852e078c37ca8e3e18aee4237d2/README.en.md) are available at the imported commit.

## Current setup

- Models and the ComfyUI environment are configured to persist in **Google Drive**. Colab supplies temporary compute when enabled.
- **Model installation is deferred.** No model weights are included in this repository.
- **Real GPU use is disabled** until a model, CU rate, and spending budget are selected.
- Set up Google Drive and Colab OAuth for your own installation. Store credentials and the account database locally.
- The **Compute (算力)** page shows where outputs and models are stored. **Check balance (查询余额)** reads the selected Colab account's balance, even with real GPU execution disabled. If Google returns only your plan, use the Google Colab link to view your balance.

See [docs/LOCAL_WINDOWS_SETUP.md](docs/LOCAL_WINDOWS_SETUP.md) for configuration and validation details.

## Windows fixes

- Defer the Linux-only `fcntl` import until the remote Colab worker actually uses it.
- Use Windows byte-range locks for local SQLite dispatch, admission, and upload coordination; keep POSIX file locks on Linux.
- Write Unicode-safe launcher logs, initialize the database before starting child processes, and return a failing startup status when a child exits unexpectedly.
- The frontend builds on case-insensitive Windows filesystems. Offline API tests allow Windows asyncio's internal socket pair while keeping external HTTP and socket connections blocked.
- `start.bat` supports both the packaged installation and a prepared source checkout. With no arguments it reopens an existing Studio on port 8788; explicit arguments are forwarded to the launcher. It preserves the launcher's exit status and works from other directories, including paths containing spaces.
- New configurations default to Drive storage and model caching with real GPU use disabled. Generated passwords remain in `.env` and are not printed in launcher logs. Existing configuration is preserved.

## Open the installed app

Use the desktop shortcut or run `%USERPROFILE%\Apps\Colab-GPU-Studio\start.bat`. Once Studio starts, open [the local web UI](http://127.0.0.1:8788/).

If the balance check asks you to reconnect, open **Settings (设置) → Google accounts (Google 账号)** and choose **Reauthorize (重新授权)** or **Authorize (授权)** on the **Colab** row. Sign in to the same Google account, then return to **Compute → Check balance**.

### Estimate a Colab session

On **Compute (算力)**, open **CU calculator (CU 用量计算器)** in the Colab balance card. Enter the hourly CU rate and planned minutes. If Studio has a per-minute `GPU_UNIT_RATE`, the calculator multiplies it by 60 to fill in the hourly rate. Editing the estimate leaves your settings and budgets unchanged.

Choose **Check balance** to use the selected account's reported CU. If Google gives only a plan, or you're offline, enter a balance manually. You can also leave it blank to see just the estimated cost. Switching accounts or leaving Compute clears the inputs.

For example, 90 minutes at 2.5 CU per hour costs an estimated **3.75 CU**. With 5 CU, the calculator shows 1.25 CU left and two hours of total runtime from the starting balance. It flags any shortfall and rounds available time down to whole minutes. Estimates assume a constant rate and exclude Studio budgets and runtime caps. Using the calculator alone makes no Google requests and spends no credits.

### Track Studio usage

On **Compute → Studio usage and budgets (Studio 用量与预算)**, compare estimated compute units (CU) for the last 24 hours and 31 days with the daily and monthly limits. These rolling totals use completed usage records across your Studio accounts and exclude simulated jobs. Active reservations can also affect whether Studio accepts a new job.

Open **Compute** or choose **Refresh (刷新)** to read the latest local usage records. **Check balance** separately queries Google for the selected account. The rolling 31-day window is independent of your Colab subscription renewal date.

| What you see | What it means |
| --- | --- |
| An estimate and a limit | The meters compare recorded estimates with positive limits set by `GPU_DAILY_UNITS` and `GPU_MONTHLY_UNITS`. If you exceed a limit, the number beside the full meter includes the excess. |
| A dash and a missing-rate message | `GPU_UNIT_RATE` is blank. Studio needs a CU-per-minute rate to estimate usage. The default setup leaves this blank and keeps real GPU execution disabled. |
| A refresh warning | The displayed usage may be out of date. Use **Refresh** to try again. |
| No 31-day row | [Check the installed dashboard](#credits-dashboard) for an available update. |

## Update the Windows standalone app

### Credits dashboard

Pulling changes from GitHub leaves the installed Windows app unchanged. From a Git checkout with full history, use Python 3.11+ to check the v0.2.15 package, even while Studio is running.

```powershell
py -3.11 scripts\update_standalone.py --check
```

The quick check inspects the active web files and API code for balance queries, rolling CU estimates, and the CU calculator. **Dashboard update available** identifies missing features. You can still [verify the installed rolling dashboard](#verify-the-installed-dashboard) before adding the calculator.

To apply the update, stop Studio and run the following command with Node.js and npm installed. For a custom installation, add `--install-dir` followed by the same installation path to each command.

```powershell
py -3.11 scripts\update_standalone.py
```

The updater checks the package's original dependency lock and builds the dashboard in a temporary directory. Before replacing existing files, it saves them in `backups/standalone-code-*.zip` and compares the archived contents with the originals. Use the [data backup launcher](#back-up-local-data) separately to save your database and local media.

The updater then runs the [dashboard check](#verify-the-installed-dashboard). If verification fails after files change, it restores the previous files and removes newly installed files. Check the reported recovery status before restarting. After a successful update, open Studio with `start.bat` and go to **Compute (算力)**. The [CU calculator](#estimate-a-colab-session) is in the Colab balance card. Rolling estimates appear under **Studio usage and budgets**.

### Verify the installed dashboard

Run this command from the checkout to repeat the verification at any time. Studio can stay closed. You only need Python 3.11+, the Git history, and the installed package.

```powershell
py -3.11 scripts\update_standalone.py --verify-dashboard
```

The check uses Studio's bundled Python to request the installed page, JavaScript, and stylesheets through an in-process test client. It verifies the 24-hour and 31-day totals before and after adding sample records. It also checks that a blank rate leaves the estimates unavailable and that simulated jobs and other users' records stay out of the totals.

The test uses temporary credentials and an in-memory database. It leaves your settings and data unchanged, blocks external requests, and consumes no Colab credits. A failed check exits with a nonzero status. Running this command alone never applies an update.

### Test the installed CU calculator

This optional check uses Python 3.11+ and Playwright. Skip setup if you have the [source test environment](#local-verification). In a fresh checkout, you can install just the browser tools without building Studio.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-cache-dir "playwright>=1.50"
```

Point `OFFLINE_CHROMIUM` at Chrome or Edge and run the check. Omit the first line if Playwright's Chromium is installed.

```powershell
$env:OFFLINE_CHROMIUM = "$env:ProgramFiles\Google\Chrome\Application\chrome.exe"
.\.venv\Scripts\python.exe scripts\update_standalone.py --verify-calculator
```

Studio can stay closed. The check opens the installed page and its active scripts and styles in an offline browser with a temporary profile. It simulates login and account balances, checks the [90-minute example](#estimate-a-colab-session), and tests zero balances, failed refreshes, account changes, and phone and desktop layouts.

Look for **PASS**. A failed check exits with a nonzero status. The command leaves your settings and data untouched, skips the frontend build, and spends no credits. Run it separately from `--check` and `--verify-dashboard`, which work without Playwright.

### Bundled cryptography and Pillow

For the 64-bit Windows v0.2.15 package, the runtime updater targets **cryptography 50.0.2** and **Pillow 13.1.0.dev0**. It upgrades Pillow 11.3.0 or 13.0.0 using a pinned [upstream Windows build](https://github.com/python-pillow/Pillow/actions/runs/52039858116) with the [ImageMath fix](https://github.com/python-pillow/Pillow/commit/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08). This development build is temporary until a patched stable wheel is available.

To check the installed and target versions, run this command from a Git checkout with history using Python 3.11+ with pip.

```powershell
py -3.11 scripts\update_standalone_runtime.py --check
```

Close Studio before applying the upgrade. The Pillow download requires [GitHub CLI](https://cli.github.com/) signed in to GitHub. Add `--install-dir` followed by the path if you installed Studio elsewhere.

```powershell
py -3.11 scripts\update_standalone_runtime.py
```

If the GitHub artifact expires, you can supply a saved copy of the exact wheel with `--pillow-wheel C:\path\to\pillow-13.1.0.dev0-cp312-cp312-win_amd64.whl`. The updater checks SHA-256 because different nightly builds reuse that filename. It rejects any other build.

The updater stages only the required upgrades. For a Pillow-only update, for example, it checks that cryptography and every other unchanged package have exactly the same files and SHA-256 hashes as before. It also compares the rollback ZIP with the original `runtime/site-packages` file list and hashes. Both checks must pass before it replaces the package directory.

Studio's bundled Python verifies the patched ImageMath extension, tests decryption, and reads and writes JPEG, PNG, WebP, and GIF images. If these tests fail after the swap, the updater restores the previous package directory. Settings, the account database, and user data stay outside the update.

After the update, repeat `--check` to confirm that each installed version matches its target. You can also test the [installed dashboard](#update-the-windows-standalone-app) offline with `py -3.11 scripts\update_standalone.py --verify-dashboard`. Neither check downloads packages or starts a Colab runtime.

The verified `backups/python-site-packages-before-*.zip` contains the previous package directory. To roll back manually, close Studio, move the current `runtime/site-packages` aside, and extract the archive into `runtime/`. The package's original `requirements.lock` identifies its release. Use `--check` for the versions Studio loads.

### Backup tools

Use Python 3.11+ and Git from this checkout to install or update the backup launcher, verification, and recovery commands in the v0.2.15 Windows package. Use `--check` to see which files need updating.

```powershell
py -3.11 scripts\update_standalone.py --backup-tools --check
```

Apply the update with the command below. Pass `--install-dir` followed by the path if you installed Studio elsewhere.

```powershell
py -3.11 scripts\update_standalone.py --backup-tools
```

The updater uses the bundled Python to recover a sample database and media file into a temporary folder before it installs `backup.bat` and `scripts/backup.py`. It preserves your settings and data and saves replaced files in `backups/standalone-code-*.zip` inside the installation.

## Run from source

Requires 64-bit Python 3.11+ on Windows, Node.js/npm, Git, and [uv](https://docs.astral.sh/uv/getting-started/installation/). The setup script installs from `uv.lock` and `web/package-lock.json` and builds the frontend. It discards download caches and keeps `.venv`, `web/node_modules`, and `web/dist` for source development. Docker builds also use `uv.lock`. The standalone package has its own bundled runtime.

Source and Docker builds temporarily use **Pillow 13.1.0.dev0** from the [upstream fix for GHSA-rr9w-vmjp-9cg9](https://github.com/python-pillow/Pillow/commit/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08). The lockfile records the exact commit archive and its SHA-256 checksum. Use the locked setup below until a patched PyPI release replaces this pin. The Windows standalone updater and Termux use their own Pillow packages.

On Windows x64, install Visual Studio Build Tools with C++ and the Windows SDK. With [vcpkg](https://github.com/microsoft/vcpkg) bootstrapped in a short path, build the static libraries once. The setup script uses `VCPKG_ROOT` to find them, so keep it set in your PowerShell session.

```powershell
$env:VCPKG_ROOT = 'C:\vcpkg'  # Adjust to your vcpkg directory.
& "$env:VCPKG_ROOT\vcpkg.exe" install zlib libjpeg-turbo 'libwebp[libwebpmux]' --triplet x64-windows-static-md
```

On Debian or Ubuntu, install `build-essential`, the development headers for your Python version, `libjpeg-dev`, `zlib1g-dev`, and `libwebp-dev`. The Dockerfile handles these dependencies automatically.

Then run the source setup.

```powershell
py -3.11 scripts\setup_source.py
.\.venv\Scripts\python.exe scripts/init_env.py
```

On Linux, run `python3 scripts/setup_source.py` followed by `.venv/bin/python scripts/init_env.py`.

The generated `.env` uses `http://127.0.0.1:8788`, `GPU_STORAGE=drive`, `GPU_MODEL_CACHE=drive`, and `GPU_REAL_ENABLED=0`. The initialization script generates private passwords and encryption keys and refuses to overwrite existing configuration. Read the login password from `STUDIO_PASSWORD` in that file. Then start the local app:

```powershell
.\start.bat
```

Use a free local port if the standalone installation is already running on port 8788. For example, initialize a new checkout with `scripts/init_env.py --site-url http://127.0.0.1:8789`, then run `.\start.bat --port 8789`. If `.env` already exists, edit its `SITE_URL` to match that port. A separate installation also needs its own matching OAuth callback configuration; this repository does not contain the active installation's credentials or database.

Run `setup_source.py` again after pulling dependency changes. Keep the existing `.env` when updating a checkout.

## Back up local data

From a prepared Windows source checkout, run the launcher with the checkout's Python environment.

```powershell
.\backup.bat
```

For a standalone installation, use the [backup tools updater](#backup-tools) to install the launcher. It uses Studio's bundled Python and can be called from any directory.

```powershell
& "$env:USERPROFILE\Apps\Colab-GPU-Studio\backup.bat"
```

The launcher uses the SQLite and data settings from its own folder and saves archives in that folder's `backups` directory by default. Use `--output` to choose a directory outside the local media folders. Relative output paths resolve from the launcher folder.

```powershell
.\backup.bat --output "backup archives"
```

The command checks the database snapshot and reports the archive path and SHA-256 checksum. Keep the archive and its matching `.env` in private storage. The encryption key in `.env` is needed to recover encrypted credentials.

### Verify a saved backup

Replace `example.tgz` with your archive filename. From a prepared source checkout, run the following command.

```powershell
.\backup.bat --verify "backups\example.tgz"
```

For the standalone app, use the installed launcher.

```powershell
& "$env:USERPROFILE\Apps\Colab-GPU-Studio\backup.bat" --verify "backups\example.tgz"
```

Verification checks the compressed archive and tests its SQLite snapshot in a temporary folder. It reports the SHA-256 checksum and the number of archived media files. To compare with a checksum you saved when creating the backup, add `--sha256` followed by that checksum.

### Recover a saved backup

Add `--restore-to` to the verification command to recover the database and local media. Replace `example.tgz` with your archive filename and choose a new recovery folder inside an existing directory. From a prepared source checkout, run the following command.

```powershell
.\backup.bat --verify "backups\example.tgz" --restore-to "backups\recovered"
```

For the standalone app, apply the [backup tools update](#backup-tools) to install recovery, then run its launcher from PowerShell.

```powershell
& "$env:USERPROFILE\Apps\Colab-GPU-Studio\backup.bat" --verify "backups\example.tgz" --restore-to "backups\recovered"
```

Relative paths resolve from the launcher's folder. The recovered folder appears after the archive and SQLite checks pass and contains `studio.db` and the archived media folders. Recovery accepts regular files and directories. Keep the recovered files in private storage with the matching `.env`.

## Local verification

For a quick Windows check, run the setup and launcher tests and the frontend contract check after installing the Python dependencies.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_local_scripts.py -v
npm.cmd --prefix web run test:contract
```

Use `--compute` to verify the Compute page on Windows. It runs the account and launcher tests, builds and tests the frontend, and checks the balance panel, CU calculator, rolling budget meters, and refresh behavior in Chromium with simulated replies.

```powershell
py -3.11 scripts\setup_source.py --test
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe scripts/verify_offline.py --compute
```

If Chrome or Edge is already installed, set `OFFLINE_CHROMIUM` to its executable path and skip `playwright install chromium`.

Run the full offline suite under Linux or WSL. Some artifact tests require POSIX `fcntl`.

```bash
python3 scripts/setup_source.py --test
.venv/bin/python -m playwright install chromium
.venv/bin/python scripts/verify_offline.py
```

Both modes use mock servers and a temporary workspace for server data, test files, and npm logs. The script removes that workspace when it finishes and leaves the frontend build in `web/dist/`. Test results and network audits go to the ignored [offline evidence folder](docs/offline-evidence/README.md). The `verification-run.json` summary identifies which mode passed. Use `npm.cmd --prefix web test` to run the frontend tests separately on Windows.

## Source control

Keep `.env`, Google OAuth JSON, tokens, databases, runtime packages, model weights, logs, and generated outputs out of Git. `.gitignore` and `.dockerignore` cover the local installation artifacts. Only source code, dependency locks, configuration examples, upstream reference material, and sanitized setup documentation are synced.

Configure your GitHub noreply address as Git's `user.email` for this checkout. GitHub's email privacy setting controls the address used for commits and merges in the browser. [GitHub email preferences](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address)

Run the relevant [local checks](#local-verification), review the diff, and clean up temporary files before committing on a topic branch. From the clean checkout, check the outgoing commits before pushing to the public repository.

```powershell
py -3.11 scripts\sync_github.py --check
```

This command verifies the repository and configured Git email, fetches `origin/main`, and checks the author and committer addresses on every outgoing commit, including merge commits. If an address fails the GitHub noreply check, the script reports the commit and role without printing the address. Review any flagged commits before publishing. The check does not push, merge, or scan file contents.

After the check passes, push the tested topic branch and open a pull request into protected `main`. With GitHub CLI signed in, run the sync helper from that same branch. Replace `2` with your pull request number.

```powershell
py -3.11 scripts\sync_github.py 2
```

Before merging, the helper matches the pull request head to the checked-out commit, fetches `origin/main`, and repeats the outgoing email check on that exact commit range. A flagged address stops the merge. Keep using `--check` before pushing because commits on a public topic branch are already visible.

The helper merges with your noreply address and verifies the merge before fast-forwarding local `main`. You can run it again for the same pull request if the local sync is interrupted. GitHub Actions is disabled. Generated validation reports and screenshots are ignored by Git.

After updating `uv.lock`, regenerate `requirements.lock` for the Termux setup.

```powershell
uv export --locked --format requirements-txt --no-dev --no-hashes --no-emit-project --output-file requirements.lock
```

Project instructions in [AGENTS.md](AGENTS.md) carry forward automatic cleanup and task-end sync. Cleanup happens as part of each task; there is no background cleanup schedule.

Upstream provenance is recorded in [UPSTREAM.md](UPSTREAM.md). The upstream **AGPL-3.0** license and notices are preserved in [LICENSE](LICENSE).
