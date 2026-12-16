"""Report new red-label opponents from the ChocolateClash clan list."""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bs4 import BeautifulSoup, NavigableString  # noqa: E402
from dotenv import load_dotenv  # noqa: E402
import requests  # noqa: E402

from utils.fwa_blacklist import add_scanned_blacklisted  # noqa: E402
from utils.fwa_points_parser import sanitize_tag  # noqa: E402
from utils.mongo import MongoClient  # noqa: E402

PAGE_URL = "https://cc.fwafarm.com/cc_n/clanlist.php"
BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}
SHORT_LABELS = {
    "BL FWA": "FWA Blacklisted",
    "BL CL": "Cross-League Blacklisted",
    "BL OLCN": "OL China Blacklisted",
    "BL GFL": "GFL Blacklisted",
    "BL 1945": "1945 Blacklisted",
    "BL BZLM": "BZLM Blacklisted",
}
LONG_LABELS = set(SHORT_LABELS.values()) | {"Blacklisted"}
RED_COLORS = {"red", "#f00", "#ff0000", "rgb(255,0,0)"}


@dataclass
class ParseResult:
    page_rows: int = 0
    red_opponents: int = 0
    rows: list[dict] = field(default_factory=list)
    unmapped: Counter = field(default_factory=Counter)
    failures: list[str] = field(default_factory=list)


def _tag(link) -> str:
    url = urlsplit(link.get("href", ""))
    if url.path.rsplit("/", 1)[-1] != "clan.php":
        return ""
    values = parse_qs(url.query).get("tag", [])
    if len(values) != 1 or not re.fullmatch(r"#?[A-Za-z0-9]+", values[0]):
        return ""
    return sanitize_tag(values[0])


def _red(node) -> bool:
    colors = [node.get("color", "")]
    for rule in node.get("style", "").split(";"):
        name, separator, value = rule.partition(":")
        if separator and name.strip().lower() == "color":
            colors.append(value)
    return any(re.sub(r"\s+", "", color).lower() in RED_COLORS for color in colors)


def _opponent_label(link) -> str | None:
    """Read the immediately following red opponent annotation, optionally bracketed."""
    characters = []
    depth = 0
    started = False
    direct = False
    for sibling in link.next_siblings:
        if not isinstance(sibling, NavigableString) and sibling.name in {"a", "br", "hr"}:
            return None
        nodes = [sibling] if isinstance(sibling, NavigableString) else sibling.descendants
        for node in nodes:
            if not isinstance(node, NavigableString):
                continue
            red = False
            for parent in node.parents:
                if parent is link.parent:
                    break
                red = red or _red(parent)
            for character in str(node):
                if not started:
                    if character.isspace():
                        continue
                    if character != "(":
                        if not red:
                            return None
                        direct = True
                        started = True
                        characters.append((character, red))
                        continue
                    started = True
                    depth = 1
                    continue
                if not direct and character == "(":
                    depth += 1
                elif not direct and character == ")":
                    depth -= 1
                    if depth == 0:
                        text = "".join(char for char, _ in characters)
                        if any(not color and not char.isspace() for char, color in characters):
                            return None
                        return " ".join(text.split()) or None
                characters.append((character, red))
        if direct:
            if any(not color and not char.isspace() for char, color in characters):
                return None
            return " ".join("".join(char for char, _ in characters).split()) or None
    return None


def parse_html(text: str) -> ParseResult:
    result = ParseResult()
    opponents = {}
    blocked_tags = set()
    for row in BeautifulSoup(text, "html.parser").find_all("tr"):
        cells = row.find_all("td", recursive=False)
        if not cells:
            continue
        if not any(_tag(link) for link in cells[0].find_all("a", href=True)):
            result.failures.append("Unrecognized clan row")
            continue
        result.page_rows += 1
        if len(cells) < 3:
            result.failures.append(f"Row {result.page_rows}: missing opponent cell")
            continue
        cell = cells[2]
        links = [link for link in cell.find_all("a", href=True) if _tag(link)]
        if len(links) != 1:
            if cell.find(_red):
                result.failures.append(f"Row {result.page_rows}: ambiguous red-label opponent")
            continue
        label = _opponent_label(links[0])
        if label is None:
            continue
        result.red_opponents += 1
        tag = _tag(links[0])
        name = links[0].get_text(" ", strip=True)
        if not name:
            result.failures.append(f"Row {result.page_rows}: opponent name missing")
            continue
        classification = SHORT_LABELS.get(label, label)
        if label not in SHORT_LABELS and label not in LONG_LABELS:
            result.unmapped[label] += 1
        opponent = {"tag": tag, "name": name, "classification": classification}
        if tag in opponents and opponents[tag]["classification"] != classification:
            blocked_tags.add(tag)
            result.failures.append(f"Row {result.page_rows}: conflicting labels for #{tag}")
        opponents.setdefault(tag, opponent)
    result.rows = [opponents[tag] for tag in sorted(opponents) if tag not in blocked_tags]
    return result


