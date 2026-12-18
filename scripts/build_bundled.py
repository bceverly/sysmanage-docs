#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""The bundled-components tables, from data/bundled-components.yaml.

data/bundled-components.yaml is a copy of sysmanage's bundled-components.yaml:
everything the server and agent packages carry that the operating system
could in principle provide, why, on which releases, and what keeps it
current.  sysmanage's scripts/check_bundled_components.py --docs-repo fails
when the copy differs from the source.  This module turns it into the tables
on How We Build (docs/security/how-we-build.html, section "bundle"), between
``<!-- matrix:bundled:start/end -->`` markers: ``build_matrix.py`` writes
them and ``make matrix-check`` fails when they are stale.

Every label carries a ``data-i18n`` key under ``bundled.*``, so
`make i18n-resync` handles the words like any other page.
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any, Dict, List

import yaml

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "data" / "bundled-components.yaml"

OS_NAMES = {
    "ubuntu": "Ubuntu", "debian": "Debian", "rhel": "RHEL and compatibles",
    "fedora": "Fedora", "centos-stream": "CentOS Stream",
    "amazon-linux": "Amazon Linux", "opensuse": "openSUSE", "sles": "SLES",
    "alpine": "Alpine Linux", "azure-linux": "Azure Linux", "openeuler": "openEuler",
    "freebsd": "FreeBSD", "netbsd": "NetBSD", "openbsd": "OpenBSD",
    "macos": "macOS", "windows": "Windows", "freedesktop": "Flatpak (Freedesktop runtime)",
    "all": "Every platform",
}  # fmt: skip
# Launchpad targets name Ubuntu releases by codename; the page uses numbers.
CODENAMES = {"jammy": "22.04", "noble": "24.04", "questing": "25.10", "resolute": "26.04"}
PRODUCTS = {"server": "Server", "agent": "Agent"}
UPDATES = {
    "auto": "A pull request opens on its own",
    "partly": "Partly automatic",
    "hand": "Moved by hand",
}


def esc(text: Any) -> str:
    return html.escape(str(text), quote=False)


def span(key: str, text: str, cls: str = "") -> str:
    attr = f' class="{cls}"' if cls else ""
    return f'<span{attr} data-i18n="{key}">{esc(text)}</span>'


def load(path: Path = DATA) -> Dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _key(entry_id: str) -> str:
    return entry_id.replace("-", "_")


def _procs(value: Any) -> str:
    return "" if value in (None, "all") else f" ({', '.join(map(str, value))})"


def where(entry: Dict[str, Any]) -> str:
    """Where the packages carry it, in words."""
    parts = []
    for plat in entry["platforms"]:
        name = OS_NAMES[plat["os"]]
        releases = plat.get("releases")
        if releases in (None, "all") or plat["os"] == "windows":
            rel = ""
        else:
            rel = " " + ", ".join(CODENAMES.get(str(r), str(r)) for r in releases)
        parts.append(name + rel + _procs(plat.get("processors")))
    return "; ".join(parts)


def needed(entry: Dict[str, Any]) -> str:
    """The releases whose retirement ends the bundle, in words."""
    if entry["needed_by"] == "always":
        return "Always"
    parts = []
    for item in entry["needed_by"]:
        head, _, procs = str(item).partition(" on ")
        words = head.split()
        name = OS_NAMES[words[0]]
        release = "" if words[0] == "windows" else " " + words[1]
        parts.append(name + release + (f" ({procs.replace(',', ', ')})" if procs else ""))
    return ", ".join(parts)


def updates(entry: Dict[str, Any]) -> str:
    """auto, partly or hand, from the entry's watch."""
    watch = str(entry["watch"])
    if watch.startswith("none"):
        return "hand"
    return "partly" if "none" in watch else "auto"


def _component_rows(data: Dict[str, Any], product: str) -> List[str]:
    out = []
    for entry in data["components"]:
        if entry["product"] != product:
            continue
        key = "bundled.c." + _key(entry["id"])
        how = updates(entry)
        out.append(
            "<tr>"
            f'<th scope="row">{span(key + ".name", entry["name"])}</th>'
            f"<td>{span(key + '.where', where(entry))}</td>"
            f"<td>{span(key + '.reason', ' '.join(entry['reason'].split()))}</td>"
            f"<td>{span(key + '.needed', needed(entry))}</td>"
            f"<td>{span('bundled.updates.' + how, UPDATES[how])}</td>"
            "</tr>"
        )
    return out


def bundled_tables(_capabilities: Dict[str, Any] = None) -> str:
    """Both products' tables and the build tools (a ``build_matrix`` builder)."""
    data = load()
    cols = [("component", "Component"), ("where", "Where"), ("why", "Why it is bundled"),
            ("needed", "Needed until these releases leave support"),
            ("updates", "Updates")]  # fmt: skip
    head = "".join(f'<th scope="col">{span("bundled.col." + k, t)}</th>' for k, t in cols)
    out: List[str] = []
    for product in ("agent", "server"):
        out.append(
            f'<h3>{span("bundled.h_" + product, "What the " + PRODUCTS[product].lower() + " bundles")}</h3>'
        )
        out.append('<div class="matrix-wrap"><table class="matrix-table bundled">')
        out.append(f"<thead><tr>{head}</tr></thead><tbody>")
        out += _component_rows(data, product)
        out.append("</tbody></table></div>")
    out.append(f'<h3>{span("bundled.h_build", "Used only to build the packages")}</h3>')
    out.append('<div class="matrix-wrap"><table class="matrix-table bundled">')
    out.append(f'<thead><tr><th scope="col">{span("bundled.col.tool", "Tool")}</th>'
               f'<th scope="col">{span("bundled.col.used_for", "Used for")}</th></tr></thead><tbody>')  # fmt: skip
    for tool in data["build_tools"]:
        key = "bundled.t." + _key(tool["id"])
        out.append(f'<tr><th scope="row">{span(key + ".name", tool["name"])}</th>'
                   f"<td>{span(key + '.used', ' '.join(tool['used_for'].split()))}</td></tr>")  # fmt: skip
    out.append("</tbody></table></div>")
    return "\n".join(out)


def validate(data: Dict[str, Any]) -> List[str]:
    """What would make a table wrong or unrenderable."""
    errors = []
    for entry in data.get("components", []):
        if entry.get("product") not in PRODUCTS:
            errors.append(f"bundled {entry.get('id')}: product {entry.get('product')!r}")
        for plat in entry.get("platforms", []):
            if plat.get("os") not in OS_NAMES:
                errors.append(
                    f"bundled {entry.get('id')}: no display name for os {plat.get('os')!r} (add it to OS_NAMES)"
                )
        needed_by = entry.get("needed_by")
        for item in needed_by if isinstance(needed_by, list) else []:
            if str(item).split()[0] not in OS_NAMES:
                errors.append(
                    f"bundled {entry.get('id')}: no display name for {item!r} (add it to OS_NAMES)"
                )
    return errors
