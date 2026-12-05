from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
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
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_README = REPO_ROOT / "README.md"
DEFAULT_GRAPH_DARK = REPO_ROOT / "assets" / "productivity-dark.svg"
DEFAULT_GRAPH_LIGHT = REPO_ROOT / "assets" / "productivity-light.svg"
REQUEST_TIMEOUT_SECONDS = 15
GRAPH_DAYS = 30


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


@dataclass(frozen=True)
class DayContribution:
    day: date
    count: int


def replace_section(content: str, name: str, body: str) -> str:
    start = f"<!--START_SECTION:{name}-->"
    end = f"<!--END_SECTION:{name}-->"
    pattern = re.compile(rf"({re.escape(start)})(.*?)({re.escape(end)})", re.DOTALL)
    if not pattern.search(content):
        raise ValueError(f"Missing section markers for {name!r}")
    cleaned = body.strip("\n")
    replacement = f"{start}\n{cleaned}\n{end}" if cleaned else f"{start}\n{end}"
    return pattern.sub(lambda _: replacement, content, count=1)


def fetch_json(url: str, headers: dict[str, str] | None = None, data: bytes | None = None) -> Any:
    req_headers = {"User-Agent": f"{GITHUB_USER}-Profile-Updater"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, data=data)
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


def fetch_contributions_30d(username: str, token: str | None, today_utc: date) -> list[DayContribution]:
    start_day = today_utc - timedelta(days=GRAPH_DAYS - 1)
    counts: dict[date, int] = {start_day + timedelta(days=i): 0 for i in range(GRAPH_DAYS)}

    if token:
        query = """
        query($login: String!, $from: DateTime!, $to: DateTime!) {
          user(login: $login) {
            contributionsCollection(from: $from, to: $to) {
              contributionCalendar {
                weeks {
                  contributionDays {
                    date
                    contributionCount
                  }
                }
              }
            }
          }
        }
        """
        payload = json.dumps({
            "query": query,
            "variables": {
                "login": username,
                "from": f"{start_day.isoformat()}T00:00:00Z",
                "to": f"{today_utc.isoformat()}T23:59:59Z",
            },
        }).encode("utf-8")
        try:
            resp = fetch_json(
                "https://api.github.com/graphql",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                data=payload,
            )
            weeks = (
                resp.get("data", {})
                .get("user", {})
                .get("contributionsCollection", {})
                .get("contributionCalendar", {})
                .get("weeks", [])
            )
            for week in weeks:
                for day_entry in week.get("contributionDays", []):
                    d = date.fromisoformat(day_entry["date"])
                    if d in counts:
                        counts[d] = int(day_entry["contributionCount"])
            return [DayContribution(day=d, count=counts[d]) for d in sorted(counts)]
        except (urllib.error.URLError, urllib.error.HTTPError, KeyError, ValueError, TypeError) as exc:
            print(f"warning: GraphQL contributions fallback ({exc})", file=sys.stderr)

    # Fallback: count public events when token is absent
    try:
        events = fetch_json(f"https://api.github.com/users/{username}/events/public?per_page=100")
        if isinstance(events, list):
            for ev in events:
                created = ev.get("created_at", "")
                if len(created) >= 10:
                    d = date.fromisoformat(created[:10])
                    if d in counts:
                        counts[d] += 1
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as exc:
        print(f"warning: public events fetch failed ({exc})", file=sys.stderr)

    return [DayContribution(day=d, count=counts[d]) for d in sorted(counts)]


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