def fetch_html() -> str:
    for attempt in range(2):
        try:
            response = requests.get(PAGE_URL, headers=BROWSER_HEADERS, timeout=30, allow_redirects=False)
        except requests.Timeout:
            if attempt == 0:
                continue
            raise
        if 500 <= response.status_code < 600 and attempt == 0:
            continue
        if 300 <= response.status_code < 400:
            raise requests.HTTPError("Clan list redirected to another page")
        response.raise_for_status()
        return response.text
    raise RuntimeError("Clan list fetch failed")


class ScanApplyError(RuntimeError):
    def __init__(self, report: dict, confirmed_tags: list[str], failed_tag: str, not_attempted: list[str]):
        super().__init__(f"Apply stopped after {report['inserted']} confirmed inserts")
        self.report = report
        self.confirmed_tags = confirmed_tags
        self.failed_tag = failed_tag
        self.not_attempted = not_attempted


async def scan_rows(mongo, rows: list[dict], *, apply: bool, retrieved_at: str) -> dict:
    for row in rows:
        if (
            not all(isinstance(row.get(key), str) and row[key].strip() for key in ("tag", "name", "classification"))
            or sanitize_tag(row["tag"]) != row["tag"]
        ):
            raise ValueError("Invalid scan candidate; nothing was written")
    tags = [row["tag"] for row in rows]
    if len(tags) != len(set(tags)):
        raise ValueError("Duplicate scan candidate; nothing was written")
    documents = await mongo.fwa_blacklist.find(
        {"_id": {"$in": tags}}, {"_id": 1}
    ).to_list(length=None)
    existing = {document["_id"] for document in documents}
    new = [row for row in rows if row["tag"] not in existing]
    report = {"existing": len(rows) - len(new), "new": new, "inserted": 0}
    confirmed_tags = []
    if apply:
        for index, row in enumerate(new):
            try:
                created = await add_scanned_blacklisted(
                    mongo, row["tag"], row["name"], row["classification"], PAGE_URL, retrieved_at,
                )
            except Exception as exc:
                raise ScanApplyError(
                    report, confirmed_tags, row["tag"], [item["tag"] for item in new[index + 1:]],
                ) from exc
            report["inserted"] += int(created)
            if created:
                confirmed_tags.append(row["tag"])
    return report


async def _run(uri: str, parsed: ParseResult, *, apply: bool, retrieved_at: str) -> dict:
    mongo = MongoClient(uri)
    try:
        return await scan_rows(mongo, parsed.rows, apply=apply, retrieved_at=retrieved_at)
    finally:
        await mongo.close()


def print_report(parsed: ParseResult, scan: dict, *, apply: bool) -> None:
    print("APPLY" if apply else "DRY RUN")
    print(f"page rows parsed: {parsed.page_rows}")
    print(f"red-label opponents: {parsed.red_opponents}")
    print(f"distinct opponents: {len(parsed.rows)}")
    print(f"already in blacklist: {scan['existing']}")
    print(f"NEW: {len(scan['new'])}")
    for row in scan["new"]:
        print(f"  {row['name']} | #{row['tag']} | {row['classification']}")
    print(f"unmapped labels: {sum(parsed.unmapped.values())}")
    for label, count in sorted(parsed.unmapped.items()):
        print(f"  {label}: {count}")
    print(f"parse failures: {len(parsed.failures)}")
    for failure in parsed.failures:
        print(f"  {failure}")
    if apply:
        print(f"inserted: {scan['inserted']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-html", type=Path, help="read a saved page instead of fetching")
    parser.add_argument("--save-html", type=Path, help="save the fetched or supplied HTML")
    parser.add_argument("--apply", action="store_true", help="insert only new opponents")
    args = parser.parse_args(argv)
    try:
        text = args.from_html.read_text(encoding="utf-8") if args.from_html else fetch_html()
        if args.save_html:
            args.save_html.write_text(text, encoding="utf-8")
    except (OSError, UnicodeError, requests.RequestException) as exc:
        print(f"Cannot read clan list: {exc}")
        return 2
    parsed = parse_html(text)
    if not parsed.page_rows or (args.apply and parsed.failures):
        print(f"Cannot apply clan list: {parsed.page_rows} rows, {len(parsed.failures)} parse failures")
        return 2
    load_dotenv()
    uri = os.getenv("MONGODB_URI", "")
    if not uri:
        print("MONGODB_URI is not set")
        return 2
    try:
        scan = asyncio.run(_run(uri, parsed, apply=args.apply, retrieved_at=datetime.now(timezone.utc).isoformat()))
    except ScanApplyError as exc:
        print_report(parsed, exc.report, apply=True)
        print(str(exc))
        print("Confirmed inserts: " + (", ".join("#" + tag for tag in exc.confirmed_tags) or "none"))
        print(f"Failed attempt: #{exc.failed_tag}; write outcome unconfirmed")
        print("Not attempted: " + (", ".join("#" + tag for tag in exc.not_attempted) or "none"))
        print("A lost acknowledgment may follow a complete insert. Rerun the saved page to skip entries already present.")
        return 2
    except Exception as exc:
        print(f"Clan list scan failed: {exc}")
        return 2
    print_report(parsed, scan, apply=args.apply)
    return 0


if __name__ == "__main__":
    sys.exit(main())
