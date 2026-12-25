"""Add newly released characters to ggst.py, based on the game's Steam news.

  detect            open a PR for released characters missing from ggst.py
  detect --dry-run  only print what would be added
  merge             merge that PR once approved, or once it is two days old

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

NEWS_URL = (
    "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
    "?appid=1384160&count=1000&maxlength=0&feeds=steam_community_announcements"
)
ROSTER = Path(__file__).resolve().parents[2] / "ggst.py"
BRANCH_PREFIX = "new-characters/"
MERGE_AFTER = timedelta(days=2)
MAINTAINERS = {"OWNER", "MEMBER", "COLLABORATOR"}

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
MARKER = re.compile(r"<!-- characters: (\[.*?\]) -->")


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


def bot_prs(state):
    """PRs opened by this workflow. Fork PRs and other authors are never included."""
    prs = json.loads(run(
        "gh", "pr", "list", "--state", state, "--base", "main", "--limit", "1000", "--json",
        "number,body,headRefName,headRefOid,author,isCrossRepository,createdAt,isDraft,reviews,mergedAt"))
    return [pr for pr in prs if pr["headRefName"].startswith(BRANCH_PREFIX)
            and not pr["isCrossRepository"] and pr["author"]["login"] == "app/github-actions"]


def rejected_names(closed_prs):
    names = []
    for pr in closed_prs:
        if not pr["mergedAt"] and (match := MARKER.search(pr["body"])):
            names += json.loads(match[1])
    return names


def pr_body(found):
    lines = ["Steam news says these characters are out, but `ggst.py` doesn't have them:", ""]
    for name, post in found:
        day = datetime.fromtimestamp(post["date"], timezone.utc).date()
        url = f"https://store.steampowered.com/news/app/1384160/view/{post['gid']}"
        lines.append(f"- **{name}**: [{post['title'].strip()}]({url}) ({day})")
    lines += [
        "",
        "Check that each name matches what the game shows on the versus screen. "
        "News posts sometimes shorten it (\"Lucy\" for \"Lucy Kushinada\").",
        "",
        "**This merges itself after 2 days if the tests pass.** Approve it to merge at the next run "
        "(every 6 hours). Request changes or convert it to a draft to hold it. "
        "Close it to reject these names for good.",
        "",
        f"<!-- characters: {json.dumps([name for name, _ in found])} -->",
    ]
    return "\n".join(lines)


def detect(dry_run):
    posts = fetch_posts()
    source = ROSTER.read_text(encoding="utf-8")
    print(f"Read {len(posts)} posts, newest: {max(posts, key=lambda p: p['date'])['title']}")
    for post in unrecognised_posts(posts, datetime.now(timezone.utc)):
        print(f"::warning::Possible character post with unfamiliar wording: {post['title'].strip()}")

    roster = read_roster(source)
    if not dry_run:
        if open_prs := bot_prs("open"):
            print(f"PR {open_prs[0]['number']} is still open, not opening another")
            return
        roster += rejected_names(bot_prs("closed"))
    found = find_missing(posts, roster)
    names = [name for name, _ in found]
    print("Missing characters:", ", ".join(names) or "none")
    if dry_run or not names:
        return

    ROSTER.write_text(add_to_roster(source, names), encoding="utf-8", newline="\n")
    branch = BRANCH_PREFIX + "-".join(re.findall(r"[a-z0-9]+", " ".join(names).lower()))[:60]
    title = f"Add {', '.join(names)}"
    run("git", "switch", "-c", branch)
    run("git", "commit", "-m", title, "--", str(ROSTER))
    # The branch may be left over from a run that failed before opening its PR.
    run("git", "push", "--force", "origin", branch)
    print(run("gh", "pr", "create", "--base", "main", "--head", branch, "--title", title, "--body", pr_body(found)))
    # Pushes made with GITHUB_TOKEN don't start other workflows, so ask for the tests.
    run("gh", "workflow", "run", "tests.yml", "--ref", branch)


def merge_decision(pr, now):
    """(should_merge, reason)"""
    verdicts = {}
    for review in sorted(pr["reviews"], key=lambda r: r["submittedAt"] or ""):
        # Anyone can review on a public repo, so only count maintainers.
        if review["authorAssociation"] in MAINTAINERS and review["state"] != "COMMENTED":
            verdicts[review["author"]["login"]] = review["state"]
    if pr["isDraft"]:
        return False, "it is a draft"
    if "CHANGES_REQUESTED" in verdicts.values():
        return False, "changes were requested"
    if "APPROVED" in verdicts.values():
        return True, "it was approved"
    age = now - datetime.fromisoformat(pr["createdAt"].replace("Z", "+00:00"))
    if age >= MERGE_AFTER:
        return True, "it has been open for 2 days"
    return False, f"it can still be reviewed for {MERGE_AFTER - age}"


def merge():
    for pr in bot_prs("open"):
        number, sha = str(pr["number"]), pr["headRefOid"]
        should_merge, reason = merge_decision(pr, datetime.now(timezone.utc))
        print(f"PR {number}: {'merging' if should_merge else 'waiting'}, {reason}")
        if not should_merge:
            continue
        tests = json.loads(run("gh", "run", "list", "--workflow", "tests.yml", "--commit", sha,
                               "--json", "status,conclusion"))
        if not tests or tests[0]["conclusion"] != "success":
            sys.exit(f"::error::PR {number} is due to merge, but its latest tests have not passed")
        run("gh", "pr", "merge", number, "--merge", "--delete-branch", "--match-head-commit", sha)
        # Same GITHUB_TOKEN rule: the merge won't start a release by itself.
        run("gh", "workflow", "run", "python-app.yml", "--ref", "main")


if __name__ == "__main__":
    if sys.argv[1:] == ["merge"]:
        merge()
    elif sys.argv[1:] in (["detect"], ["detect", "--dry-run"]):
        detect(dry_run="--dry-run" in sys.argv)
    else:
        sys.exit(__doc__)
