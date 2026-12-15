# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""The resolver takes the newest release any official channel serves."""

import json

from conftest import FakeFetch
from current_release import resolve
from release_fetch import Unreachable

PRODUCT = {
    "id": "server",
    "package": "sysmanage",
    "releases": {
        "github": "bceverly/sysmanage",
        "launchpad": {"archive": "sysmanage", "source": "sysmanage"},
        "mirror": "server/deb/dists/stable/main/binary-amd64/Packages",
    },
}
MIRROR = "https://repo.sysmanage.org"
GH = "https://api.github.com/repos/bceverly/sysmanage/releases*"
LP = "https://api.launchpad.net/1.0/~bceverly/+archive/ubuntu/sysmanage?*"
APT = f"{MIRROR}/server/deb/dists/stable/main/binary-amd64/Packages"


def github(*releases):
    return json.dumps([
        {"tag_name": f"v{v}", "draft": draft, "prerelease": pre, "published_at": when}
        for v, when, draft, pre in releases]).encode()


def launchpad(*entries):
    return json.dumps({"entries": [
        {"source_package_version": f"{v}+ppa1~noble1", "status": status, "date_published": when}
        for v, status, when in entries]}).encode()


def apt(*versions):
    return "".join(f"Package: sysmanage\nArchitecture: all\nVersion: {v}-1\n\n"
                   for v in versions).encode()


def stuck_mirror_answers():
    """2026-12-15: the mirror and GitHub stuck at .20, the PPA at 3.16.1.3."""
    return {
        GH: github(("3.16.0.20", "2026-12-13T18:55:37Z", False, False),
                   ("3.16.0.18", "2026-12-12T15:30:04Z", False, False),
                   ("3.17.0.0", "2026-12-14T00:00:00Z", False, True),   # prerelease
                   ("3.18.0.0", "2026-12-14T00:00:00Z", True, False)),  # draft
        LP: launchpad(("3.16.1.3", "Published", "2026-12-15T03:34:16+00:00"),
                      ("3.16.0.20", "Superseded", "2026-12-13T22:02:04+00:00")),
        APT: apt("3.16.0.20"),
    }


def test_max_across_channels_with_a_stuck_mirror():
    answer = resolve(FakeFetch(stuck_mirror_answers()), PRODUCT, MIRROR)
    assert answer.version == "3.16.1.3"
    assert answer.channels["github"]["newest"] == "3.16.0.20"
    assert answer.channels["launchpad"]["newest"] == "3.16.1.3"
    assert answer.channels["mirror"]["newest"] == "3.16.0.20"


def test_drafts_and_prereleases_are_not_releases():
    answer = resolve(FakeFetch(stuck_mirror_answers()), PRODUCT, MIRROR)
    assert "3.17.0.0" not in answer.released()
    assert "3.18.0.0" not in answer.released()


def test_publication_time_is_the_earliest_any_channel_gives():
    answer = resolve(FakeFetch(stuck_mirror_answers()), PRODUCT, MIRROR)
    # GitHub at 18:55 beats Launchpad's 22:02 for .20; only Launchpad has 1.3.
    assert answer.published["3.16.0.20"] == "2026-12-13T18:55:37Z"
    assert answer.published["3.16.1.3"] == "2026-12-15T03:34:16Z"
    assert answer.released()[:2] == ["3.16.1.3", "3.16.0.20"]


def test_superseded_launchpad_versions_are_history_not_served():
    answers = stuck_mirror_answers()
    answers[LP] = launchpad(("3.16.0.20", "Superseded", "2026-12-13T22:02:04+00:00"))
    answer = resolve(FakeFetch(answers), PRODUCT, MIRROR)
    assert answer.channels["launchpad"]["newest"] is None
    assert answer.version == "3.16.0.20"


def test_a_silent_channel_is_reported_and_left_out():
    answers = stuck_mirror_answers()
    answers[LP] = Unreachable("HTTP 503")
    answer = resolve(FakeFetch(answers), PRODUCT, MIRROR)
    assert answer.version == "3.16.0.20"
    assert "503" in answer.channels["launchpad"]["error"]


def test_no_channel_answering_means_no_answer():
    answer = resolve(FakeFetch(default=Unreachable("DNS")), PRODUCT, MIRROR)
    assert answer.version is None
    assert all(c["error"] for c in answer.channels.values())
