from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request
from typing import Any


GITHUB_USER = "CoderBhoid"
HUGGINGFACE_USER = "Bhoidy"
DEFAULT_README = Path(__file__).resolve().parent.parent / "README.md"


def fetch_json(url: str, headers: dict[str, str] | None = None) -> Any:
    req_headers = {"User-Agent": f"{GITHUB_USER}-Profile-Updater", **(headers or {})}
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_github_stats(username: str, token: str | None) -> tuple[int, int]:
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    user = fetch_json(f"https://api.github.com/users/{username}", headers=headers)
    stars = 0
    page = 1
    while True:
        batch = fetch_json(
            f"https://api.github.com/users/{username}/repos?per_page=100&page={page}",
            headers=headers,
        )
        stars += sum(int(repo.get("stargazers_count", 0)) for repo in batch)
        if len(batch) < 100:
            break
        page += 1
    return int(user["public_repos"]), stars


def fetch_huggingface_stats(username: str) -> dict[str, int] | None:
    try:
        data = fetch_json(f"https://huggingface.co/api/users/{username}/overview")
        return {
            "models": int(data["numModels"]),
            "datasets": int(data["numDatasets"]),
            "spaces": int(data["numSpaces"]),
        }
    except (urllib.error.URLError, urllib.error.HTTPError, KeyError, ValueError) as exc:
        print(f"warning: HuggingFace API fetch skipped ({exc})", file=sys.stderr)
        return None


def replace_section(content: str, name: str, body: str) -> str:
    start = f"<!--START_SECTION:{name}-->"
    end = f"<!--END_SECTION:{name}-->"
    pattern = re.compile(rf"({re.escape(start)})(.*?)({re.escape(end)})", re.DOTALL)
    if not pattern.search(content):
        raise ValueError(f"Missing section markers for {name!r}")
    return pattern.sub(lambda _: f"{start}\n{body.strip()}\n{end}", content, count=1)


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync live GitHub and HuggingFace stats into README.md")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--readme", type=Path, default=DEFAULT_README)
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN", "").strip() or None
    today_utc = datetime.now(timezone.utc).date().isoformat()
    repos, stars = fetch_github_stats(GITHUB_USER, token)
    hf = fetch_huggingface_stats(HUGGINGFACE_USER)

    if hf is not None:
        line = (
            f"📊 **Live Stats:** `{repos}` GitHub repos · `{stars}` stars · "
            f"`{hf['models']}` HF models · `{hf['datasets']}` dataset · `{hf['spaces']}` spaces "
            f"*(synced {today_utc} UTC)*"
        )
    else:
        line = f"📊 **Live Stats:** `{repos}` GitHub repos · `{stars}` stars *(synced {today_utc} UTC)*"

    original = args.readme.read_text(encoding="utf-8")
    updated = replace_section(original, "stats", line)
    changed = updated != original

    if args.dry_run:
        print(f"dry-run: changed={changed} repos={repos} stars={stars}")
        return 0

    if changed:
        args.readme.write_text(updated, encoding="utf-8")
        print(f"updated {args.readme}")
    else:
        print("no changes to README.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
