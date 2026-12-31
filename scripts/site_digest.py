#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""One digest of everything the published site is built from.

deploy.yml runs every hour to pick up channels that publish after a release
(Launchpad, Copr, OBS, the Snap Store, Homebrew, winget).  Most hours nothing
changed, and each run still rebuilt the search index and 84 PDFs and
redeployed the same site.  The build now computes this digest once the staged
site holds this run's Download page, download/state.json and docs version,
and publishes it as site-digest.txt beside the site.  A scheduled run whose
digest equals the live one skips the rest of the build and the deploy; a
push, a release's dispatch or any other trigger always deploys.

What goes in: every staged file (path and bytes) and the commit the run
built (``--extra``), so a change to the build scripts, which are not staged,
still deploys.  What is left out: this file itself, and the two fields of
download/state.json that change on every run whatever happened (the run's
``generated`` time and each row's ``last_confirmed``).  The Download page's
"Every link checked on" date stays in, so the page is redeployed once a day
and that date stays true.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import List, Optional

DIGEST_NAME = "site-digest.txt"
STATE_PATH = "download/state.json"


def normalize_state(raw: bytes) -> bytes:
    """state.json without the per-run times; unparsable bytes as they are."""
    try:
        doc = json.loads(raw)
    except ValueError:
        return raw
    if not isinstance(doc, dict):
        return raw
    doc.pop("generated", None)
    rows = doc.get("rows")
    if isinstance(rows, dict):
        for row in rows.values():
            if isinstance(row, dict):
                row.pop("last_confirmed", None)
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()


def digest(root: Path, extra: str = "") -> str:
    """SHA-256 over ``extra`` and every file under ``root`` but the digest."""
    hasher = hashlib.sha256()
    hasher.update(b"extra\0" + extra.encode() + b"\0")
    files = sorted(
        (path.relative_to(root).as_posix(), path)
        for path in root.rglob("*")
        if path.is_file()
    )
    for rel, path in files:
        if rel == DIGEST_NAME:
            continue
        data = path.read_bytes()
        if rel == STATE_PATH:
            data = normalize_state(data)
        hasher.update(rel.encode() + b"\0" + str(len(data)).encode() + b"\0")
        hasher.update(data)
    return hasher.hexdigest()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root", type=Path, help="the staged site (_site)")
    parser.add_argument("--extra", default="", help="the commit the run built")
    parser.add_argument(
        "--write", action="store_true", help=f"also write ROOT/{DIGEST_NAME}"
    )
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        print(f"{args.root}: not a directory", file=sys.stderr)
        return 2
    value = digest(args.root, args.extra)
    if args.write:
        (args.root / DIGEST_NAME).write_text(value + "\n", encoding="utf-8")
    print(value)
    return 0


if __name__ == "__main__":
    sys.exit(main())
