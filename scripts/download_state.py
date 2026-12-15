#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""The Download page's memory, and when a row counts as late.

Every deploy publishes what it confirmed as https://sysmanage.org/download/
state.json and reads the previous one back first.  Per row (product, family,
release, processor and channel) it keeps the version linked, its URL and
checksum, when each version was first seen there and when the row was last
confirmed.  A row whose service does not answer keeps that entry instead of
leaving the page; only a definitive "not there" drops it.

Lag is measured from when a release was published, never in calendar days:
a monthly release is not late a week after the last one.  A row that lacks
a release V newer than what it shows is late by ``now - published(V)``, V
being the OLDEST release it lacks (a stuck row cannot hide behind a stream of
newer releases).  published(V) is the GitHub release time, else the earliest
time any channel published it.  What is "late" is learned per channel and
processor: the median time from a release's publication to the row's first
sighting of it, over the last HISTORY releases, times three, held between 24
hours and 7 days; 48 hours until there is history.  A version a row already
had when it was first recorded (the baseline) is never a measurement.
"""

from __future__ import annotations

import datetime
import json
import statistics
from typing import Dict, Iterable, List, Optional, Tuple

from release_fetch import is_older, iso, newest_first, parse_time, vkey

SCHEMA = 1
HISTORY = 5           # releases the learned delay is taken over
KEEP_SEEN = 10        # first_seen entries kept per row
DEFAULT = datetime.timedelta(hours=48)
FLOOR = datetime.timedelta(hours=24)
CEILING = datetime.timedelta(days=7)
MIRROR = "repo.sysmanage.org"


def empty() -> dict:
    return {"schema": SCHEMA, "rows": {}, "published": {}, "current": {}}


def parse(raw: Optional[bytes]) -> dict:
    """A state document, or an empty one for nothing or a bad document."""
    try:
        doc = json.loads(raw or b"{}")
    except ValueError:
        return empty()
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        return empty()
    for name, kind in (("rows", dict), ("published", dict), ("current", dict)):
        if not isinstance(doc.get(name), kind):
            doc[name] = {}
    return doc


class Book:
    """This run's rows, built on the previous run's."""

    def __init__(self, previous: dict, now: datetime.datetime) -> None:
        self.previous = previous
        self.now = now
        self.rows: Dict[str, dict] = {}
        self.dropped: Dict[str, str] = {}      # key -> why (definitive)
        self.kept: Dict[str, str] = {}         # key -> why (service silent)
        self.unchecked: set = set()            # deliberately not checked
        self.expected: set = set()             # every key the data names

    def confirm(self, key: str, entry: dict) -> dict:
        """A row checked this run; ``entry`` holds at least its version."""
        self.expected.add(key)
        old = self.previous.get("rows", {}).get(key)
        seen = dict((old or {}).get("first_seen", {}))
        version = entry["version"]
        if version not in seen:
            seen[version] = iso(self.now)
        keep = newest_first(seen)[:KEEP_SEEN]
        row = dict(entry, first_seen={v: seen[v] for v in keep}, last_confirmed=iso(self.now))
        # The version a row had when first recorded says nothing about how
        # long its builder takes: it may have been there for weeks.
        row["baseline"] = old.get("baseline") if old else version
        self.rows[key] = row
        return row

    def keep(self, key: str, why: str) -> Optional[dict]:
        """The service did not answer: the last confirmed entry stays."""
        self.expected.add(key)
        old = self.previous.get("rows", {}).get(key)
        if old is None:
            return None
        self.rows[key] = dict(old)
        self.kept[key] = why
        return self.rows[key]

    def drop(self, key: str, why: str) -> None:
        self.expected.add(key)
        self.dropped[key] = why

    def kept_with_prefix(self, prefix: str, why: str) -> List[Tuple[str, dict]]:
        """Keep every previous row under ``prefix`` (a silent channel)."""
        found = []
        for key in sorted(self.previous.get("rows", {})):
            if key.startswith(prefix):
                row = self.keep(key, why)
                if row:
                    found.append((key, row))
        return found

    def lost(self) -> List[str]:
        """Rows the last good run had that this one would lose without a
        definitive reason: the page must not be published."""
        before = {k for k, r in self.previous.get("rows", {}).items() if r.get("kind") != "mirror"}
        gone = before - set(self.rows) - set(self.dropped) - self.unchecked
        return sorted(k for k in gone if k in self.expected)

    def document(self, current: Dict[str, str], published: Dict[str, Dict[str, str]]) -> dict:
        return {"schema": SCHEMA, "generated": iso(self.now), "current": current,
                "published": published, "rows": self.rows}  # fmt: skip


def merge_published(old: Dict[str, str], new: Dict[str, str]) -> Dict[str, str]:
    out = dict(old)
    for version, when in new.items():
        a, b = parse_time(out.get(version)), parse_time(when)
        if b and (a is None or b < a):
            out[version] = iso(b)
    return out


def published_time(version: str, published: Dict[str, str], rows: Iterable[dict]
                   ) -> Optional[datetime.datetime]:  # fmt: skip
    """When ``version`` was released: its recorded publication, else the
    earliest any row saw it."""
    when = parse_time(published.get(version))
    if when:
        return when
    seen = [parse_time(r.get("first_seen", {}).get(version)) for r in rows]
    seen = [s for s in seen if s]
    return min(seen) if seen else None


def oldest_missing(version: str, released: Iterable[str], ceiling: Optional[str] = None) -> Optional[str]:
    """The oldest release newer than ``version`` (and not newer than
    ``ceiling``, when given)."""
    newer = [v for v in released if is_older(version, v) and (ceiling is None or not is_older(ceiling, v))]
    return min(newer, key=vkey) if newer else None


def learned_delay(group: List[dict], published: Dict[str, str], all_rows: List[dict]
                  ) -> Optional[datetime.timedelta]:  # fmt: skip
    """Median publish-to-first-sighting time over the group's last HISTORY
    releases (baselines excluded); None without history."""
    by_version: Dict[str, List[float]] = {}
    for row in group:
        for version, when in row.get("first_seen", {}).items():
            if version == row.get("baseline"):
                continue
            start, seen = published_time(version, published, all_rows), parse_time(when)
            if start and seen:
                by_version.setdefault(version, []).append(max(0.0, (seen - start).total_seconds()))
    recent = newest_first(by_version)[:HISTORY]
    delays = [d for v in recent for d in by_version[v]]
    return datetime.timedelta(seconds=statistics.median(delays)) if delays else None


def threshold(delay: Optional[datetime.timedelta]) -> datetime.timedelta:
    if delay is None:
        return DEFAULT
    return min(CEILING, max(FLOOR, delay * 3))


def group_of(row: dict) -> Tuple[str, str]:
    return (row.get("channel", ""), row.get("processor", ""))


def late_rows(state: dict, released: Dict[str, List[str]], mirror: Dict[str, Optional[str]],
              now: datetime.datetime, skip: Iterable[str] = ()) -> Tuple[List[dict], List[str]]:  # fmt: skip
    """``(late, settled)``: each late row with its lag and limit, and the
    keys checked and not late.  A row on the mirror is compared only with
    releases the mirror itself has: when the whole mirror is behind, the
    mirror's own alert says so, not one alert per file."""
    rows = state.get("rows", {})
    every = list(rows.values())
    groups: Dict[Tuple[str, str], List[dict]] = {}
    for row in every:
        groups.setdefault(group_of(row), []).append(row)
    late, settled = [], []
    for key, row in sorted(rows.items()):
        if key in skip or row.get("kind") == "mirror":
            continue
        product = key.split("|", 1)[0]
        published = state.get("published", {}).get(product, {})
        ceiling = mirror.get(product) if row.get("channel") == MIRROR else None
        missing = oldest_missing(row["version"], released.get(product, []), ceiling)
        start = published_time(missing, published, every) if missing else None
        limit = threshold(learned_delay(groups[group_of(row)], published, every))
        if start and now - start > limit:
            late.append({"key": key, "row": row, "missing": missing, "lag": now - start, "limit": limit})
        else:
            settled.append(key)
    return late, settled


def mirror_lag(state: dict, product: str, mirror_version: Optional[str], released: List[str],
               now: datetime.datetime) -> Optional[dict]:  # fmt: skip
    """The mirror itself behind the newest release beyond the same rule."""
    if not mirror_version:
        return None
    published = state.get("published", {}).get(product, {})
    every = list(state.get("rows", {}).values())
    missing = oldest_missing(mirror_version, released)
    start = published_time(missing, published, every) if missing else None
    own = [r for r in every if r.get("kind") == "mirror" and r.get("product") == product]
    limit = threshold(learned_delay(own, published, every))
    if start and now - start > limit:
        return {"product": product, "version": mirror_version, "missing": missing,
                "newest": released[0] if released else missing, "lag": now - start, "limit": limit}  # fmt: skip
    return None


def hours(delta: datetime.timedelta) -> str:
    return f"{delta.total_seconds() / 3600:.0f} h"
