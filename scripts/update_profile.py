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
DEFAULT_ASSETS = (
    Path(__file__).resolve().parent.parent / "assets" / "profile-dark.svg",
    Path(__file__).resolve().parent.parent / "assets" / "profile-light.svg",
)
REQUEST_TIMEOUT_SECONDS = 15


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


def replace_element_text(svg_text: str, element_id: str, value: str) -> str:
    pattern = re.compile(
        rf'(<(?:text|tspan)\b[^>]*\bid="{re.escape(element_id)}"[^>]*>)(.*?)(</(?:text|tspan)>)',
        re.DOTALL,
    )
    if not pattern.search(svg_text):
        raise ValueError(f"Missing SVG element id {element_id!r}")
    return pattern.sub(lambda m: f"{m.group(1)}{value}{m.group(3)}", svg_text, count=1)


def pluralize(count: int, singular: str, plural: str | None = None) -> str:
    return singular if count == 1 else (plural or f"{singular}s")


def update_svg_card(
    svg_text: str,
    gh_stats: GitHubStats,
    hf_stats: HuggingFaceStats | None,
    sync_date: date,
) -> str:
    updated = replace_element_text(svg_text, "gh-repos", str(gh_stats.public_repos))
    updated = replace_element_text(
        updated, "gh-repos-label", f"{pluralize(gh_stats.public_repos, 'repo')} ·"
    )
    updated = replace_element_text(updated, "gh-stars", str(gh_stats.total_stars))
    updated = replace_element_text(updated, "gh-stars-label", pluralize(gh_stats.total_stars, "star"))
    updated = replace_element_text(updated, "synced-at", f"Synced {sync_date.isoformat()} UTC")

    if hf_stats is not None:
        updated = replace_element_text(updated, "hf-models", str(hf_stats.models))
        updated = replace_element_text(
            updated, "hf-models-label", f"{pluralize(hf_stats.models, 'model')} ·"
        )
        updated = replace_element_text(updated, "hf-datasets", str(hf_stats.datasets))
        updated = replace_element_text(
            updated, "hf-datasets-label", f"{pluralize(hf_stats.datasets, 'dataset')} ·"
        )
        updated = replace_element_text(updated, "hf-spaces", str(hf_stats.spaces))
        updated = replace_element_text(updated, "hf-spaces-label", pluralize(hf_stats.spaces, "space"))

    return updated


def update_profile_assets(asset_paths: tuple[Path, ...], dry_run: bool = False) -> bool:
    token = os.environ.get("GITHUB_TOKEN", "").strip() or None
    today_utc = datetime.now(timezone.utc).date()

    gh_stats = fetch_github_stats(GITHUB_USER, token)
    hf_stats = fetch_huggingface_stats(HUGGINGFACE_USER)

    any_changed = False
    for asset_path in asset_paths:
        original = asset_path.read_text(encoding="utf-8")
        updated = update_svg_card(original, gh_stats, hf_stats, today_utc)
        changed = updated != original
        any_changed = any_changed or changed
        if not dry_run and changed:
            asset_path.write_text(updated, encoding="utf-8")
            print(f"updated {asset_path}")

    if dry_run:
        print(
            f"dry-run: changed={any_changed} public_repos={gh_stats.public_repos} "
            f"total_stars={gh_stats.total_stars}"
        )
        if hf_stats is not None:
            print(
                f"dry-run: hf models={hf_stats.models} datasets={hf_stats.datasets} "
                f"spaces={hf_stats.spaces} likes={hf_stats.likes} followers={hf_stats.followers}"
            )
    elif not any_changed:
        print("no changes to profile assets")
    return any_changed


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sync live GitHub and HuggingFace stats into profile SVG cards")
    parser.add_argument("--dry-run", action="store_true", help="Fetch stats and preview outcome without writing files")
    parser.add_argument("--assets", nargs="+", type=Path, default=list(DEFAULT_ASSETS), help="SVG asset paths")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    update_profile_assets(tuple(args.assets), dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
