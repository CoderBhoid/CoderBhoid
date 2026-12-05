from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from update_profile import DEFAULT_README, replace_section


OPTIONS = [
    ("ai-agents", "🚀 AI Agents & Tooling       "),
    ("rust-systems", "🦀 Rust & Local-First Systems"),
    ("minecraft-mods", "🎮 Minecraft & Game Mods     "),
    ("astro-math", "🔭 Astrophysics & Math       "),
]


def parse_votes(section_text: str) -> dict[str, int]:
    counts = {key: 0 for key, _ in OPTIONS}
    for key, label in OPTIONS:
        prefix = label.strip()
        m = re.search(rf"{re.escape(prefix)}.*?\((\d+)\)", section_text)
        if m:
            counts[key] = int(m.group(1))
    return counts


def render_poll(counts: dict[str, int]) -> str:
    total = sum(counts.values())
    lines = ["```text"]
    for key, label in OPTIONS:
        c = counts.get(key, 0)
        pct = int(round((c / total) * 100)) if total > 0 else 0
        filled = int(round((pct / 100) * 20))
        bar = "█" * filled + "░" * (20 - filled)
        lines.append(f"{label} {bar} {pct:3d}% ({c})")
    lines.append("```")
    return "\n".join(lines)


def record_vote(readme_path: Path, vote_key: str) -> bool:
    valid_keys = {key for key, _ in OPTIONS}
    normalized = vote_key.strip().lower()
    if normalized not in valid_keys:
        raise ValueError(f"Unknown vote option {vote_key!r}")

    original = readme_path.read_text(encoding="utf-8")
    m = re.search(r"<!--START_SECTION:poll-->(.*?)<!--END_SECTION:poll-->", original, re.DOTALL)
    if not m:
        raise ValueError("Missing poll section markers")

    counts = parse_votes(m.group(1))
    counts[normalized] += 1
    updated = replace_section(original, "poll", render_poll(counts))
    if updated != original:
        readme_path.write_text(updated, encoding="utf-8")
        return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Record an issue-ops poll vote in README.md")
    parser.add_argument("--readme", type=Path, default=DEFAULT_README)
    args = parser.parse_args()

    title = os.environ.get("POLL_TITLE", "")
    m = re.match(r"^\s*vote:\s*([a-z0-9-]+)", title, re.IGNORECASE)
    if not m:
        print(f"Skipping non-vote title: {title!r}")
        return 0

    changed = record_vote(args.readme, m.group(1))
    print(f"recorded vote={m.group(1)} changed={changed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
