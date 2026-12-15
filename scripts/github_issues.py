#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Keep the docs' automatic GitHub issues in step with what a run found.

The deploy writes what it found as an alerts file (build_downloads.py
--alerts-out, docs_version_sync.py --alerts-out); its issues job runs this
with GITHUB_TOKEN (``issues: write`` on that job only):

    python3 scripts/github_issues.py --alerts download-alerts.json [--alerts ...]

An alerts file is ``{"groups": [{"prefix", "wanted": {title: body},
"settled": [title, ...]}]}``.  Within a group every wanted issue is opened,
or its body updated when one with the same title is already open (never a
duplicate); an open issue whose title starts with the prefix and is listed
as settled -- the problem was checked this run and is gone -- is closed with
a comment.  An issue about something not checked this run (its service did
not answer) is left alone.  At most MAX_NEW issues are opened per run, so a
failure everywhere cannot flood the tracker; the rest are printed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

API = "https://api.github.com"
MAX_NEW = 10
# The answer to one request: (HTTP status, decoded JSON or None).
Request = Callable[[str, str, Optional[dict]], Tuple[int, object]]


def http_request(token: str) -> Request:
    def call(method: str, url: str, body: Optional[dict]) -> Tuple[int, object]:
        if not url.startswith("https://"):
            raise ValueError(f"{url}: not an https URL")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "sysmanage-docs-issues"})  # fmt: skip
        try:
            # nosemgrep: dynamic-urllib-use-detected -- the scheme is checked to be https above
            with urllib.request.urlopen(req, timeout=30) as response:  # nosec B310  # https only
                raw = response.read()
                return response.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            return error.code, None
    return call


class Issues:
    """The open issues of one repository, by title."""

    def __init__(self, repo: str, request: Request) -> None:
        self.repo, self.request = repo, request
        self._open: Optional[Dict[str, dict]] = None
        self.created = 0
        self.log: List[str] = []

    def open_issues(self) -> Dict[str, dict]:
        if self._open is None:
            self._open = {}
            for page in range(1, 11):
                status, items = self.request(
                    "GET", f"{API}/repos/{self.repo}/issues?state=open&per_page=100&page={page}", None)
                if status != 200 or not isinstance(items, list):
                    raise RuntimeError(f"listing issues answered HTTP {status}")
                for item in items:
                    if "pull_request" not in item:
                        self._open.setdefault(item["title"], item)
                if len(items) < 100:
                    break
        return self._open

    def ensure(self, title: str, body: str) -> str:
        """Open the issue, or bring an open one's body up to date."""
        existing = self.open_issues().get(title)
        if existing is not None:
            if (existing.get("body") or "").strip() == body.strip():
                return "unchanged"
            self.request("PATCH", f"{API}/repos/{self.repo}/issues/{existing['number']}", {"body": body})
            existing["body"] = body
            return "updated"
        if self.created >= MAX_NEW:
            self.log.append(f"not opened (limit of {MAX_NEW} new issues a run): {title}")
            return "deferred"
        status, item = self.request("POST", f"{API}/repos/{self.repo}/issues",
                                    {"title": title, "body": body})  # fmt: skip
        if status not in (200, 201) or not isinstance(item, dict):
            raise RuntimeError(f"opening {title!r} answered HTTP {status}")
        self.created += 1
        self.open_issues()[title] = item
        return "created"

    def close(self, title: str, comment: str) -> bool:
        existing = self.open_issues().get(title)
        if existing is None:
            return False
        number = existing["number"]
        self.request("POST", f"{API}/repos/{self.repo}/issues/{number}/comments", {"body": comment})
        self.request("PATCH", f"{API}/repos/{self.repo}/issues/{number}",
                     {"state": "closed", "state_reason": "completed"})  # fmt: skip
        del self.open_issues()[title]
        return True

    def sync(self, prefix: str, wanted: Dict[str, str], settled: Iterable[str]) -> Dict[str, List[str]]:
        done: Dict[str, List[str]] = {}
        for title, body in sorted(wanted.items()):
            done.setdefault(self.ensure(title, body), []).append(title)
        settled = set(settled) - set(wanted)
        for title in sorted(t for t in list(self.open_issues()) if t.startswith(prefix)):
            if title in settled and self.close(title, "Resolved: the deploy's check found it fixed."):
                done.setdefault("closed", []).append(title)
        return done


def run(alert_files: List[Path], issues: Issues) -> int:
    for path in alert_files:
        doc = json.loads(path.read_text(encoding="utf-8"))
        for group in doc.get("groups", []):
            done = issues.sync(group["prefix"], group.get("wanted", {}), group.get("settled", []))
            for action, titles in sorted(done.items()):
                for title in titles:
                    print(f"{action}: {title}")
    for line in issues.log:
        print(f"WARNING: {line}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--alerts", type=Path, action="append", required=True)
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    args = parser.parse_args(argv)
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token or not args.repo:
        print("GITHUB_TOKEN and --repo (or GITHUB_REPOSITORY) are needed", file=sys.stderr)
        return 1
    files = [p for p in args.alerts if p.exists()]
    for missing in set(args.alerts) - set(files):
        print(f"WARNING: {missing} was not written by the deploy; nothing to do for it")
    return run(files, Issues(args.repo, http_request(token)))


if __name__ == "__main__":
    sys.exit(main())
