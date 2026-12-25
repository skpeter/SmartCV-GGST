from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / ".github" / "scripts"))
import new_characters as nc  # noqa: E402

NOW = datetime(2026, 12, 25, tzinfo=timezone.utc)


def post(title, contents="", date=0):
    return {"title": title, "contents": contents, "date": date, "gid": "1"}


# Real titles from the game's Steam news.
@pytest.mark.parametrize("title, contents, name", [
    ('GGST Season5 DLC Character #3 "Ragna the Bloodedge" Available Now!', "", "Ragna the Bloodedge"),
    ("Jam Kuradoberi joins the roster today(4/9)!", "", "Jam Kuradoberi"),
    ("Johnny joins the roster on 8/24!", "", "Johnny"),
    ('Version 1.23 is out / New playable DLC character "Sin" is now available!!', "", "Sin"),
    ("New Character, Jack-O, is Available Now!", "", "Jack-O"),
    ("Bedman? and Fairy's Forest Factory available NOW!!!",
     "Bedman?, the 8th DLC character, is ready to rock in Guilty Gear -Strive-!", "Bedman?"),
])
def test_release_posts(title, contents, name):
    assert nc.released_character(post(title, contents)) == name


@pytest.mark.parametrize("title", [
    'GGST Season5 DLC Character #3 "Ragna the Bloodedge" Trailer Released!',
    "Ragna the Bloodedge Starter Guide Out Now!",
    "New playable guest character to be revealed at The Game Awards!",
    "Blazing Pass Duel 4: World Ablaze, Launches!",
    "Join Team of 3 Open Beta NOW!",
    "[Ver. 2.05] Patch Notes (December 22, 2026)",
])
def test_other_posts_are_ignored(title):
    assert nc.released_character(post(title)) is None


def test_shortened_names_count_as_known():
    roster = ["Lucy Kushinada", "A.B.A.", "Asuka R#", "Jack-O'", "Ky Kiske"]
    for name in ("Lucy", "A.B.A", "Asuka", "Jack-O"):
        assert nc.is_known(name, roster)
    assert not nc.is_known("Robo-Ky", roster)


def test_unfamiliar_wording_is_reported():
    recent = NOW.timestamp() - 3600
    odd = post("New character Someone has landed", date=recent)
    assert nc.unrecognised_posts([odd, post("Patch Notes", date=recent)], NOW) == [odd]


def test_adding_names_keeps_the_existing_roster():
    source = nc.ROSTER.read_text(encoding="utf-8")
    result = nc.add_to_roster(source, ['Some "One"', "Two"])
    assert nc.read_roster(result) == nc.read_roster(source) + ['Some "One"', "Two"]


def test_pr_description_lists_the_names_and_remembers_them():
    body = nc.pr_body([("Someone", post("Someone joins the roster")), ("Zoë", post("Zoë joins the roster"))])
    assert "- **Someone** (character): [Someone joins the roster](https://store.steampowered.com/" in body
    assert "$" not in body
    assert nc.proposed_names([{"body": body}, {"body": "written by hand"}]) == ["Someone", "Zoë"]


def review(state, association="OWNER", at="2026-12-24T00:00:00Z"):
    return {"state": state, "authorAssociation": association, "submittedAt": at,
            "author": {"login": association}}


@pytest.mark.parametrize("hours, draft, reviews, merges", [
    (47, False, [], False),
    (49, False, [], True),
    (1, False, [review("APPROVED")], True),
    (1, False, [review("APPROVED", "NONE")], False),
    (49, False, [review("CHANGES_REQUESTED")], False),
    (49, False, [review("CHANGES_REQUESTED"), review("COMMENTED", at="2026-12-24T01:00:00Z")], False),
    (1, False, [review("CHANGES_REQUESTED"), review("APPROVED", at="2026-12-24T01:00:00Z")], True),
    (49, False, [review("CHANGES_REQUESTED", "NONE")], True),
    (49, True, [], False),
])
def test_merge_decision(hours, draft, reviews, merges):
    created = (NOW - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    pr = {"createdAt": created, "isDraft": draft, "reviews": reviews}
    assert nc.merge_decision(pr, NOW)[0] is merges
