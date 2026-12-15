#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""What is actually shipped: the newest release on any official channel.

The mirror (repo.sysmanage.org) alone is not a safe answer: on 2026-12-15 it
still held server 3.16.0.20 and agent 3.16.0.18 while the Launchpad PPA had
3.16.1.3 and 3.16.1.4, because those release runs never published to R2.  So
each product is asked of every official channel that names its releases:

  github     GitHub releases of the product's repository (not drafts, not
             prereleases), with the time each was published; GITHUB_TOKEN
             (or GH_TOKEN) is used when set, anonymous otherwise
  launchpad  the Launchpad PPA's source publications (the Published ones are
             what it serves; the history gives publication times)
  mirror     the mirror's APT index

The current release is the newest X.Y.Z.W that at least one channel serves.
Every channel's own answer is reported, so a stuck channel is visible.  A
channel that does not answer is reported as such and left out; only when no
channel answers is there no answer.

    python3 scripts/current_release.py                  # report, both products
    python3 scripts/current_release.py --product server --major-minor
    python3 scripts/current_release.py --json

Exit status: 0 resolved; 2 no channel answered for a product asked about.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from release_fetch import (ABSENT_API, Fetcher, Unreachable, base_version, earliest,
                           major_minor, newest, newest_first)  # fmt: skip

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "data" / "downloads.yaml"
GITHUB_API = "https://api.github.com/repos/"
LAUNCHPAD = "https://api.launchpad.net/1.0/~bceverly/+archive/ubuntu/"
# GitHub pages through releases 100 at a time; three pages reach well past
# the versions the mirror keeps (it prunes to the last five).
GITHUB_PAGES = 3


@dataclass
class Resolution:
    """One product's answer: the version, and each channel's own answer."""

    product: str
    version: Optional[str] = None
    channels: Dict[str, dict] = field(default_factory=dict)
    # version -> the earliest time any channel says it was published
    published: Dict[str, str] = field(default_factory=dict)

    def released(self) -> List[str]:
        """Every version known to have been released, newest first."""
        known = set(self.published)
        for chan in self.channels.values():
            known.update(chan.get("versions", []))
        return newest_first(known)

    def as_dict(self) -> dict:
        return {"product": self.product, "version": self.version,
                "channels": self.channels, "published": self.published}  # fmt: skip


def github_releases(fetch: Fetcher, repo: str, token: Optional[str]) -> Dict[str, str]:
    """``{version: published_at}`` for the repository's real releases."""
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    found: Dict[str, str] = {}
    for page in range(1, GITHUB_PAGES + 1):
        body = fetch.get(f"{GITHUB_API}{repo}/releases?per_page=100&page={page}",
                         headers, absent=ABSENT_API)  # fmt: skip
        entries = json.loads(body or b"[]")
        for entry in entries:
            version = base_version(entry.get("tag_name", ""))
            if version and not entry.get("draft") and not entry.get("prerelease"):
                found[version] = entry.get("published_at") or entry.get("created_at") or ""
        if len(entries) < 100:
            break
    return found


def launchpad_sources(fetch: Fetcher, archive: str, source: str) -> Dict[str, dict]:
    """``{version: {"published": time, "serving": bool}}`` from the PPA's
    publication history (newest first; superseded ones give their time)."""
    query = urllib.parse.urlencode({
        "ws.op": "getPublishedSources", "source_name": source,
        "exact_match": "true", "ws.size": "75"})  # fmt: skip
    body = fetch.get(f"{LAUNCHPAD}{archive}?{query}")
    found: Dict[str, dict] = {}
    for entry in json.loads(body or b"{}").get("entries", []):
        version = base_version(entry.get("source_package_version", ""))
        if not version:
            continue
        seen = found.setdefault(version, {"published": None, "serving": False})
        seen["published"] = earliest(seen["published"], entry.get("date_published"))
        seen["serving"] = seen["serving"] or entry.get("status") == "Published"
    return found


