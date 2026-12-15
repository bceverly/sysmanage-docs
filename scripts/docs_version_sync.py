#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Make the docs name the release that actually shipped.

Three places say which release the docs describe: DOCS_VERSION in
assets/js/components.js (the "Describes SysManage X.Y" tag on every docs
page), the docs home's sentence (docs/index.html and every locale's
docs.landing.version: only the number inside <strong> changes) and the
"(current)" marker on a release-notes heading (docs/release-notes.html and
every locale's docs.releases.h_*).  This sets all three to the X.Y of the
current release (scripts/current_release.py: the newest release any
official channel serves), or to --version.

The marker moves to the heading for that X.Y, which loses any "(in
development)" marker; other headings keep theirs.  When no heading names
that X.Y, the version is still set, no heading is invented, the marker stays
where it is, and the alerts file asks for an issue "Release notes missing
for X.Y" (closed once the heading exists).

    python3 scripts/docs_version_sync.py --root _site --alerts-out FILE  # deploy
    python3 scripts/docs_version_sync.py --stamp       # make docs-version-sync
    python3 scripts/docs_version_sync.py --version 3.16 --dry-run

--stamp is for the source tree: each changed locale key gets its English
hash recorded and its values accepted in the translation ledger, since only
a number or the per-language marker below moved (both already reviewed).

Exit status: 0 done (or nothing to do); 2 the current release could not be
found (no channel answered) and nothing was changed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

REPO = Path(__file__).resolve().parent.parent
NOTES = Path("docs/release-notes.html")
HOME = Path("docs/index.html")
SCRIPT = Path("assets/js/components.js")
LOCALES = Path("assets/locales")
ISSUE_PREFIX = "Release notes missing for "

# Each language's own "(current)" marker and its "(in development)" markers,
# exactly as the release-notes headings carry them (with the space or the
# full-width parenthesis each language uses).  OLD_CURRENT lists earlier
# wordings of the current marker, removed wherever they are.
MARKERS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "ar": (" (الحالي)", (" (قيد التطوير)",)),
    "de": (" (aktuell)", (" (in Entwicklung)",)),
    "en": (" (current)", (" (in development)",)),
    "es": (" (actual)", (" (en desarrollo)",)),
    "fr": (" (actuelle)", (" (en développement)",)),
    "hi": (" (वर्तमान)", (" (विकासाधीन)",)),
    "it": (" (attuale)", (" (in sviluppo)",)),
    "ja": ("（現行版）", ("（開発中）", " (開発中)")),
    "ko": (" (현재)", (" (개발 중)",)),
    "nl": (" (huidig)", (" (in ontwikkeling)",)),
    "pt": (" (atual)", (" (em desenvolvimento)",)),
    "ru": (" (текущее)", (" (в разработке)",)),
    "zh_CN": ("（当前）", ("（开发中）",)),
    "zh_TW": ("（目前）", ("（開發中）",)),
}
OLD_CURRENT: Dict[str, Tuple[str, ...]] = {"ja": ("（現在の状態）",)}

HEADING = re.compile(r'(<h2 data-i18n="(docs\.releases\.h_\w+)">)([^<]*)(</h2>)')
LANDING = re.compile(r'(data-i18n="docs\.landing\.version"[^>]*>.*?<strong>)(\d+\.\d+)(</strong>)', re.S)
STRONG = re.compile(r"(<strong>\s*)(\d+\.\d+)(\s*</strong>)")
DOCS_VERSION = re.compile(r"(const DOCS_VERSION = ')(\d+\.\d+)(';)")


def _strip(text: str, marker: str) -> str:
    return re.sub(r"\s*" + re.escape(marker.strip()) + r"\s*$", "", text)


def heading_version(text: str) -> Optional[str]:
    """The X.Y a heading is for: "3.16 -- ..." (not "3.5 and 3.6 -- ...")."""
    match = re.match(r"\s*(\d+\.\d+) --", text)
    return match.group(1) if match else None


def mark(text: str, lang: str, target: bool) -> str:
    """One heading with the current marker on (target) or off."""
    current, developing = MARKERS[lang]
    for marker in (current,) + OLD_CURRENT.get(lang, ()):
        text = _strip(text, marker)
    if not target:
        return text
    for marker in developing:
        text = _strip(text, marker)
    return text + current


def heading_key(notes_html: str, xy: str) -> Optional[str]:
    for _open, key, text, _close in HEADING.findall(notes_html):
        if heading_version(text) == xy:
            return key
    return None


def sync_notes_html(notes_html: str, xy: str) -> str:
    """Move the English marker; unchanged when no heading names ``xy``."""
    if heading_key(notes_html, xy) is None:
        return notes_html
    return HEADING.sub(lambda m: m.group(1) + mark(m.group(3), "en", heading_version(m.group(3)) == xy)
                       + m.group(4), notes_html)  # fmt: skip


def sync_locale(doc: dict, lang: str, xy: str, key: Optional[str]) -> List[str]:
    """Change one locale in place; returns the dotted keys changed."""
    changed = []
    landing = doc.get("docs", {}).get("landing", {})
    if "version" in landing:
        new = STRONG.sub(lambda m: m.group(1) + xy + m.group(3), landing["version"])
        if new != landing["version"]:
            landing["version"], changed = new, changed + ["docs.landing.version"]
    releases = doc.get("docs", {}).get("releases", {})
    if key and lang in MARKERS:
        leaf = key.rsplit(".", 1)[-1]
        for name, text in releases.items():
            if not name.startswith("h_") or not isinstance(text, str):
                continue
            new = mark(text, lang, name == leaf)
            if new != text:
                releases[name], changed = new, changed + [f"docs.releases.{name}"]
    return changed


