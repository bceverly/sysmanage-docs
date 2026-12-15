#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""HTTP and version helpers shared by the release resolver
(current_release.py), the Download page builder (build_downloads.py) and the
docs version sync (docs_version_sync.py).

A service that does not answer (a timeout, a 5xx, DNS) raises Unreachable; a
definitive "not there" (404, 410, and 403 where a service uses it for absent
files) returns None.  The two are never confused: only a definitive answer
may drop something from a page.
"""

from __future__ import annotations

import datetime
import re
import urllib.error
import urllib.request
from typing import Dict, Iterable, List, Optional, Tuple

TIMEOUT = 30
AGENT = "sysmanage-docs-download-page"
VERSION_RE = re.compile(r"\d+(?:\.\d+){3}")
# 403 means "absent" for R2 and the package services, but "rate limited" for
# the GitHub API: callers of the API pass ABSENT_API instead.
ABSENT = (403, 404, 410)
ABSENT_API = (404, 410)


class Unreachable(Exception):
    """A service did not answer (timeout, 5xx, DNS, rate limit)."""


class Fetcher:
    """GETs with a cache; None for an absent answer, Unreachable otherwise."""

    def __init__(self) -> None:
        self.cache: Dict[Tuple[str, str, Tuple, Tuple], Optional[bytes]] = {}

    def get(self, url: str, headers: Optional[Dict[str, str]] = None,
            absent: Tuple[int, ...] = ABSENT) -> Optional[bytes]:  # fmt: skip
        key = ("GET", url, tuple(sorted((headers or {}).items())), absent)
        if key not in self.cache:
            self.cache[key] = self._get(url, headers or {}, absent, "GET")
        return self.cache[key]

    def exists(self, url: str) -> bool:
        """Whether a file answers, asked with HEAD: a package can be large."""
        key = ("HEAD", url, (), ABSENT)
        if key not in self.cache:
            self.cache[key] = self._get(url, {}, ABSENT, "HEAD")
        return self.cache[key] is not None

    @staticmethod
    def _get(url: str, headers: Dict[str, str], absent: Tuple[int, ...],
             method: str) -> Optional[bytes]:  # fmt: skip
        # https only: some URLs come from API answers (Launchpad links), and
        # urllib would also open file:// or ftp://.
        if not url.startswith("https://"):
            raise Unreachable(f"{url}: not an https URL")
        request = urllib.request.Request(url, method=method,
                                         headers={"User-Agent": AGENT, **headers})  # fmt: skip
        last = "no answer"
        for _attempt in range(3):
            try:
                # nosemgrep: dynamic-urllib-use-detected -- the scheme is checked to be https above
                with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # nosec B310  # https only, checked above
                    return response.read()
            except urllib.error.HTTPError as error:
                if error.code in absent:
                    return None
                last = f"HTTP {error.code}"
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                last = str(error)
        raise Unreachable(f"{url}: {last}")


def vkey(version: str) -> Tuple[int, ...]:
    """Sort key for a dotted version; unparseable text sorts first."""
    try:
        return tuple(int(p) for p in version.split("."))
    except (ValueError, AttributeError):
        return (-1,)


def is_older(version: str, than: str) -> bool:
    """Whether ``version`` sorts before ``than`` (dotted numbers; "?" and
    other unparseable text count as older)."""
    return vkey(version) < vkey(than)


def base_version(text: str) -> Optional[str]:
    match = VERSION_RE.search(text or "")
    return match.group(0) if match else None


def newest(versions: Iterable[Optional[str]]) -> Optional[str]:
    found = [v for v in versions if v and vkey(v) != (-1,)]
    return max(found, key=vkey) if found else None


def newest_first(versions: Iterable[Optional[str]]) -> List[str]:
    return sorted({v for v in versions if v and vkey(v) != (-1,)}, key=vkey, reverse=True)


def major_minor(version: str) -> str:
    return ".".join(version.split(".")[:2])


def now_utc() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def iso(moment: datetime.datetime) -> str:
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text: Optional[str]) -> Optional[datetime.datetime]:
    """An ISO-8601 time from GitHub, Launchpad or our own state; None if
    absent or unreadable."""
    if not text:
        return None
    try:
        moment = datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment


def earliest(*times: Optional[str]) -> Optional[str]:
    parsed = [t for t in (parse_time(x) for x in times) if t]
    return iso(min(parsed)) if parsed else None
