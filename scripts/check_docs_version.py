#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""The version the docs name must be the release that shipped.

``docs/index.html`` says "These pages describe SysManage <strong>X.Y</strong>"
and said 3.12 well after 3.15 shipped (Bryan, 2026-11-23): nothing checked
it.  Three places name the release (docs_version_sync.py): DOCS_VERSION in
assets/js/components.js, the docs home's sentence in every language, and
the release-notes heading marked "(current)" in every language.

Always: the three agree, exactly one heading is marked current in English
and in every locale (the same heading).  With the network: they name the
X.Y of the current release (current_release.py: the newest release any
official channel serves).  A service that does not answer only warns -- the
offline checks still run -- so a build never fails because GitHub or
Launchpad is down.  A shipped X.Y with no release-notes heading yet warns
too (the deploy opens an issue for it); the version itself must match.

    python3 scripts/check_docs_version.py             # make docs-version
    python3 scripts/check_docs_version.py --offline

Fix: ``make docs-version-sync``.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import List, Optional

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import docs_version_sync as dvs  # noqa: E402

CURRENT = re.compile(r'data-i18n="docs\.releases\.(h_\w+)">(\d+\.\d+)\b[^<]*\(current\)')
HOME = re.compile(r'data-i18n="docs\.landing\.version"[^>]*>.*?<strong>(\d+\.\d+)</strong>', re.S)
NAMED = re.compile(r"<strong>\s*(\d+\.\d+)\s*</strong>")


def locale_problems(xy: str, key: str) -> List[str]:
    problems = []
    for path in sorted((REPO / dvs.LOCALES).glob("[!.]*.json")):
        doc = json.loads(path.read_text(encoding="utf-8")).get("docs", {})
        named = NAMED.findall(doc.get("landing", {}).get("version", ""))
        if named != [xy]:
            problems.append(f"{path.name} docs.landing.version names {named or 'no version'}")
        marker = dvs.MARKERS.get(path.stem, ("(current)",))[0].strip()
        marked = sorted(k for k, v in doc.get("releases", {}).items()
                        if k.startswith("h_") and isinstance(v, str) and v.rstrip().endswith(marker))  # fmt: skip
        if marked != [key]:
            problems.append(f"{path.name} marks {marked or 'no heading'} {marker}, not {key}")
    return problems


def consistency() -> "tuple[Optional[str], List[str]]":
    """(the X.Y the docs name, problems) from the source alone.  DOCS_VERSION
    leads; the home sentence must agree, and the marked heading must be the
    one for it when there is one (a release whose notes are not written yet
    leaves the marker on the last one, with a warning)."""
    tag = dvs.DOCS_VERSION.search((REPO / dvs.SCRIPT).read_text(encoding="utf-8"))
    if not tag:
        return None, ["assets/js/components.js has no DOCS_VERSION"]
    xy = tag.group(2)
    notes = (REPO / dvs.NOTES).read_text(encoding="utf-8")
    found = CURRENT.findall(notes)
    if len(found) != 1:
        return xy, [f"release-notes.html must mark exactly one release (current); found {found}"]
    key, marked = found[0]
    problems = []
    if marked != xy:
        if dvs.heading_key(notes, xy):
            problems.append(f"release-notes.html marks {marked} (current), not {xy}")
        else:
            print(f"WARNING: release-notes.html has no heading for {xy} yet; {marked} keeps (current)")
    home = HOME.search((REPO / dvs.HOME).read_text(encoding="utf-8"))
    if not home or home.group(1) != xy:
        problems.append(f"docs/index.html names {home.group(1) if home else 'no version'}")
    return xy, problems + locale_problems(xy, key)


def shipped() -> Optional[str]:
    """X.Y of the current server release, or None (with a warning) when no
    channel answers."""
    try:
        from current_release import resolve_all
        from release_fetch import major_minor
        answer = resolve_all(ids=["server"])["server"]
    except Exception as error:  # pylint: disable=broad-except  # never fail on a service
        print(f"WARNING: could not ask for the current release ({error}); offline checks only")
        return None
    for name, chan in answer.channels.items():
        if chan["error"]:
            print(f"WARNING: {name} did not answer: {chan['error']}")
    if not answer.version:
        print("WARNING: no channel named a current release; offline checks only")
        return None
    return major_minor(answer.version)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--offline", action="store_true", help="consistency checks only")
    args = parser.parse_args(argv)
    current, problems = consistency()
    target = None if args.offline else shipped()
    if target and current and target != current:
        problems.append(f"the docs describe {current}, but {target} has shipped")
    if problems:
        print(f"FAIL: the docs must describe the current release, {target or current}:")
        for line in problems:
            print("  " + line)
        print("Fix: run `make docs-version-sync` (it sets DOCS_VERSION, the docs home sentence")
        print("in every language and the release-notes (current) marker, then records the")
        print("translations), and add a release-notes section if the release has none.")
        return 1
    print(f"[OK] the docs describe the current release ({target or current}"
          f"{'' if target else ', checked offline'})")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