def render_productivity_svg(days: list[DayContribution], dark: bool) -> str:
    w, h = 840, 200
    pad_l, pad_r, pad_t, pad_b = 44, 28, 48, 34
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    bg = "#0D1117" if dark else "#FFFFFF"
    border = "#30363D" if dark else "#D0D7DE"
    grid = "#21262D" if dark else "#EAECEF"
    fg = "#F0F6FC" if dark else "#1F2328"
    muted = "#8B949E" if dark else "#656D76"
    accent = "#FF6B00" if dark else "#EC5E27"
    area_opacity = "0.18" if dark else "0.14"

    total = sum(d.count for d in days)
    peak = max((d.count for d in days), default=1)
    y_max = max(peak, 4)

    coords: list[tuple[float, float, DayContribution]] = []
    n = max(len(days) - 1, 1)
    for i, item in enumerate(days):
        x = pad_l + (plot_w * i / n)
        y = pad_t + plot_h - (plot_h * item.count / y_max)
        coords.append((x, y, item))

    line_pts = " ".join(f"{x:.1f},{y:.1f}" for x, y, _ in coords)
    area_pts = f"{pad_l:.1f},{pad_t + plot_h:.1f} {line_pts} {pad_l + plot_w:.1f},{pad_t + plot_h:.1f}"

    grid_lines = []
    for step in range(3):
        gy = pad_t + plot_h * step / 2
        val = int(round(y_max * (2 - step) / 2))
        grid_lines.append(
            f'  <line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="{grid}" stroke-width="1"/>'
        )
        grid_lines.append(
            f'  <text x="{pad_l - 8}" y="{gy + 4:.1f}" text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="10" fill="{muted}">{val}</text>'
        )

    dots = "\n".join(
        f'  <circle cx="{x:.1f}" cy="{y:.1f}" r="2.8" fill="{accent}" stroke="{bg}" stroke-width="1.2"/>'
        for x, y, item in coords
        if item.count > 0
    )

    x_labels = []
    for idx in (0, len(coords) // 2, len(coords) - 1):
        if 0 <= idx < len(coords):
            x, _, item = coords[idx]
            anchor = "start" if idx == 0 else ("end" if idx == len(coords) - 1 else "middle")
            x_labels.append(
                f'  <text x="{x:.1f}" y="{h - 10}" text-anchor="{anchor}" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="10" fill="{muted}">{item.day.strftime("%b %d")}</text>'
            )

    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="30-day GitHub productivity graph">',
        f'  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10" fill="{bg}" stroke="{border}" stroke-width="1"/>',
        f'  <text x="{pad_l}" y="26" font-family="ui-sans-serif, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif" font-size="13" font-weight="600" fill="{fg}">30-Day Contribution Activity</text>',
        f'  <text x="{w - pad_r}" y="26" text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="11.5" fill="{muted}">{total} contributions · peak {peak}/day</text>',
        *grid_lines,
        f'  <polygon points="{area_pts}" fill="{accent}" fill-opacity="{area_opacity}"/>',
        f'  <polyline points="{line_pts}" fill="none" stroke="{accent}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>',
        dots,
        *x_labels,
        '</svg>',
    ])


def render_stats_line(gh: GitHubStats, hf: HuggingFaceStats | None, sync_date: date) -> str:
    if hf is not None:
        return (
            f"📊 **Live Stats:** `{gh.public_repos}` GitHub repos · `{gh.total_stars}` stars · "
            f"`{hf.models}` HF models · `{hf.datasets}` dataset · `{hf.spaces}` spaces "
            f"*(synced {sync_date.isoformat()} UTC)*"
        )
    return (
        f"📊 **Live Stats:** `{gh.public_repos}` GitHub repos · `{gh.total_stars}` stars "
        f"*(synced {sync_date.isoformat()} UTC)*"
    )


def update_all(
    readme_path: Path,
    graph_dark_path: Path,
    graph_light_path: Path,
    dry_run: bool = False,
) -> bool:
    token = os.environ.get("GITHUB_TOKEN", "").strip() or None
    today_utc = datetime.now(timezone.utc).date()

    gh_stats = fetch_github_stats(GITHUB_USER, token)
    hf_stats = fetch_huggingface_stats(HUGGINGFACE_USER)
    contributions = fetch_contributions_30d(GITHUB_USER, token, today_utc)

    original_readme = readme_path.read_text(encoding="utf-8")
    updated_readme = replace_section(original_readme, "stats", render_stats_line(gh_stats, hf_stats, today_utc))

    dark_svg = render_productivity_svg(contributions, dark=True)
    light_svg = render_productivity_svg(contributions, dark=False)

    changed = (
        updated_readme != original_readme
        or not graph_dark_path.exists()
        or graph_dark_path.read_text(encoding="utf-8") != dark_svg
        or not graph_light_path.exists()
        or graph_light_path.read_text(encoding="utf-8") != light_svg
    )

    if dry_run:
        total_30d = sum(d.count for d in contributions)
        print(f"dry-run: changed={changed} repos={gh_stats.public_repos} stars={gh_stats.total_stars} 30d_contribs={total_30d}")
        return changed

    if updated_readme != original_readme:
        readme_path.write_text(updated_readme, encoding="utf-8")
        print(f"updated {readme_path}")
    graph_dark_path.parent.mkdir(parents=True, exist_ok=True)
    if not graph_dark_path.exists() or graph_dark_path.read_text(encoding="utf-8") != dark_svg:
        graph_dark_path.write_text(dark_svg, encoding="utf-8")
        print(f"updated {graph_dark_path}")
    if not graph_light_path.exists() or graph_light_path.read_text(encoding="utf-8") != light_svg:
        graph_light_path.write_text(light_svg, encoding="utf-8")
        print(f"updated {graph_light_path}")
    if not changed:
        print("no changes to profile")
    return changed


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sync live GitHub, HuggingFace, and 30-day productivity graph")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--readme", type=Path, default=DEFAULT_README)
    parser.add_argument("--graph-dark", type=Path, default=DEFAULT_GRAPH_DARK)
    parser.add_argument("--graph-light", type=Path, default=DEFAULT_GRAPH_LIGHT)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    update_all(args.readme, args.graph_dark, args.graph_light, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
