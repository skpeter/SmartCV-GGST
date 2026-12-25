"""Add newly released characters to ggst.py, based on the game's Steam news.

  (no options)  open a PR for released characters missing from ggst.py
  --dry-run     only print what would be added

Every run rescans the whole feed, so there is no "last seen post" to keep track of.
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import unicodedata
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import new_content_pr

APP_ID = 1384160
NEWS_URL = (
    "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
    f"?appid={APP_ID}&count=1000&maxlength=0&feeds=steam_community_announcements"
)
ROSTER = Path(__file__).resolve().parents[2] / "ggst.py"
BRANCH_PREFIX = "new-characters/"

TITLE_PATTERNS = [
    # GGST Season5 DLC Character #3 "Ragna the Bloodedge" Available Now!
    r'character\s*(?:#\d+\s*)?["“](?P<name>[^"“”]+)["”].*\b(?:available now|now available)\b',
    # Venom joins the roster today(3/24)!
    r"^(?P<name>.+?) joins the roster\b",
    # New Character, Baiken, available NOW! (Jan 28th, 2022)
    r"new character,\s*(?P<name>[^,]+),\s*(?:is )?(?:available|ready to rock)\b",
]
# Testament, the 5th DLC character, is now available on Steam!
BODY_PATTERN = r"^(?P<name>[^\n,]+), the \d+(?:st|nd|rd|th) DLC character, is (?:now available|ready to rock)\b"
LOOKS_LIKE_A_CHARACTER_POST = r"\b(?:new|dlc|playable)\b.*\bcharacter\b|\bjoins the\b"
VALID_NAME = re.compile(r"[\w .,'’#?!&-]{1,40}")


def words(name):
    """'A.B.A.' -> {'aba'}, 'Jack-O'' -> {'jack', 'o'}"""
    plain = unicodedata.normalize("NFKD", name).casefold()
    plain = re.sub(r"[^\w\s-]|[\u0300-\u036f]", "", plain)
    return set(re.split(r"[\s_-]+", plain)) - {""}


def is_known(name, roster):
    """News posts often shorten names: 'Lucy' is covered by 'Lucy Kushinada'."""
    return any(words(name) <= words(known) for known in roster)


def released_character(post):
    title = post["title"].strip()
    for pattern in TITLE_PATTERNS:
        if match := re.search(pattern, title, re.IGNORECASE):
            break
    else:
        body = re.sub(r"\[[^\]]*\]", "", post["contents"])
        match = re.search(BODY_PATTERN, body, re.IGNORECASE | re.MULTILINE)
    if not match:
        return None
    name = match["name"].strip()
    return name if VALID_NAME.fullmatch(name) and words(name) else None


def find_missing(posts, roster):
    """[(name, post)] for released characters absent from the roster, oldest first."""
    found = []
    for post in sorted(posts, key=lambda p: p["date"]):
        name = released_character(post)
        if name and not is_known(name, [*roster, *(n for n, _ in found)]):
            found.append((name, post))
    return found


def unrecognised_posts(posts, now):
    """Recent posts that seem to be about a character but match no release wording."""
    recent = (now - timedelta(days=7)).timestamp()
    return [p for p in posts if p["date"] >= recent and not released_character(p)
            and re.search(LOOKS_LIKE_A_CHARACTER_POST, p["title"], re.IGNORECASE)]


def read_roster(source):
    return ast.literal_eval(source.split("=", 1)[1].strip())


def add_to_roster(source, names):
    roster = read_roster(source)
    body = source.rstrip().removesuffix("]").rstrip().rstrip(",")
    result = body + "".join(f",\n  {json.dumps(n, ensure_ascii=False)}" for n in names) + "\n]\n"
    if read_roster(result) != roster + names:
        raise ValueError("ggst.py is not laid out as expected")
    return result


def fetch_posts():
    with urllib.request.urlopen(NEWS_URL, timeout=30) as response:
        posts = json.load(response)["appnews"]["newsitems"]
    if not posts:
        raise RuntimeError("Steam returned no news posts")
    return posts


def run(*args):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, encoding="utf-8").stdout


def detect(dry_run):
    posts = fetch_posts()
    source = ROSTER.read_text(encoding="utf-8")
    print(f"Read {len(posts)} posts, newest: {max(posts, key=lambda p: p['date'])['title']}")
    for post in unrecognised_posts(posts, datetime.now(timezone.utc)):
        print(f"::warning::Possible character post with unfamiliar wording: {post['title'].strip()}")

    roster = read_roster(source)
    if not dry_run:
        if open_prs := new_content_pr.list_prs("open"):
            print(f"PR {open_prs[0]['number']} is still open, not opening another")
            return
        for pr in new_content_pr.list_prs("closed"):
            roster += new_content_pr.proposed_names(pr["body"])
    found = find_missing(posts, roster)
    names = [name for name, _ in found]
    print("Missing characters:", ", ".join(names) or "none")
    if dry_run or not names:
        return

    ROSTER.write_text(add_to_roster(source, names), encoding="utf-8", newline="\n")
    branch = BRANCH_PREFIX + "-".join(re.findall(r"[a-z0-9]+", " ".join(names).lower()))[:60]
    body = new_content_pr.describe(
        names, [new_content_pr.item(name, "character", APP_ID, post) for name, post in found])
    title = f"Add {', '.join(names)}"
    run("git", "switch", "-c", branch)
    run("git", "commit", "-m", title, "--", str(ROSTER))
    # The branch may be left over from a run that failed before opening its PR.
    run("git", "push", "--force", "origin", branch)
    print(run("gh", "pr", "create", "--base", "main", "--head", branch, "--title", title, "--body", body))
    # Pushes made with GITHUB_TOKEN don't start other workflows, so ask for the tests.
    run("gh", "workflow", "run", "tests.yml", "--ref", branch)


if __name__ == "__main__":
    if sys.argv[1:] in ([], ["--dry-run"]):
        detect(dry_run="--dry-run" in sys.argv)
    else:
        sys.exit(__doc__)
