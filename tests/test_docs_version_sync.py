# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""The docs name the shipped X.Y in all three places, in every language."""

import json
import shutil
from pathlib import Path

import pytest

import docs_version_sync as dvs

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def tree(tmp_path):
    """A copy of the three places, at 3.16."""
    for rel in (dvs.NOTES, dvs.HOME, dvs.SCRIPT):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, tmp_path / rel)
    shutil.copytree(REPO / dvs.LOCALES, tmp_path / dvs.LOCALES,
                    ignore=shutil.ignore_patterns(".*"))
    return tmp_path


def add_heading(root, xy, text):
    notes = root / dvs.NOTES
    html = notes.read_text(encoding="utf-8")
    first = '<section class="docs-section">'
    key = "h_" + xy.replace(".", "")
    html = html.replace(first, f'{first}\n<h2 data-i18n="docs.releases.{key}">{xy} -- {text}</h2>', 1)
    notes.write_text(html, encoding="utf-8")
    for path in (root / dvs.LOCALES).glob("*.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["docs"]["releases"][key] = f"{xy} -- {text}" + dvs.MARKERS[path.stem][1][0]
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return f"docs.releases.{key}"


def test_every_locale_has_its_markers():
    names = {p.stem for p in (REPO / dvs.LOCALES).glob("[!.]*.json")}
    assert names == set(dvs.MARKERS)


@pytest.mark.parametrize("lang", sorted(dvs.MARKERS))
def test_marking_is_exact_and_idempotent(lang):
    current, developing = dvs.MARKERS[lang]
    text = "3.17 -- X" + developing[0]
    marked = dvs.mark(text, lang, True)
    assert marked == "3.17 -- X" + current
    assert dvs.mark(marked, lang, True) == marked
    assert dvs.mark(marked, lang, False) == "3.17 -- X"
    assert dvs.mark(text, lang, False) == text  # another release keeps "in development"


def test_heading_version_reads_only_single_release_headings():
    assert dvs.heading_version("3.16 -- Security hardening") == "3.16"
    assert dvs.heading_version("3.5 and 3.6 -- Provisioning") is None


def test_the_shipped_release_moves_everything(tree):
    key = add_heading(tree, "3.17", "Next")
    files, found, keys = dvs.apply(tree, "3.17")
    assert found == key
    assert "const DOCS_VERSION = '3.17'" in (tree / dvs.SCRIPT).read_text()
    assert "<strong>3.17</strong>" in (tree / dvs.HOME).read_text()
    notes = (tree / dvs.NOTES).read_text()
    assert "3.17 -- Next (current)</h2>" in notes and "3.16 -- Security hardening</h2>" in notes
    for path in (tree / dvs.LOCALES).glob("*.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        assert doc["docs"]["releases"]["h_317"].endswith(dvs.MARKERS[path.stem][0])
        assert not doc["docs"]["releases"]["h_316"].endswith(dvs.MARKERS[path.stem][0])
        assert "<strong>3.17</strong>" in doc["docs"]["landing"]["version"]
    assert set(keys) == set(dvs.MARKERS) and str(dvs.NOTES) in files


def test_no_heading_sets_the_version_and_keeps_the_marker(tree):
    files, key, _keys = dvs.apply(tree, "3.17")
    assert key is None
    assert "const DOCS_VERSION = '3.17'" in (tree / dvs.SCRIPT).read_text()
    assert "3.16 -- Security hardening (current)" in (tree / dvs.NOTES).read_text()
    assert str(dvs.NOTES) not in files
    group = dvs.alerts("3.17", key)["groups"][0]
    assert list(group["wanted"]) == ["Release notes missing for 3.17"]


def test_already_current_changes_nothing(tree):
    assert dvs.apply(tree, "3.16") == ([], "docs.releases.h_316", {})


def test_dry_run_writes_nothing(tree):
    before = (tree / dvs.SCRIPT).read_text()
    files, _key, _keys = dvs.apply(tree, "3.17", dry_run=True)
    assert files and (tree / dvs.SCRIPT).read_text() == before
