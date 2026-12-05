from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys


REPO_ROOT = Path(__file__).resolve().parent.parent
GIT_AUTHOR_NAME = "CoderBhoid"
GIT_AUTHOR_EMAIL = "officialbhoid@gmail.com"


def git(args: list[str]) -> str:
    return subprocess.run(
        ["git", *args], cwd=REPO_ROOT, text=True, capture_output=True, check=True
    ).stdout.strip()


def commit_and_push(message: str, allow_empty: bool = False) -> None:
    cmd = ["-c", f"user.name={GIT_AUTHOR_NAME}", "-c", f"user.email={GIT_AUTHOR_EMAIL}", "commit", "-m", message]
    if allow_empty:
        cmd.append("--allow-empty")
    git(cmd)
    git(["push"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync profile stats and push a pulse commit")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "update_profile.py")], cwd=REPO_ROOT, check=True)
    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    if git(["status", "--porcelain", "--", "README.md"]):
        git(["add", "README.md"])
        commit_and_push(f"chore(pulse): sync profile stats ({today_utc})")
        print("committed and pushed README.md")
    elif args.force:
        commit_and_push(f"chore(pulse): keep green ({today_utc})", allow_empty=True)
        print("committed and pushed forced empty pulse commit")
    else:
        print("no changes to commit")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
