#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Write the editions and platform tables from data/capabilities.yaml.

What SysManage does, in which edition, since which release and on which
operating systems used to be typed into several pages, and they disagreed
with each other and with the code (2026-11-05 audit: vulnerability scanning
was Professional on one page and Enterprise on another; MFA was listed as
Enterprise but is not license-gated at all).  Now there is one file, and
this script writes every table that shows it, between markers:

    <!-- matrix:NAME:start -->  ...generated...  <!-- matrix:NAME:end -->

NAME is ``editions`` (capability x edition, with availability),
``platforms`` (capability x operating system), ``releases`` (operating
system x release x architecture x install method), ``edition-summary``
(a short count per edition for marketing pages), ``parity`` (the agent's
features on every platform, from data/parity.yaml -- see build_parity.py),
``bundled`` (what the packages bundle and why, from
data/bundled-components.yaml -- see build_bundled.py), or ``agentcap-classes``
and ``agentcap-powerful`` (the agent's command classes and its deliberately
powerful features, from the code -- see build_agentcap.py).
Every label carries a ``data-i18n`` key under ``matrix.*`` (``parity.*``
for the last), so `make i18n-resync` handles the words like any other page.

``--check`` writes nothing and fails when a page's table no longer matches
the data (run by `make matrix-check`).
"""
from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_agentcap  # noqa: E402  pylint: disable=wrong-import-position
import build_bundled  # noqa: E402  pylint: disable=wrong-import-position
import build_parity  # noqa: E402  pylint: disable=wrong-import-position

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "data" / "capabilities.yaml"
MARKER = re.compile(
    r"(<!-- matrix:(?P<name>[a-z-]+):start -->)(?P<body>.*?)(<!-- matrix:(?P=name):end -->)",
    re.S,
)
ORDER = ["community", "professional", "enterprise", "saas"]
CELL = {True: "yes", False: "no", "yes": "yes", "no": "no", "partial": "partial", "na": "na"}
# "na" (does not apply): the operating system has no such thing (Ubuntu Pro off
# Ubuntu, FIPS mode on macOS), as opposed to "no", a gap SysManage could close.
# Its reason is the cell's own note or, shared by every "na" cell of the row,
# the row's ``notes: {na: ...}``.
NA_NOTE = "na"


def esc(text: str) -> str:
    return html.escape(text, quote=False)


def span(key: str, text: str, cls: str = "") -> str:
    attr = f' class="{cls}"' if cls else ""
    return f'<span{attr} data-i18n="{key}">{esc(text)}</span>'


def status_cell(row: dict) -> str:
    status = row["status"]
    if status == "available":
        return f'{span("matrix.status.since", "Since", "st st-ok")} {esc(row["since"])}'
    if status == "preview":
        return f'{span("matrix.status.preview", "Preview", "st st-preview")} {esc(row["since"])}'
    # The release only: ROADMAP phase numbers are internal, never published.
    # No target: planned with no release promised (e.g. built, but its proof
    # on real hardware has not run yet).
    planned = span("matrix.status.planned", "Planned", "st st-planned")
    if not row.get("target"):
        return planned
    return f'{planned} v{esc(row["target"])}'


def editions_table(data: dict) -> str:
    eds = data["editions"]
    out = ['<div class="matrix-wrap"><table class="matrix-table">', "<thead><tr>",
           f'<th scope="col">{span("matrix.col.capability", "Capability")}</th>']
    for ed in eds:
        out.append(f'<th scope="col">{span("matrix.edition." + ed["id"], ed["name"])}</th>')
    out.append(f'<th scope="col">{span("matrix.col.status", "Availability")}</th></tr></thead><tbody>')
    for group in data["groups"]:
        out.append(f'<tr class="group"><th colspan="{len(eds) + 2}" scope="rowgroup">'
                   f'{span("matrix.group." + group["id"], group["name"])}</th></tr>')
        for row in group["rows"]:
            first = ORDER.index(row["edition"])
            out.append(f'<tr><th scope="row">{span("matrix.cap." + row["id"], row["name"])}</th>')
            for index, ed in enumerate(eds):
                if index >= first:
                    out.append('<td class="in"><span class="mk" aria-hidden="true">&#10003;</span>'
                               '<span class="sr-only" data-i18n="matrix.included">Included</span></td>')
                else:
                    out.append('<td class="out"><span class="mk" aria-hidden="true">-</span>'
                               '<span class="sr-only" data-i18n="matrix.not_included">Not included</span></td>')
            out.append(f"<td>{status_cell(row)}</td></tr>")
    out.append("</tbody></table></div>")
    return "\n".join(out)


def _cell_note(row: dict, plat_id: str, value: str):
    """(footnote id suffix, text) of one platform cell, or None."""
    notes = row.get("notes") or {}
    if notes.get(plat_id):
        return plat_id, notes[plat_id]
    if value == "na" and notes.get(NA_NOTE):
        return NA_NOTE, notes[NA_NOTE]
    return None


def _value_html(value: str) -> str:
    if value == "na":
        return ('<span class="mk" aria-hidden="true">-</span>'
                '<span class="sr-only" data-i18n="matrix.value.na">Does not apply</span>')
    words = {"yes": "Yes", "partial": "Partial", "no": "No"}
    return span("matrix.value." + value, words[value])


def _note_label(plat_id: str, plats: list) -> str:
    if plat_id == NA_NOTE:
        return span("matrix.value.na", "Does not apply")
    name = next(p["name"] for p in plats if p["id"] == plat_id)
    return span("matrix.platform." + plat_id, name)


def _platform_cell(row: dict, plat_id: str, notes: list, numbers: dict) -> str:
    """One capability x platform cell; its footnote goes on ``notes``."""
    value = CELL[row["os"][plat_id]]
    found = _cell_note(row, plat_id, value)
    mark = ""
    if found:
        # A row's shared "na" note is listed once, however many cells point
        # at it.
        key = (row["id"], found[0])
        if key not in numbers:
            notes.append((row, found[0], found[1]))
            numbers[key] = len(notes)
        mark = f'<sup><a href="#n-{row["id"]}-{found[0]}">{numbers[key]}</a></sup>'
    return f'<td class="pf pf-{value}">{_value_html(value)}{mark}</td>'


def platforms_table(data: dict) -> str:
    plats = data["platforms"]
    out = ['<div class="matrix-wrap"><table class="matrix-table platforms">', "<thead><tr>",
           f'<th scope="col">{span("matrix.col.capability", "Capability")}</th>']
    for plat in plats:
        out.append(f'<th scope="col">{span("matrix.platform." + plat["id"], plat["name"])}</th>')
    out.append("</tr></thead><tbody>")
    notes, numbers = [], {}
    for group in data["groups"]:
        rows = [r for r in group["rows"] if r.get("os") and r["status"] != "planned"]
        if not rows:
            continue
        out.append(f'<tr class="group"><th colspan="{len(plats) + 1}" scope="rowgroup">'
                   f'{span("matrix.group." + group["id"], group["name"])}</th></tr>')
        for row in rows:
            out.append(f'<tr><th scope="row">{span("matrix.cap." + row["id"], row["name"])}</th>')
            for plat in plats:
                out.append(_platform_cell(row, plat["id"], notes, numbers))
            out.append("</tr>")
    out.append("</tbody></table></div>")
    if notes:
        out.append('<ol class="matrix-notes">')
        for row, key, note in notes:
            out.append(f'<li id="n-{row["id"]}-{key}"><strong>'
                       f'{_note_label(key, plats)}</strong>: '
                       f'{span("matrix.note." + row["id"] + "." + key, note)}</li>')
        out.append("</ol>")
    return "\n".join(out)


RELEASE_COLUMNS = [
    ("releases", "Releases"), ("arch", "Processors (server and agent)"),
    ("server", "Server"), ("agent", "Agent"),
]
# Column heading keys.  "arch" and "server"/"agent" changed meaning on
# 2026-12-14 (one processor list for both products, a native mark in each
# product's column), so they carry their own keys.
RELEASE_HEAD_KEYS = {"arch": "matrix.col.rel_procs", "server": "matrix.col.rel_server_native",
                     "agent": "matrix.col.rel_agent_native"}
RELEASE_HEAD_TEXT = {"server": "Server (native)", "agent": "Agent (native)"}
# The two product columns sit side by side: a check mark and how it installs,
# or "No" (with a footnote saying why) where a product is not built.
PRODUCT_FIELDS = ("server", "agent")


def _product_cell(row: dict, field: str, mark: str) -> str:
    value = str(row[field])
    if value == "-":
        return f'<td class="pf pf-no">{span("matrix.value.no", "No")}{mark}</td>'
    return (f'<td class="pf pf-yes"><span class="mk" aria-hidden="true">&#10003;</span> '
            f'{span("matrix.rel." + row["id"] + "." + field, value)}{mark}</td>')


def releases_table(data: dict) -> str:
    """Operating system x release x processors, with the server and the agent
    side by side: every row is built for both, on the same releases and
    processors (sysmanage/build-targets.yaml, its parity rule).  A row's
    ``notes`` ({field: text}) become numbered footnotes; they are kept for the
    differences build-targets.yaml declares, with their reason."""
    out = ['<div class="matrix-wrap"><table class="matrix-table releases">', "<thead><tr>",
           f'<th scope="col">{span("matrix.col.os", "Operating system")}</th>']
    for field, label in RELEASE_COLUMNS:
        key = RELEASE_HEAD_KEYS.get(field, "matrix.col.rel_" + field)
        out.append(f'<th scope="col">{span(key, RELEASE_HEAD_TEXT.get(field, label))}</th>')
    out.append("</tr></thead><tbody>")
    notes = []
    for row in data["releases"]:
        out.append(f'<tr><th scope="row">{span("matrix.rel." + row["id"] + ".os", row["os"])}</th>')
        for field, _ in RELEASE_COLUMNS:
            note = (row.get("notes") or {}).get(field)
            mark = ""
            if note:
                notes.append((row, field, note))
                mark = f'<sup><a href="#rn-{row["id"]}-{field}">{len(notes)}</a></sup>'
            value = str(row[field])
            if field in PRODUCT_FIELDS:
                out.append(_product_cell(row, field, mark))
            # A bare number or "-" needs no translation.
            elif re.fullmatch(r"[-0-9.]+", value):
                out.append(f"<td>{esc(value)}{mark}</td>")
            else:
                out.append(f'<td>{span("matrix.rel." + row["id"] + "." + field, value)}{mark}</td>')
        out.append("</tr>")
    out.append("</tbody></table></div>")
    if notes:
        out.append('<ol class="matrix-notes">')
        for row, field, note in notes:
            out.append(f'<li id="rn-{row["id"]}-{field}"><strong>'
                       f'{span("matrix.rel." + row["id"] + ".os", row["os"])}</strong>: '
                       f'{span("matrix.rel." + row["id"] + ".note_" + field, note)}</li>')
        out.append("</ol>")
    return "\n".join(out)


def edition_summary(data: dict) -> str:
    counts = {ed["id"]: 0 for ed in data["editions"]}
    for group in data["groups"]:
        for row in group["rows"]:
            if row["status"] == "planned":
                continue
            for ed in ORDER[ORDER.index(row["edition"]):]:
                counts[ed] += 1
    out = ['<ul class="matrix-summary">']
    for ed in data["editions"]:
        out.append(f'<li><strong>{span("matrix.edition." + ed["id"], ed["name"])}</strong> '
                   f'<span class="n">{counts[ed["id"]]}</span> '
                   f'{span("matrix.summary.capabilities", "capabilities available")}</li>')
    out.append("</ul>")
    return "\n".join(out)


BUILDERS = {
    "editions": editions_table, "platforms": platforms_table,
    "releases": releases_table, "edition-summary": edition_summary,
    # The agent's features on every platform, from data/parity.yaml.
    "parity": build_parity.parity_tables,
    # What the packages bundle, from data/bundled-components.yaml.
    "bundled": build_bundled.bundled_tables,
    # The agent's command classes and powerful features, from the code
    # (data/command-policy.yaml + data/agent-capabilities.yaml).
    "agentcap-classes": build_agentcap.classes_table,
    "agentcap-powerful": build_agentcap.powerful_table,
}


def _os_errors(row: dict, plat_ids: set) -> list[str]:
    """A row's ``os`` cells and ``notes`` against the platforms."""
    rid, errors = row["id"], []
    notes = row.get("notes") or {}
    if set(row["os"]) != plat_ids:
        errors.append(f"{rid}: os must list exactly {sorted(plat_ids)}")
    for key in notes:
        if key not in plat_ids and key != NA_NOTE:
            errors.append(f"{rid}: note on unknown platform {key}")
    for plat, value in row["os"].items():
        cell = CELL.get(value)
        if cell is None:
            errors.append(f"{rid}: {plat} has {value!r}")
        elif cell == "partial" and not notes.get(plat):
            errors.append(f"{rid}: {plat} is partial without a note saying what is missing")
        elif cell == "na" and not (notes.get(plat) or notes.get(NA_NOTE)):
            errors.append(f"{rid}: {plat} does not apply without a note saying why")
    if NA_NOTE in notes and "na" not in [CELL.get(v) for v in row["os"].values()]:
        errors.append(f"{rid}: a shared na note but no cell that does not apply")
    return errors


