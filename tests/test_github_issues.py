# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Issues are opened once, updated in place and closed when settled."""

import github_issues as gi


class FakeAPI:
    def __init__(self, issues=()):
        self.issues = [dict(i) for i in issues]
        self.calls = []

    def __call__(self, method, url, body):
        self.calls.append((method, url.split("/repos/o/r", 1)[1], body))
        if method == "GET":
            page = int(url.rsplit("page=", 1)[1])
            return 200, [i for i in self.issues if i.get("state", "open") == "open"][(page - 1) * 100:page * 100]
        if method == "POST" and url.endswith("/issues"):
            item = {"number": 100 + len(self.issues), "title": body["title"], "body": body["body"]}
            self.issues.append(item)
            return 201, item
        return 200, {}

    def made(self, method):
        return [c for c in self.calls if c[0] == method]


def issues(api):
    return gi.Issues("o/r", api)


def test_a_new_problem_opens_one_issue():
    api = FakeAPI()
    done = issues(api).sync("Download lag: ", {"Download lag: a": "late"}, [])
    assert done == {"created": ["Download lag: a"]}
    assert len(api.made("POST")) == 1


def test_an_open_issue_is_updated_not_duplicated():
    api = FakeAPI([{"number": 7, "title": "Download lag: a", "body": "late by 50 h"}])
    done = issues(api).sync("Download lag: ", {"Download lag: a": "late by 60 h"}, [])
    assert done == {"updated": ["Download lag: a"]}
    assert api.made("POST") == []
    assert api.made("PATCH") == [("PATCH", "/issues/7", {"body": "late by 60 h"})]


def test_an_unchanged_issue_is_left_alone():
    api = FakeAPI([{"number": 7, "title": "Download lag: a", "body": "late"}])
    assert issues(api).sync("Download lag: ", {"Download lag: a": "late"}, []) == {"unchanged": ["Download lag: a"]}
    assert api.made("PATCH") == [] and api.made("POST") == []


def test_a_settled_row_closes_its_issue():
    api = FakeAPI([{"number": 7, "title": "Download lag: a", "body": "late"}])
    done = issues(api).sync("Download lag: ", {}, ["Download lag: a"])
    assert done == {"closed": ["Download lag: a"]}
    assert ("PATCH", "/issues/7", {"state": "closed", "state_reason": "completed"}) in api.calls


def test_an_unchecked_row_keeps_its_issue_open():
    # Its service did not answer: neither wanted nor settled.
    api = FakeAPI([{"number": 7, "title": "Download lag: a", "body": "late"}])
    assert issues(api).sync("Download lag: ", {}, []) == {}
    assert api.made("PATCH") == []


def test_other_issues_are_never_touched():
    api = FakeAPI([{"number": 7, "title": "Something else", "body": ""},
                   {"number": 8, "title": "Fix the logo", "pull_request": {}}])
    assert issues(api).sync("Download lag: ", {}, ["Something else"]) == {}


def test_new_issues_are_capped_per_run():
    api = FakeAPI()
    wanted = {f"Download lag: {n}": "late" for n in range(gi.MAX_NEW + 3)}
    tracker = issues(api)
    done = tracker.sync("Download lag: ", wanted, [])
    assert len(done["created"]) == gi.MAX_NEW and len(done["deferred"]) == 3
    assert len(tracker.log) == 3


def test_release_notes_issue_round_trip():
    import docs_version_sync as dvs
    api = FakeAPI()
    tracker = issues(api)
    group = dvs.alerts("3.17", None)["groups"][0]
    tracker.sync(group["prefix"], group["wanted"], group["settled"])
    assert [i["title"] for i in api.issues] == ["Release notes missing for 3.17"]
    group = dvs.alerts("3.17", "docs.releases.h_317")["groups"][0]
    assert tracker.sync(group["prefix"], group["wanted"], group["settled"]) == {
        "closed": ["Release notes missing for 3.17"]}
