from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys


REPO_ROOT = Path(__file__).resolve().parent.parent
UPDATE_SCRIPT = Path(__file__).resolve().parent / "update_profile.py"
GIT_AUTHOR_NAME = "CoderBhoid"
GIT_AUTHOR_EMAIL = "officialbhoid@gmail.com"


def run_cmd(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, check=True)


def run_git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return run_cmd(["git", *args], cwd=cwd)


def commit_and_push(cwd: Path, message: str, allow_empty: bool = False) -> None:
    commit_cmd = [
        "-c",
        f"user.name={GIT_AUTHOR_NAME}",
        "-c",
        f"user.email={GIT_AUTHOR_EMAIL}",
        "commit",
        "-m",
        message,
    ]
    if allow_empty:
        commit_cmd.append("--allow-empty")
    run_git(commit_cmd, cwd=cwd)
    run_git(["push"], cwd=cwd)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sync profile stats and push a pulse commit")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Create and push an empty pulse commit even if README.md has no changes",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        update_proc = run_cmd([sys.executable, str(UPDATE_SCRIPT)], cwd=REPO_ROOT)
        if update_proc.stdout.strip():
            print(update_proc.stdout.strip())

        status = run_git(["status", "--porcelain"], cwd=REPO_ROOT).stdout.strip()
        today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        if status:
            profile_status = run_git(["status", "--porcelain", "--", "README.md", "assets/"], cwd=REPO_ROOT).stdout.strip()
            if profile_status:
                run_git(["add", "README.md", "assets/"], cwd=REPO_ROOT)
                commit_and_push(REPO_ROOT, f"chore(pulse): sync profile stats ({today_utc})")
                print("committed and pushed profile pulse update")
                return 0
            if not args.force:
                print("profile unchanged; skipping commit with uncommitted other files present")
                return 0

        if args.force:
            commit_and_push(REPO_ROOT, f"chore(pulse): keep green ({today_utc})", allow_empty=True)
            print("committed and pushed forced empty pulse commit")
            return 0

        print("no changes to commit")
        return 0
    except subprocess.CalledProcessError as exc:
        if exc.stderr:
            print(exc.stderr.strip(), file=sys.stderr)
        elif exc.stdout:
            print(exc.stdout.strip(), file=sys.stderr)
        return exc.returncode or 1


if __name__ == "__main__":
    raise SystemExit(main())
