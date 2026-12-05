from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime, timezone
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
REQUEST_TIMEOUT_SECONDS = 15

DAILY_STATUS_LINES = (
    "tuning context windows and agent harnesses",
    "benchmarking compact storage rings in ai-format",
    "wiring browser bridges and tool loops in gemini-bridge",
    "shipping Minecraft server tooling in Kotlin and TypeScript",
    "building deterministic workflows that stay out of the way",
    "profiling prompt latency and local memory layouts",
    "keeping builds clean and commits small",
)


@dataclass(frozen=True)
class GitHubStats:
    public_repos: int
    total_stars: int


@dataclass(frozen=True)
class HuggingFaceStats:
    username: str
    models: int
    datasets: int
    spaces: int
    likes: int
    followers: int


def replace_section(content: str, name: str, body: str) -> str:
    start = f"<!--START_SECTION:{name}-->"
    end = f"<!--END_SECTION:{name}-->"
    pattern = re.compile(rf"({re.escape(start)})(.*?)({re.escape(end)})", re.DOTALL)
    if not pattern.search(content):
        raise ValueError(f"Missing section markers for {name!r}")
    cleaned = body.strip("\n")
    replacement = f"{start}\n{cleaned}\n{end}" if cleaned else f"{start}\n{end}"
    # Callable replacement avoids interpreting backslashes in body as regex backreferences.
    return pattern.sub(lambda _: replacement, content, count=1)


def fetch_json(url: str, headers: dict[str, str] | None = None) -> Any:
    req_headers = {"User-Agent": f"{GITHUB_USER}-Profile-Updater"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_github_stats(username: str, token: str | None) -> GitHubStats:
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    user_data = fetch_json(f"https://api.github.com/users/{username}", headers=headers)
    if not isinstance(user_data, dict):
        raise ValueError("Unexpected GitHub user payload")

    repos: list[dict[str, Any]] = []
    page = 1
    while True:
        url = f"https://api.github.com/users/{username}/repos?per_page=100"
        if page > 1:
            url = f"{url}&page={page}"
        batch = fetch_json(url, headers=headers)
        if not isinstance(batch, list):
            raise ValueError("Unexpected GitHub repos payload")
        repos.extend(item for item in batch if isinstance(item, dict))
        if len(batch) < 100:
            break
        page += 1

    return GitHubStats(
        public_repos=int(user_data["public_repos"]),
        total_stars=sum(int(repo.get("stargazers_count", 0)) for repo in repos),
    )


def fetch_huggingface_stats(username: str) -> HuggingFaceStats | None:
    url = f"https://huggingface.co/api/users/{username}/overview"
    try:
        data = fetch_json(url)
        if not isinstance(data, dict):
            raise ValueError("Unexpected HuggingFace overview payload")
        return HuggingFaceStats(
            username=str(data.get("user") or username),
            models=int(data["numModels"]),
            datasets=int(data["numDatasets"]),
            spaces=int(data["numSpaces"]),
            likes=int(data["numLikes"]),
            followers=int(data["numFollowers"]),
        )
    except (
        urllib.error.URLError,
        urllib.error.HTTPError,
        TimeoutError,
        json.JSONDecodeError,
        KeyError,
        TypeError,
        ValueError,
    ) as exc:
        print(f"warning: HuggingFace API fetch skipped ({exc})", file=sys.stderr)
        return None


def render_hf_section(stats: HuggingFaceStats) -> str:
    payload = json.dumps(
        {
            "user": stats.username,
            "models": stats.models,
            "datasets": stats.datasets,
            "spaces": stats.spaces,
            "likes": stats.likes,
            "followers": stats.followers,
        },
        indent=2,
    )
    return (
        f"Profile: [huggingface.co/{stats.username}](https://huggingface.co/{stats.username})\n\n"
        f"```json\n{payload}\n```"
    )


def render_pulse_section(stats: GitHubStats, sync_date: date) -> str:
    day_index = sync_date.toordinal() % len(DAILY_STATUS_LINES)
    status_line = DAILY_STATUS_LINES[day_index]
    return (
        "```text\n"
        f"last_sync_utc : {sync_date.isoformat()}\n"
        f"public_repos  : {stats.public_repos}\n"
        f"total_stars   : {stats.total_stars}\n"
        f"status        : {status_line}\n"
        "```"
    )


def update_readme(readme_path: Path, dry_run: bool = False) -> bool:
    original = readme_path.read_text(encoding="utf-8")
    token = os.environ.get("GITHUB_TOKEN", "").strip() or None
    today_utc = datetime.now(timezone.utc).date()

    gh_stats = fetch_github_stats(GITHUB_USER, token)
    updated = replace_section(original, "pulse", render_pulse_section(gh_stats, today_utc))

    hf_stats = fetch_huggingface_stats(HUGGINGFACE_USER)
    if hf_stats is not None:
        updated = replace_section(updated, "hf", render_hf_section(hf_stats))

    changed = updated != original
    if dry_run:
        print(f"dry-run: changed={changed} public_repos={gh_stats.public_repos} total_stars={gh_stats.total_stars}")
        if hf_stats is not None:
            print(
                f"dry-run: hf models={hf_stats.models} datasets={hf_stats.datasets} "
                f"spaces={hf_stats.spaces} likes={hf_stats.likes} followers={hf_stats.followers}"
            )
        return changed

    if changed:
        readme_path.write_text(updated, encoding="utf-8")
        print(f"updated {readme_path}")
    else:
        print("no changes to README.md")
    return changed


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sync live GitHub and HuggingFace stats into README.md")
    parser.add_argument("--dry-run", action="store_true", help="Fetch stats and preview outcome without writing README.md")
    parser.add_argument("--readme", type=Path, default=DEFAULT_README, help="Path to README.md")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    update_readme(args.readme, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
