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
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_README = REPO_ROOT / "README.md"
DEFAULT_GRAPH_DARK = REPO_ROOT / "assets" / "productivity-dark.svg"
DEFAULT_GRAPH_LIGHT = REPO_ROOT / "assets" / "productivity-light.svg"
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


@dataclass(frozen=True)
class MonthContribution:
    year: int
    month: int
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


def graphql_query(query: str, variables: dict[str, Any], token: str) -> dict[str, Any]:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    return fetch_json(
        "https://api.github.com/graphql",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        data=payload,
    )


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


def fetch_multiyear_contributions(username: str, token: str | None, today_utc: date) -> list[MonthContribution]:
    if not token:
        return [MonthContribution(year=today_utc.year, month=m, count=0) for m in range(1, today_utc.month + 1)]

    years_query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionYears
        }
      }
    }
    """
    resp = graphql_query(years_query, {"login": username}, token)
    years = sorted(
        int(y)
        for y in resp.get("data", {}).get("user", {}).get("contributionsCollection", {}).get("contributionYears", [])
    )
    if not years:
        years = [today_utc.year]

    cal_query = """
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
    monthly: dict[tuple[int, int], int] = {}
    for year in years:
        end_date = today_utc.isoformat() if year == today_utc.year else f"{year}-12-31"
        cal_resp = graphql_query(
            cal_query,
            {
                "login": username,
                "from": f"{year}-01-01T00:00:00Z",
                "to": f"{end_date}T23:59:59Z",
            },
            token,
        )
        max_month = today_utc.month if year == today_utc.year else 12
        for m in range(1, max_month + 1):
            monthly.setdefault((year, m), 0)

        weeks = (
            cal_resp.get("data", {})
            .get("user", {})
            .get("contributionsCollection", {})
            .get("contributionCalendar", {})
            .get("weeks", [])
        )
        for week in weeks:
            for day_entry in week.get("contributionDays", []):
                d = date.fromisoformat(day_entry["date"])
                key = (d.year, d.month)
                if key in monthly:
                    monthly[key] += int(day_entry["contributionCount"])

    # Trim leading zero-only months before first real activity
    sorted_keys = sorted(monthly)
    first_active = next((i for i, k in enumerate(sorted_keys) if monthly[k] > 0), 0)
    return [MonthContribution(year=y, month=m, count=monthly[(y, m)]) for y, m in sorted_keys[first_active:]]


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


def render_productivity_svg(months: list[MonthContribution], dark: bool) -> str:
    w, h = 840, 220
    pad_l, pad_r, pad_t, pad_b = 48, 28, 50, 36
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    bg = "#0D1117" if dark else "#FFFFFF"
    border = "#30363D" if dark else "#D0D7DE"
    grid = "#21262D" if dark else "#EAECEF"
    fg = "#F0F6FC" if dark else "#1F2328"
    muted = "#8B949E" if dark else "#656D76"
    accent = "#FF6B00" if dark else "#EC5E27"
    area_opacity = "0.18" if dark else "0.14"

    total = sum(m.count for m in months)
    peak = max((m.count for m in months), default=1)
    y_max = max(peak, 10)
    start_year = months[0].year if months else date.today().year
    end_year = months[-1].year if months else date.today().year
    span_label = f"{start_year}–{end_year}" if start_year != end_year else f"{start_year}"

    coords: list[tuple[float, float, MonthContribution]] = []
    n = max(len(months) - 1, 1)
    for i, item in enumerate(months):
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

    year_markers = []
    seen_years: set[int] = set()
    for i, (x, _, item) in enumerate(coords):
        if item.year not in seen_years and (item.month == 1 or i == 0):
            seen_years.add(item.year)
            if i > 0:
                year_markers.append(
                    f'  <line x1="{x:.1f}" y1="{pad_t}" x2="{x:.1f}" y2="{pad_t + plot_h}" stroke="{grid}" stroke-width="1" stroke-dasharray="3,3"/>'
                )
            anchor = "start" if i == 0 else "middle"
            year_markers.append(
                f'  <text x="{x:.1f}" y="{h - 11}" text-anchor="{anchor}" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="10.5" fill="{muted}">{item.year}</text>'
            )

    dots = "\n".join(
        f'  <circle cx="{x:.1f}" cy="{y:.1f}" r="2.8" fill="{accent}" stroke="{bg}" stroke-width="1.2"/>'
        for x, y, item in coords
        if item.count > 0
    )

    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Multi-year GitHub progress graph">',
        f'  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10" fill="{bg}" stroke="{border}" stroke-width="1"/>',
        f'  <text x="{pad_l}" y="27" font-family="ui-sans-serif, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif" font-size="13.5" font-weight="600" fill="{fg}">GitHub Progress ({span_label})</text>',
        f'  <text x="{w - pad_r}" y="27" text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="11.5" fill="{muted}">{total} total · peak {peak}/mo</text>',
        *grid_lines,
        *year_markers,
        f'  <polygon points="{area_pts}" fill="{accent}" fill-opacity="{area_opacity}"/>',
        f'  <polyline points="{line_pts}" fill="none" stroke="{accent}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>',
        dots,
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
    months = fetch_multiyear_contributions(GITHUB_USER, token, today_utc)

    original_readme = readme_path.read_text(encoding="utf-8")
    updated_readme = replace_section(original_readme, "stats", render_stats_line(gh_stats, hf_stats, today_utc))

    dark_svg = render_productivity_svg(months, dark=True)
    light_svg = render_productivity_svg(months, dark=False)

    changed = (
        updated_readme != original_readme
        or not graph_dark_path.exists()
        or graph_dark_path.read_text(encoding="utf-8") != dark_svg
        or not graph_light_path.exists()
        or graph_light_path.read_text(encoding="utf-8") != light_svg
    )

    if dry_run:
        total_all = sum(m.count for m in months)
        print(f"dry-run: changed={changed} repos={gh_stats.public_repos} stars={gh_stats.total_stars} months={len(months)} total_contribs={total_all}")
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
    parser = argparse.ArgumentParser(description="Sync live GitHub, HuggingFace, and multi-year progress graph")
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