def mirror_versions(fetch: Fetcher, url: str, package: str) -> List[str]:
    """The versions of ``package`` the mirror's APT index lists."""
    body = (fetch.get(url) or b"").decode(errors="replace")
    block = re.findall(rf"^Package: {re.escape(package)}\n(?:.+\n)*?Version: (\S+)", body, re.M)
    return newest_first(base_version(v) for v in block)


def _ask(resolution: Resolution, name: str, call) -> None:
    """Run one channel's question, recording its answer or its silence."""
    try:
        versions, serving, published = call()
    except Unreachable as error:
        resolution.channels[name] = {"newest": None, "versions": [], "error": str(error)}
        return
    resolution.channels[name] = {"newest": newest(serving), "versions": newest_first(versions),
                                 "error": None}  # fmt: skip
    for version, when in published.items():
        if when:
            resolution.published[version] = earliest(resolution.published.get(version), when)


def resolve(fetch: Fetcher, product: dict, mirror: str, token: Optional[str] = None) -> Resolution:
    """Ask every channel ``product["releases"]`` names; see the module doc."""
    spec = product.get("releases", {})
    resolution = Resolution(product["id"])
    if spec.get("github"):
        def ask_github():
            found = github_releases(fetch, spec["github"], token)
            return list(found), list(found), found
        _ask(resolution, "github", ask_github)
    if spec.get("launchpad"):
        def ask_launchpad():
            lp = spec["launchpad"]
            found = launchpad_sources(fetch, lp["archive"], lp["source"])
            serving = [v for v, s in found.items() if s["serving"]]
            return list(found), serving, {v: s["published"] for v, s in found.items()}
        _ask(resolution, "launchpad", ask_launchpad)
    if spec.get("mirror"):
        def ask_mirror():
            found = mirror_versions(fetch, f"{mirror}/{spec['mirror']}", product["package"])
            return found, found, {}
        _ask(resolution, "mirror", ask_mirror)
    resolution.version = newest(c["newest"] for c in resolution.channels.values())
    return resolution


def load_products(data: Optional[dict] = None) -> dict:
    data = data or yaml.safe_load(DATA.read_text(encoding="utf-8"))
    return {p["id"]: p for p in data["products"]}


def github_token() -> Optional[str]:
    return os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or None


def resolve_all(fetch: Optional[Fetcher] = None, data: Optional[dict] = None,
                ids: Optional[List[str]] = None) -> Dict[str, Resolution]:  # fmt: skip
    data = data or yaml.safe_load(DATA.read_text(encoding="utf-8"))
    fetch = fetch or Fetcher()
    products = load_products(data)
    return {pid: resolve(fetch, products[pid], data["repository"], github_token())
            for pid in (ids or list(products))}  # fmt: skip


def report(resolution: Resolution) -> List[str]:
    lines = [f"{resolution.product}: current release {resolution.version or 'UNKNOWN'}"]
    for name, chan in resolution.channels.items():
        if chan["error"]:
            lines.append(f"  {name:<10} did not answer ({chan['error']})")
            continue
        behind = ""
        if resolution.version and chan["newest"] != resolution.version:
            behind = f"  <- behind {resolution.version}"
        lines.append(f"  {name:<10} serves {chan['newest'] or 'nothing'}{behind}")
    return lines


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--product", choices=["server", "agent"], action="append")
    parser.add_argument("--json", action="store_true", help="print the answers as JSON")
    parser.add_argument("--major-minor", action="store_true",
                        help="print only X.Y of the (first) product's current release")  # fmt: skip
    args = parser.parse_args(argv)
    ids = args.product or (["server"] if args.major_minor else None)
    answers = resolve_all(ids=ids)
    if args.json:
        print(json.dumps({k: v.as_dict() for k, v in answers.items()}, indent=2, sort_keys=True))
    elif args.major_minor:
        first = next(iter(answers.values()))
        if first.version:
            print(major_minor(first.version))
    else:
        for resolution in answers.values():
            print("\n".join(report(resolution)))
    return 0 if all(r.version for r in answers.values()) else 2


if __name__ == "__main__":
    sys.exit(main())