def _rewrite(path: Path, pattern: re.Pattern, xy: str) -> bool:
    text = path.read_text(encoding="utf-8")
    new = pattern.sub(lambda m: m.group(1) + xy + m.group(3), text, count=1)
    if new != text:
        path.write_text(new, encoding="utf-8")
    return new != text


def apply(root: Path, xy: str, dry_run: bool = False) -> Tuple[List[str], Optional[str], Dict[str, List[str]]]:
    """Set ``root``'s docs to ``xy``.  Returns (files changed, the heading
    key for xy or None, {lang: keys changed})."""
    notes_path = root / NOTES
    notes = notes_path.read_text(encoding="utf-8")
    key = heading_key(notes, xy)
    files: List[str] = []
    new_notes = sync_notes_html(notes, xy)
    if new_notes != notes:
        files.append(str(NOTES))
        if not dry_run:
            notes_path.write_text(new_notes, encoding="utf-8")
    for rel, pattern in ((HOME, LANDING), (SCRIPT, DOCS_VERSION)):
        text = (root / rel).read_text(encoding="utf-8")
        if pattern.sub(lambda m: m.group(1) + xy + m.group(3), text, count=1) != text:
            files.append(str(rel))
            if not dry_run:
                _rewrite(root / rel, pattern, xy)
    keys: Dict[str, List[str]] = {}
    for path in sorted((root / LOCALES).glob("[!.]*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        changed = sync_locale(doc, path.stem, xy, key)
        if changed:
            keys[path.stem] = changed
            files.append(str(path.relative_to(root)))
            if not dry_run:
                path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return files, key, keys


def stamp(keys: Dict[str, List[str]]) -> None:
    """Record the changed keys' English hashes and accept their values."""
    sys.path.insert(0, str(REPO / "scripts"))
    import i18n_hashes
    import i18n_strict
    import i18n_verify

    base = REPO / LOCALES
    flats = {p.stem: i18n_strict.flatten(json.loads(p.read_text(encoding="utf-8")))
             for p in sorted(base.glob("[!.]*.json"))}  # fmt: skip
    every = sorted({k for changed in keys.values() for k in changed})
    i18n_hashes.record_translated(base, flats["en"], flats, {k: list(flats) for k in every})
    decisions = [{"lang": lang, "key": k, "reason": "docs-version-sync: release number or marker moved"}
                 for lang in flats if lang != "en" for k in every]  # fmt: skip
    if decisions:
        i18n_verify.do_accept_many(decisions, i18n_verify.strict.Allow(i18n_verify.strict.ALLOW_FILE))


def alerts(xy: str, key: Optional[str]) -> dict:
    title = f"{ISSUE_PREFIX}{xy}"
    if key:
        return {"groups": [{"prefix": ISSUE_PREFIX, "wanted": {}, "settled": [title]}]}
    body = (f"SysManage {xy} is published on an official channel (see the deploy log of "
            f"scripts/current_release.py), but docs/release-notes.html has no heading for it.\n\n"
            f"The docs already say {xy} everywhere else.  Add a `docs.releases.h_...` section "
            f"\"{xy} -- ...\" with its translations; the next deploy marks it (current) and closes "
            f"this issue.")  # fmt: skip
    return {"groups": [{"prefix": ISSUE_PREFIX, "wanted": {title: body}, "settled": []}]}


def shipped_major_minor() -> Optional[str]:
    sys.path.insert(0, str(REPO / "scripts"))
    from current_release import report, resolve_all
    from release_fetch import major_minor

    answer = resolve_all(ids=["server"])["server"]
    print("\n".join(report(answer)))
    return major_minor(answer.version) if answer.version else None


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--root", type=Path, default=REPO, help="the tree to change (deploy: _site)")
    parser.add_argument("--version", help="X.Y to set instead of the current release's")
    parser.add_argument("--dry-run", action="store_true", help="say what would change")
    parser.add_argument("--stamp", action="store_true",
                        help="source tree: record hashes and accept the changed values")  # fmt: skip
    parser.add_argument("--alerts-out", type=Path, help="write the release-notes issue alert here")
    args = parser.parse_args(argv)
    xy = args.version or shipped_major_minor()
    if not xy or not re.fullmatch(r"\d+\.\d+", xy):
        print("WARNING: the current release could not be found; nothing changed")
        return 2
    files, key, keys = apply(args.root, xy, args.dry_run)
    if key is None:
        print(f"WARNING: release-notes.html has no heading for {xy}: the version is set, "
              "the (current) marker stays where it is")  # fmt: skip
    for name in files:
        print(f"  {'would change' if args.dry_run else 'changed'} {name}")
    if args.stamp and keys and not args.dry_run:
        stamp(keys)
    if args.alerts_out:
        args.alerts_out.write_text(json.dumps(alerts(xy, key), indent=2) + "\n", encoding="utf-8")
    print(f"[OK] the docs describe SysManage {xy}" + (" (nothing to change)" if not files else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