def validate(data: dict) -> list[str]:
    errors = []
    plat_ids = {p["id"] for p in data["platforms"]}
    seen = set()
    for group in data["groups"]:
        for row in group["rows"]:
            rid = row["id"]
            if rid in seen:
                errors.append(f"{rid}: duplicate id")
            seen.add(rid)
            if row["edition"] not in ORDER:
                errors.append(f"{rid}: unknown edition {row['edition']}")
            if row["status"] in ("available", "preview") and not row.get("since"):
                errors.append(f"{rid}: {row['status']} needs since")
            if row["status"] == "planned" and "target" in row and not str(row["target"]).strip():
                errors.append(f"{rid}: planned has an empty target (omit it when no release is promised)")
            if row.get("os"):
                errors += _os_errors(row, plat_ids)
    rel_ids = set()
    for row in data.get("releases", []):
        missing = [f for f, _ in RELEASE_COLUMNS if not str(row.get(f, "")).strip()]
        if missing or row.get("id") in rel_ids:
            errors.append(f"release {row.get('id')}: duplicate id or missing {missing}")
        rel_ids.add(row.get("id"))
        for field in row.get("notes") or {}:
            if field not in dict(RELEASE_COLUMNS):
                errors.append(f"release {row.get('id')}: note on unknown column {field}")
        for field in PRODUCT_FIELDS:
            if str(row.get(field)) == "-" and not (row.get("notes") or {}).get(field):
                errors.append(f"release {row.get('id')}: {field} '-' needs a note giving the "
                              "reason (a difference sysmanage/build-targets.yaml declares)")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--check", action="store_true", help="fail if a page is out of date")
    args = parser.parse_args()
    data = yaml.safe_load(DATA.read_text(encoding="utf-8"))
    errors = (validate(data) + build_parity.validate(build_parity.load())
              + build_bundled.validate(build_bundled.load())
              + build_agentcap.validate(build_agentcap.load(), build_agentcap.load_words()))
    if errors:
        print(f"ERROR: {DATA.relative_to(REPO)} is not valid:")
        for line in errors:
            print(f"  {line}")
        return 1
    stale = []
    for page in sorted(REPO.rglob("*.html")):
        if "node_modules" in page.parts:
            continue
        text = page.read_text(encoding="utf-8")
        if "<!-- matrix:" not in text:
            continue

        unknown = {m.group("name") for m in MARKER.finditer(text)} - set(BUILDERS)
        if unknown:
            print(f"ERROR: {page.relative_to(REPO)}: unknown table(s) {sorted(unknown)}")
            return 1
        new = MARKER.sub(
            lambda m: f"{m.group(1)}\n{BUILDERS[m.group('name')](data)}\n{m.group(4)}", text
        )
        if new != text:
            stale.append(str(page.relative_to(REPO)))
            if not args.check:
                page.write_text(new, encoding="utf-8")
    if args.check and build_parity.check_source(build_parity.AGENT_MATRIX):
        return 1
    if args.check and build_agentcap.check_source():
        return 1
    if args.check and stale:
        print("ERROR: these pages no longer match data/capabilities.yaml:")
        for line in stale:
            print(f"  {line}")
        print("Fix: make matrix && make i18n-resync && make translate SERVICE=...")
        return 1
    print(f"[OK] {'checked' if args.check else 'wrote'} matrix tables"
          + (f"; updated {len(stale)} page(s)" if stale and not args.check else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
