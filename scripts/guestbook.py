from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import html
import os
from pathlib import Path
import re
import sys

try:
    from update_profile import replace_section
except ImportError:
    from scripts.update_profile import replace_section


DEFAULT_README = Path(__file__).resolve().parent.parent / "README.md"
MAX_ENTRIES = 10
MAX_MESSAGE_LENGTH = 140
GUESTBOOK_SECTION_RE = re.compile(
    r"<!--START_SECTION:guestbook-->(.*?)<!--END_SECTION:guestbook-->",
    re.DOTALL,
)
ENTRY_LINE_RE = re.compile(r"^\[\d{4}-\d{2}-\d{2}\]\s+@[^:\s]+:\s+.+$")


def sanitize_text(raw: str, max_length: int) -> str:
    without_comments = re.sub(r"<!--.*?-->", " ", raw, flags=re.DOTALL)
    collapsed = " ".join(without_comments.replace("`", "").split())
    escaped = html.escape(collapsed, quote=True)
    if len(escaped) <= max_length:
        return escaped
    cut = escaped[: max_length - 3]
    amp = cut.rfind("&")
    if amp != -1 and ";" not in cut[amp:]:
        cut = cut[:amp]
    return cut.rstrip() + "..."


def sanitize_author(raw: str) -> str:
    compact = re.sub(r"[:\s]+", "", raw.strip().lstrip("@"))
    cleaned = sanitize_text(compact, 39)
    if not cleaned:
        raise ValueError("GUESTBOOK_AUTHOR is empty")
    return cleaned


def sanitize_message(raw: str) -> str:
    cleaned = sanitize_text(raw, MAX_MESSAGE_LENGTH)
    if not cleaned:
        raise ValueError("GUESTBOOK_BODY is empty")
    return cleaned


def extract_entries(content: str) -> list[str]:
    match = GUESTBOOK_SECTION_RE.search(content)
    if not match:
        raise ValueError("Missing section markers for 'guestbook'")
    return [
        line.strip()
        for line in match.group(1).splitlines()
        if ENTRY_LINE_RE.match(line.strip())
    ]


def render_guestbook(entries: list[str]) -> str:
    joined = "\n".join(entries[:MAX_ENTRIES])
    return f"<pre>\n{joined}\n</pre>"


def prepend_entry(
    readme_path: Path,
    author: str,
    body: str,
    entry_date: date | None = None,
) -> bool:
    clean_author = sanitize_author(author)
    clean_body = sanitize_message(body)
    day = entry_date or datetime.now(timezone.utc).date()
    entry = f"[{day.isoformat()}] @{clean_author}: {clean_body}"

    original = readme_path.read_text(encoding="utf-8")
    existing = extract_entries(original)
    if existing and existing[0] == entry:
        return False

    updated_entries = [entry, *existing][:MAX_ENTRIES]
    updated = replace_section(original, "guestbook", render_guestbook(updated_entries))
    if updated == original:
        return False

    readme_path.write_text(updated, encoding="utf-8")
    return True


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prepend a sanitized guestbook entry to README.md")
    parser.add_argument("--readme", type=Path, default=DEFAULT_README, help="Path to README.md")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    author = os.environ.get("GUESTBOOK_AUTHOR", "")
    body = os.environ.get("GUESTBOOK_BODY", "")
    try:
        changed = prepend_entry(args.readme, author, body)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print("guestbook updated" if changed else "guestbook unchanged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
