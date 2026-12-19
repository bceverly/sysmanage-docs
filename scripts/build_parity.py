#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""The agent's features on every platform, from data/parity.yaml.

data/parity.yaml is a copy of the agent repository's parity/matrix.yaml,
which the agent generates from its own code: every command it accepts and
every report it sends, on each platform it ships for, as works, does not
apply (with the reason) or a gap (with the reason).  This module turns it
into the "Agent features by platform" tables on the Supported Platforms page,
between ``<!-- matrix:parity:start/end -->`` markers (``build_matrix.py``
writes them, ``make matrix-check`` fails when they are stale).

A page row is a feature group; on a platform it reads:

* **Yes** -- every command of the group works there (a footnote when one of
  them does not apply or works with a caveat);
* **Partial** -- some works, some is a gap (the footnote says what);
* **Not yet** -- nothing works and something is a gap;
* **-** (does not apply) -- nothing of it exists on that platform.

Each footnote is one reason, numbered once for the whole page.  Every label
carries a ``data-i18n`` key under ``parity.*``.

``--check-source PATH`` fails when data/parity.yaml differs from the agent's
matrix at PATH (``make matrix-check`` runs it when the agent repository sits
beside this one).
"""
from __future__ import annotations

import argparse
import html
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "data" / "parity.yaml"
AGENT_MATRIX = REPO.parent / "sysmanage-agent" / "parity" / "matrix.yaml"
WORKS, NA, GAP, PARTIAL = "works", "not_applicable", "gap", "partial"
LABELS = {WORKS: "Works", PARTIAL: "Partial", GAP: "Not yet", NA: "Does not apply"}
SECTIONS = [("actions", "What the agent can be asked to do"),
            ("reports", "What the agent reports on its own")]  # fmt: skip


def esc(text: str) -> str:
    return html.escape(str(text), quote=False)


def span(key: str, text: str, cls: str = "") -> str:
    attr = f' class="{cls}"' if cls else ""
    return f'<span{attr} data-i18n="{key}">{esc(text)}</span>'


def load(path: Path = DATA) -> Dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _cell_parts(cell: Any) -> Tuple[str, List[str], bool]:
    """``(state, reasons, has_gap)`` of one matrix cell."""
    if cell == WORKS:
        return WORKS, [], False
    reasons = [cell["reason"]] if cell.get("reason") else []
    has_gap = cell["state"] == GAP
    for entry in cell.get("except", []):
        reasons.append(entry["reason"])
        has_gap = has_gap or entry["state"] == GAP
    reasons += cell.get("notes", [])
    return cell["state"], reasons, has_gap


def group_cell(cells: List[Any]) -> Tuple[str, List[str]]:
    """The page's verdict for a feature group on one platform."""
    states, reasons, gap_seen = set(), [], False
    for cell in cells:
        state, found, has_gap = _cell_parts(cell)
        states.add(state)
        gap_seen = gap_seen or has_gap
        # One footnote per reason: a cell can name the same reason twice (its
        # own and an exception's, or two rows of the group), and the check
        # must see the reasons added from this cell too ("24,24" before).
        for reason in found:
            if reason not in reasons:
                reasons.append(reason)
    if WORKS in states:
        return (PARTIAL if gap_seen else WORKS), reasons
    return (GAP if GAP in states else NA), reasons


