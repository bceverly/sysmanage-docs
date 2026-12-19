# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""The supported-platforms tables: one footnote per reason, and "does not
apply" kept apart from "no"."""

import re

import build_matrix as bm
import build_parity as bp

PLATS = [{"id": "linux", "name": "Linux"}, {"id": "macos", "name": "macOS"},
         {"id": "freebsd", "name": "FreeBSD"}]  # fmt: skip


def marks(html):
    """The footnote numbers of each cell, in order: ["1", "1,2", ""]."""
    cells = re.findall(r"<td[^>]*>(.*?)</td>", html)
    return [",".join(re.findall(r">(\d+)</a>", cell)) for cell in cells]


# --- build_parity: the "24,24" / "32,32" duplicate footnotes ----------------

def test_group_cell_names_a_reason_once_when_one_cell_repeats_it():
    # Its own reason and an exception's are the same (fips on Debian/Ubuntu).
    cell = {"state": "works", "except": [{"variant": "debian", "state": "not_applicable",
                                          "reason": "no_fips_mode"}],
            "notes": ["no_fips_mode"]}  # fmt: skip
    state, reasons = bp.group_cell([cell])
    assert state == bp.WORKS
    assert reasons == ["no_fips_mode"]


def test_group_cell_names_a_reason_once_across_two_exceptions():
    cell = {"state": "works", "except": [
        {"variant": "leap", "state": "gap", "reason": "restate_not_packaged"},
        {"variant": "sles", "state": "gap", "reason": "restate_not_packaged"},
    ]}
    state, reasons = bp.group_cell([cell, "works"])
    assert state == bp.PARTIAL
    assert reasons == ["restate_not_packaged"]


def test_group_cell_keeps_distinct_reasons_in_order():
    first = {"state": "works", "notes": ["a", "b"]}
    second = {"state": "works", "notes": ["b", "c"]}
    assert bp.group_cell([first, second])[1] == ["a", "b", "c"]


def test_notes_marks_never_repeat_a_number():
    notes = bp._Notes()  # pylint: disable=protected-access
    html = notes.marks(["x", "x", "y"])
    assert html == '<sup><a href="#pr-x">1</a>,<a href="#pr-y">2</a></sup>'


def test_published_parity_tables_have_no_repeated_footnote():
    for cell in marks(bp.parity_tables()):
        numbers = cell.split(",") if cell else []
        assert len(numbers) == len(set(numbers)), cell


# --- build_matrix: "na" (does not apply) -----------------------------------

def row(os, notes=None):
    found = {"id": "cap", "name": "Cap", "edition": "community", "status": "available",
             "since": "1.0", "os": os}  # fmt: skip
    if notes:
        found["notes"] = notes
    return found


def data(*rows):
    return {"platforms": PLATS, "editions": [{"id": "community", "name": "Community"}],
            "groups": [{"id": "g", "name": "G", "rows": list(rows)}]}  # fmt: skip


def test_na_renders_a_dash_with_a_shared_note_listed_once():
    html = bm.platforms_table(data(row({"linux": "yes", "macos": "na", "freebsd": "na"},
                                       {"na": "Linux only."})))  # fmt: skip
    assert html.count('class="pf pf-na"') == 2
    assert 'data-i18n="matrix.value.na">Does not apply</span>' in html
    assert marks(html) == ["", "1", "1"]
    assert html.count('<li id="n-cap-na">') == 1
    assert 'data-i18n="matrix.note.cap.na">Linux only.</span>' in html


def test_a_cell_note_wins_over_the_shared_na_note():
    html = bm.platforms_table(data(row({"linux": "yes", "macos": "na", "freebsd": "na"},
                                       {"macos": "Apple's own.", "na": "None here."})))  # fmt: skip
    assert marks(html) == ["", "1", "2"]
    assert 'href="#n-cap-macos"' in html and 'href="#n-cap-na"' in html


def test_validate_wants_a_reason_for_na():
    errors = bm.validate(data(row({"linux": "yes", "macos": "na", "freebsd": "no"})))
    assert errors == ["cap: macos does not apply without a note saying why"]


def test_validate_refuses_a_shared_na_note_with_no_na_cell():
    errors = bm.validate(data(row({"linux": "yes", "macos": "no", "freebsd": "no"},
                                  {"na": "Unused."})))  # fmt: skip
    assert errors == ["cap: a shared na note but no cell that does not apply"]


def test_validate_refuses_a_note_on_an_unknown_platform():
    errors = bm.validate(data(row({"linux": "yes", "macos": "yes", "freebsd": "yes"},
                                  {"solaris": "?"})))  # fmt: skip
    assert errors == ["cap: note on unknown platform solaris"]


def test_published_capabilities_validate():
    import yaml  # pylint: disable=import-outside-toplevel

    assert not bm.validate(yaml.safe_load(bm.DATA.read_text(encoding="utf-8")))
