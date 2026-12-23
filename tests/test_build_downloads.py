# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Direct downloads walk back to the newest release that answers, and a
silent service never drops a row."""

import argparse
import datetime
import json

import pytest

import build_downloads as bd
import download_state as ds
from conftest import FakeFetch
from current_release import Resolution
from release_fetch import Unreachable

NOW = datetime.datetime(2026, 12, 15, 12, 0, tzinfo=datetime.timezone.utc)
REPO = "https://repo.sysmanage.org"
ITEM = {"label": "x86_64", "path": "server/alpine/{v}/sysmanage-{v}-alpine325.apk"}
SUM = "0" * 64


def url(version):
    return f"{REPO}/server/alpine/{version}/sysmanage-{version}-alpine325.apk"


def resolution(version="3.16.1.3", older=("3.16.0.20", "3.16.0.19", "3.16.0.18", "3.16.0.17",
                                          "3.16.0.16", "3.16.0.15")):  # fmt: skip
    answer = Resolution("server", version)
    answer.channels["github"] = {"newest": version, "versions": [version, *older], "error": None}
    return answer


def checker(answers, previous=None, answer=None):
    book = ds.Book(previous or ds.empty(), NOW)
    check = bd.Checker(FakeFetch(answers), REPO, answer or resolution(), False, book)
    check.where = ("alpine", "Alpine Linux", "3.25")
    return check, book


def available(*versions):
    answers = {}
    for version in versions:
        answers[url(version)] = b"pkg"
        answers[url(version) + ".sha256"] = f"{SUM}  x.apk\n".encode()
    return answers


# -- walk-back --------------------------------------------------------------------

def test_the_current_release_is_linked_when_it_is_there():
    check, _ = checker(available("3.16.1.3", "3.16.0.20"))
    assert check.file_row(ITEM)["version"] == "3.16.1.3"


def test_walk_back_picks_the_newest_available():
    check, _ = checker(available("3.16.0.18", "3.16.0.17"))
    row = check.file_row(ITEM)
    assert row["version"] == "3.16.0.18"
    assert row["url"] == url("3.16.0.18")
    assert row["sha256"] == SUM
    html = bd.render_files([row], "3.16.1.3")
    assert "3.16.0.18" in html and 'data-i18n="download.newer_building"' in html


def test_a_file_without_its_checksum_is_passed_over():
    answers = available("3.16.0.19")
    answers[url("3.16.0.20")] = b"pkg"  # no .sha256 beside it
    check, _ = checker(answers)
    assert check.file_row(ITEM)["version"] == "3.16.0.19"


def test_an_optional_checksum_links_the_file_alone():
    check, _ = checker({url("3.16.0.20"): b"pkg"})
    row = check.file_row(dict(ITEM, checksum="optional"))
    assert row["version"] == "3.16.0.20" and row["sha"] is None


def test_the_walk_back_is_capped():
    check, book = checker(available("3.16.0.15"))  # sixth release back
    assert check.file_row(ITEM) is None
    assert "server|alpine|3.25|file|x86_64" in book.dropped
    assert len(check.candidates()) == bd.WALK_BACK


def test_the_current_release_needs_no_note():
    check, _ = checker(available("3.16.1.3"))
    assert "newer_building" not in bd.render_files([check.file_row(ITEM)], "3.16.1.3")


# -- last known good ----------------------------------------------------------------

def previous_with(version):
    book = ds.Book(ds.empty(), NOW - datetime.timedelta(hours=1))
    book.confirm("server|alpine|3.25|file|x86_64", {
        "kind": "file", "channel": ds.MIRROR, "processor": "x86_64", "version": version,
        "url": url(version), "sha": url(version) + ".sha256", "sha256": SUM, "title": "t"})
    return book.document({}, {})


def test_a_transient_failure_keeps_the_last_confirmed_row(down):
    check, book = checker({f"{REPO}/*": down}, previous_with("3.16.0.20"))
    row = check.file_row(ITEM)
    assert row["version"] == "3.16.0.20" and row["url"] == url("3.16.0.20")
    assert "server|alpine|3.25|file|x86_64" in book.kept
    assert book.lost() == []


def test_a_definitive_404_drops_the_row():
    check, book = checker({}, previous_with("3.16.0.20"))
    assert check.file_row(ITEM) is None
    assert "server|alpine|3.25|file|x86_64" in book.dropped
    assert book.lost() == []


def test_a_silent_channel_keeps_its_rows(down):
    previous = ds.Book(ds.empty(), NOW)
    prefix = "server|alpine|3.25|chan|Fedora Copr|"
    for arch in ("x86_64", "aarch64"):
        previous.confirm(prefix + arch, {"kind": "channel", "channel": "Fedora Copr",
                                         "processor": arch, "version": "3.16.0.20"})
    check, book = checker({"https://copr.fedorainfracloud.org/*": down}, previous.document({}, {}))
    shaped = check.channel({"kind": "copr", "name": "Fedora Copr", "project": "sysmanage",
                            "chroots": ["epel-9-x86_64", "epel-9-aarch64"]})
    assert sorted(shaped["older"]) == ["aarch64", "x86_64"]
    assert len(book.kept) == 2 and book.lost() == []


# -- the page completeness guard -------------------------------------------------------

def test_a_row_lost_without_a_reason_is_refused():
    book = ds.Book(previous_with("3.16.0.20"), NOW)
    book.expected.add("server|alpine|3.25|file|x86_64")  # named by the data, never settled
    assert book.lost() == ["server|alpine|3.25|file|x86_64"]


def test_a_row_removed_from_the_data_may_go():
    book = ds.Book(previous_with("3.16.0.20"), NOW)
    assert book.lost() == []


def test_build_refuses_to_publish_a_shrunken_page(tmp_path, monkeypatch):
    previous = previous_with("3.16.0.20")
    (tmp_path / "prev.json").write_text(json.dumps(previous))
    monkeypatch.setattr(bd, "resolve_all", lambda fetch, data: {"server": resolution()})
    monkeypatch.setattr(bd.ds.Book, "drop", lambda self, key, why: self.expected.add(key))
    page = tmp_path / "index.html"
    page.write_text("<!-- downloads:server -->\nOLD\n<!-- /downloads:server -->")
    monkeypatch.setattr(bd, "PAGE", page)
    data = {"repository": REPO, "products": [{"id": "server", "families": [
        {"id": "alpine", "name": "Alpine Linux", "rows": [{"release": "3.25", "files": [ITEM]}]}]}]}
    args = argparse.Namespace(state_in=str(tmp_path / "prev.json"), state_out=tmp_path / "s.json",
                              alerts_out=None, out=page, github=False)
    assert bd.build(args, data, FakeFetch({})) == 2
    assert "OLD" in page.read_text()
    assert json.loads((tmp_path / "s.json").read_text()) == previous


@pytest.mark.parametrize("kind,word", [("file", "download"), ("channel", "repository")])
def test_issue_titles_tell_a_download_from_a_repository(kind, word):
    title = bd.issue_title("k", {"kind": kind, "title": "agent Debian 12 amd64", "channel": ds.MIRROR})
    assert title == f"Download lag: agent Debian 12 amd64 {word} (repo.sysmanage.org)"


def test_unreachable_is_never_absent():
    with pytest.raises(Unreachable):
        FakeFetch(default=Unreachable("x")).get("https://a")


def test_copr_counts_the_chroots_that_built_in_a_partly_failed_build():
    # Copr marks a build failed when any chroot fails; the chroots that built
    # carry the new release, the rest keep the last wholly succeeded build.
    package = {"builds": {
        "latest": {"id": 7, "state": "failed", "source_package": {"version": "3.16.1.13-1"},
                   "chroots": ["epel-9-x86_64", "epel-9-aarch64"]},
        "latest_succeeded": {"id": 3, "source_package": {"version": "3.11.0.14-0"},
                             "chroots": ["epel-9-x86_64", "epel-9-aarch64"]}}}
    chroots = {"items": [{"name": "epel-9-x86_64", "state": "succeeded"},
                         {"name": "epel-9-aarch64", "state": "failed"}]}
    check, _ = checker({
        "https://copr.fedorainfracloud.org/api_3/build-chroot/list?build_id=7":
            json.dumps(chroots).encode(),
        "https://copr.fedorainfracloud.org/api_3/package*": json.dumps(package).encode(),
    })
    found = check._copr({"project": "sysmanage-agent",  # pylint: disable=protected-access
                         "chroots": ["epel-9-x86_64", "epel-9-aarch64"]})
    assert found == {"x86_64": "3.16.1.13", "aarch64": "3.11.0.14"}


# -- SHA-512 beside a download ------------------------------------------------------

FAMILY = {"id": "alpine", "name": "Alpine Linux",
          "commands": "sha512sum -c sysmanage-VERSION-alpine325.apk.sha512\n"
                      "apk add --allow-untrusted ./sysmanage-VERSION-alpine325.apk\n"}  # fmt: skip


def test_a_published_sha512_is_linked_and_named_in_the_commands():
    answers = available("3.16.1.3")
    answers[url("3.16.1.3") + ".sha512"] = f"{'1' * 128}  x.apk\n".encode()
    check, _ = checker(answers)
    row = check.file_row(ITEM)
    assert row["sha512"] == url("3.16.1.3") + ".sha512"
    html = bd.render_files([row], "3.16.1.3")
    assert f'href="{url("3.16.1.3")}.sha512">SHA-512</a>' in html
    assert f'href="{url("3.16.1.3")}.sha256">SHA-256</a>' in html
    page = bd.render_family(FAMILY, [({"release": "3.25"}, [], [row])], "3.16.1.3", "server")
    assert "sha512sum -c sysmanage-3.16.1.3-alpine325.apk.sha512" in page


def test_a_release_without_sha512_shows_the_sha256_commands():
    check, _ = checker(available("3.16.1.3"))
    row = check.file_row(ITEM)
    assert row["sha512"] is None
    assert "SHA-512" not in bd.render_files([row], "3.16.1.3")
    page = bd.render_family(FAMILY, [({"release": "3.25"}, [], [row])], "3.16.1.3", "server")
    assert "sha256sum -c sysmanage-3.16.1.3-alpine325.apk.sha256" in page
    assert "sha512" not in page


def test_the_download_commands_are_written_for_sha512():
    import yaml  # pylint: disable=import-outside-toplevel

    data = yaml.safe_load((bd.REPO / "data" / "downloads.yaml").read_text(encoding="utf-8"))
    commands = [f.get("commands", "") for p in data["products"] for f in p["families"]]
    assert not [c for c in commands if "sha256sum -c" in c]
    assert sum("sha512sum -c" in c for c in commands) == 3