def _rows_by_group(data: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    found: Dict[str, List[Dict[str, Any]]] = {}
    for row in data["rows"]:
        found.setdefault(row["group"], []).append(row)
    return found


class _Notes:
    """Footnote numbers, one per reason for the whole page."""

    def __init__(self) -> None:
        self.order: List[str] = []

    def marks(self, reasons: List[str]) -> str:
        links = []
        for reason in dict.fromkeys(reasons):
            if reason not in self.order:
                self.order.append(reason)
            number = self.order.index(reason) + 1
            links.append(f'<a href="#pr-{reason}">{number}</a>')
        return f"<sup>{','.join(links)}</sup>" if links else ""


def _td(state: str, reasons: List[str], notes: _Notes) -> str:
    key = "parity.state." + ("na" if state == NA else state)
    if state == WORKS:
        word = ('<span class="mk" aria-hidden="true">&#10003;</span>'
                f'<span class="sr-only" data-i18n="{key}">{LABELS[state]}</span>')  # fmt: skip
        cls = "pf-yes"
    elif state == NA:
        word = ('<span class="mk" aria-hidden="true">-</span>'
                f'<span class="sr-only" data-i18n="{key}">{LABELS[state]}</span>')  # fmt: skip
        cls = "pf-na"
    else:
        word = span(key, LABELS[state])
        cls = "pf-partial" if state == PARTIAL else "pf-no"
    return f'<td class="pf {cls}">{word}{notes.marks(reasons)}</td>'


def _table(data: Dict[str, Any], section: Tuple[str, str], notes: _Notes) -> List[str]:
    plats = data["platforms"]
    by_group = _rows_by_group(data)
    out = [f'<h3>{span("parity.section." + section[0], section[1])}</h3>',
           '<div class="matrix-wrap"><table class="matrix-table platforms parity">',
           f'<thead><tr><th scope="col">{span("parity.col.feature", "Feature")}</th>']  # fmt: skip
    for plat in plats:
        out.append(f'<th scope="col">{span("parity.platform." + plat["key"], plat["name"])}</th>')
    out.append("</tr></thead><tbody>")
    for group in data["docs_rows"][section[0]]:
        label = data["groups"][group]
        out.append(f'<tr><th scope="row">{span("parity.group." + group, label)}</th>')
        for plat in plats:
            cells = [row["cells"][plat["key"]] for row in by_group.get(group, [])]
            state, reasons = group_cell(cells)
            out.append(_td(state, reasons, notes))
        out.append("</tr>")
    out.append("</tbody></table></div>")
    return out


def parity_tables(_capabilities: Dict[str, Any] = None) -> str:
    """Both tables and the numbered reasons (a ``build_matrix`` builder)."""
    data = load()
    notes = _Notes()
    out: List[str] = []
    for section in SECTIONS:
        out += _table(data, section, notes)
    out.append(f'<h3>{span("parity.h_reasons", "Why a feature does less, or does not apply")}</h3>')
    out.append('<ol class="matrix-notes parity-notes">')
    for reason in notes.order:
        out.append(f'<li id="pr-{reason}">'
                   f'{span("parity.reason." + reason, data["reasons"][reason])}</li>')  # fmt: skip
    out.append("</ol>")
    return "\n".join(out)


def validate(data: Dict[str, Any]) -> List[str]:
    errors = []
    groups = data.get("groups", {})
    for section, _title in SECTIONS:
        for group in data.get("docs_rows", {}).get(section, []):
            if group not in groups:
                errors.append(f"docs row {group} has no label")
    used = {g for rows in data.get("docs_rows", {}).values() for g in rows}
    for row in data.get("rows", []):
        if row["group"] not in used and row["group"] not in data.get("docs_hidden", {}):
            errors.append(f"{row['id']}: group {row['group']} is not on the page")
    return errors


def check_source(path: Path) -> int:
    """0 when data/parity.yaml is the agent's matrix at ``path`` (or the
    agent repository is not here to compare with)."""
    if not path.exists():
        print(f"[SKIP] {path} not found; data/parity.yaml not compared with the agent")
        return 0
    if path.read_text(encoding="utf-8") != DATA.read_text(encoding="utf-8"):
        print("ERROR: data/parity.yaml differs from the agent's parity/matrix.yaml.")
        print("Fix: in sysmanage-agent run `make parity-matrix "
              "DOCS=../sysmanage-docs/data/parity.yaml`, then `make matrix` here.")  # fmt: skip
        return 1
    print("[OK] data/parity.yaml matches the agent's parity matrix")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--check-source", metavar="PATH", nargs="?", const=str(AGENT_MATRIX),
                        help="compare data/parity.yaml with the agent's matrix")  # fmt: skip
    args = parser.parse_args()
    errors = validate(load())
    if errors:
        print("ERROR: data/parity.yaml:\n  " + "\n  ".join(errors))
        return 1
    if args.check_source:
        return check_source(Path(args.check_source))
    print("[OK] data/parity.yaml is valid")
    return 0


if __name__ == "__main__":
    sys.exit(main())
