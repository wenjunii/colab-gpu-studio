"""Check outgoing commits or merge a tested pull request and fast-forward local main."""

import argparse
import json
import re
import subprocess

from offline_helpers import ROOT

REPO = "wenjunii/colab-gpu-studio"
MAIN = "refs/heads/main"
ORIGIN_MAIN = "refs/remotes/origin/main"
ORIGIN_URLS = {
    f"https://github.com/{REPO}",
    f"git@github.com:{REPO}",
    f"ssh://git@github.com/{REPO}",
}
NOREPLY = re.compile(r"(?:[0-9]+\+)?[a-z0-9-]+@users\.noreply\.github\.com", re.ASCII)


def output(*command):
    return subprocess.check_output(command, cwd=ROOT, encoding="utf-8", errors="replace").strip()


def git(*args):
    return output("git", *args)


def check_origin():
    for options in ((), ("--push",)):
        urls = git("remote", "get-url", "--all", *options, "origin").splitlines()
        if not urls or any(url.lower().rstrip("/").removesuffix(".git") not in ORIGIN_URLS for url in urls):
            raise ValueError(f"Set origin to the public {REPO} repository before syncing.")


def check_clean():
    if git("status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("Finish local changes before syncing.")


def check_ancestor(commit, message):
    try:
        git("merge-base", "--is-ancestor", commit, ORIGIN_MAIN)
    except subprocess.CalledProcessError as exc:
        if exc.returncode == 1:
            raise ValueError(message) from exc
        raise


def fetch_main():
    git("fetch", "--no-tags", "origin", f"{MAIN}:{ORIGIN_MAIN}")
    check_ancestor(MAIN, "Local main has commits outside origin/main.")


def read_pull(number):
    return json.loads(output("gh", "api", "--hostname", "github.com", f"repos/{REPO}/pulls/{number}"))


def check_checkout():
    check_origin()
    check_clean()
    email = git("config", "--get", "user.email").lower()
    if not NOREPLY.fullmatch(email):
        raise ValueError("Configure your GitHub noreply address as Git user.email.")
    return email


def check_commit_emails(head):
    # Use the original author and committer emails, including those on merge commits.
    history = git("log", "--no-show-signature", "--format=%h%x00%ae%x00%ce", f"{ORIGIN_MAIN}..{head}")
    if not history:
        print("No outgoing commits relative to origin/main.")
        return
    commits = history.lower().splitlines()
    for line in commits:
        commit, author, committer = line.split("\0")
        for role, address in (("author", author), ("committer", committer)):
            if address != "noreply@github.com" and not NOREPLY.fullmatch(address):
                raise ValueError(f"Commit {commit} needs a GitHub noreply address for its {role}.")
    print(f"Verified GitHub noreply for all outgoing commits through {head[:12]} ({len(commits)} total).")


def check_outgoing():
    check_checkout()
    fetch_main()
    check_commit_emails(git("rev-parse", "HEAD"))


def sync(number):
    email = check_checkout()
    pull = read_pull(number)
    if pull["base"]["ref"] != "main":
        raise ValueError("Choose a pull request targeting main.")
    if not pull["merged"]:
        if pull["state"] != "open" or pull["draft"]:
            raise ValueError("Choose an open pull request that is ready for review.")
        head = git("rev-parse", "HEAD")
        if pull["head"]["sha"] != head:
            raise ValueError("The checked-out commit differs from the pull request head.")
        fetch_main()
        check_commit_emails(head)
        output(
            "gh", "pr", "merge", str(number), "--repo", f"github.com/{REPO}", "--merge",
            "--author-email", email, "--match-head-commit", head,
        )
        pull = read_pull(number)
        if not pull["merged"]:
            raise ValueError("GitHub is still processing the merge. Rerun the command after it completes.")

    merge = pull["merge_commit_sha"]
    if not merge or not re.fullmatch(r"[0-9a-f]{40}", merge):
        raise ValueError("GitHub did not return a valid merge commit.")
    fetch_main()
    check_ancestor(merge, "The pull request's merge commit is missing from origin/main.")
    author, committer = git("show", "-s", "--format=%ae%n%ce", merge).lower().splitlines()
    if author != email or committer not in {email, "noreply@github.com"}:
        raise ValueError("The merge commit does not match the expected noreply identity.")
    check_clean()
    git("switch", "main")
    git("merge", "--ff-only", ORIGIN_MAIN)
    print(f"PR #{number} uses GitHub noreply. Local main is at {git('rev-parse', '--short', 'HEAD')}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("pull_request", type=int, nargs="?", help="Tested pull request to merge or finish syncing.")
    mode.add_argument("--check", action="store_true", help="Fetch main and check commit emails without pushing.")
    args = parser.parse_args()
    if args.check:
        check_outgoing()
    elif args.pull_request < 1:
        parser.error("Enter a positive pull request number.")
    else:
        sync(args.pull_request)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"Sync stopped after {exc.cmd[0]} exited with status {exc.returncode}.") from exc
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Sync stopped. {exc}") from exc
