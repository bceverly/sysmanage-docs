# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Lag is measured from publication, and "late" is learned per channel."""

import datetime

import download_state as ds
from release_fetch import iso

NOW = datetime.datetime(2026, 12, 15, 12, 0, tzinfo=datetime.timezone.utc)


def ago(**kwargs):
    return iso(NOW - datetime.timedelta(**kwargs))


def row(version, channel="Fedora Copr", processor="x86_64", seen=None, baseline=None):
    return {"kind": "channel", "channel": channel, "processor": processor, "version": version,
            "first_seen": seen or {version: ago(days=40)}, "baseline": baseline, "title": "t"}


def state(rows, published):
    return {"schema": 1, "rows": rows, "published": {"server": published}}


def late_keys(st, released, mirror=None):
    late, _settled = ds.late_rows(st, {"server": released}, {"server": mirror}, NOW)
    return [item["key"] for item in late]


# -- monthly cadence ------------------------------------------------------------

def test_one_version_behind_a_release_published_yesterday_is_not_late():
    st = state({"server|a": row("3.15.0.0", baseline="3.15.0.0")},
               {"3.16.0.0": ago(days=1), "3.15.0.0": ago(days=31)})
    assert late_keys(st, ["3.16.0.0", "3.15.0.0"]) == []


def test_one_version_behind_a_release_published_ten_days_ago_is_late():
    st = state({"server|a": row("3.15.0.0", baseline="3.15.0.0")},
               {"3.16.0.0": ago(days=10), "3.15.0.0": ago(days=40)})
    assert late_keys(st, ["3.16.0.0", "3.15.0.0"]) == ["server|a"]


def test_the_oldest_missing_release_sets_the_lag():
    # A stream of fresh releases must not hide a row stuck for days.
    st = state({"server|a": row("3.16.0.1", baseline="3.16.0.1")},
               {"3.16.0.2": ago(days=4), "3.16.0.3": ago(hours=2), "3.16.0.1": ago(days=5)})
    late, _ = ds.late_rows(st, {"server": ["3.16.0.3", "3.16.0.2", "3.16.0.1"]}, {}, NOW)
    assert late[0]["missing"] == "3.16.0.2"
    assert late[0]["lag"] > datetime.timedelta(days=3)


def test_up_to_date_row_is_settled():
    st = state({"server|a": row("3.16.0.0")}, {"3.16.0.0": ago(days=3)})
    late, settled = ds.late_rows(st, {"server": ["3.16.0.0"]}, {}, NOW)
    assert late == [] and settled == ["server|a"]


def test_publication_falls_back_to_the_first_sighting_on_any_channel():
    other = row("3.16.0.0", channel="Launchpad PPA", seen={"3.16.0.0": ago(days=3)})
    st = state({"server|a": row("3.15.0.0", baseline="3.15.0.0"), "server|b": other}, {})
    assert late_keys(st, ["3.16.0.0", "3.15.0.0"]) == ["server|a"]


# -- learned thresholds -----------------------------------------------------------

def history(delays_hours, channel="Launchpad PPA", processor="riscv64"):
    """A row whose last releases each arrived ``d`` hours after publication."""
    seen, published = {}, {}
    for i, delay in enumerate(delays_hours):
        version = f"3.16.0.{i + 1}"
        published[version] = ago(days=30 - i)
        seen[version] = iso(NOW - datetime.timedelta(days=30 - i) + datetime.timedelta(hours=delay))
    return row(f"3.16.0.{len(delays_hours)}", channel, processor, seen, baseline="3.16.0.0"), published


def test_no_history_means_48_hours():
    assert ds.threshold(None) == datetime.timedelta(hours=48)


def test_learned_threshold_is_three_times_the_median():
    r, published = history([20, 18, 22])
    delay = ds.learned_delay([r], published, [r])
    assert delay == datetime.timedelta(hours=20)
    assert ds.threshold(delay) == datetime.timedelta(hours=60)


def test_threshold_is_held_between_a_day_and_a_week():
    assert ds.threshold(datetime.timedelta(hours=1)) == datetime.timedelta(hours=24)
    assert ds.threshold(datetime.timedelta(days=3)) == datetime.timedelta(days=7)


def test_only_the_last_releases_count():
    r, published = history([200, 200, 200, 1, 1, 1, 1, 1])
    assert ds.learned_delay([r], published, [r]) == datetime.timedelta(hours=1)


def test_the_baseline_is_not_a_measurement():
    r = row("3.16.0.0", seen={"3.16.0.0": ago(days=1)}, baseline="3.16.0.0")
    assert ds.learned_delay([r], {"3.16.0.0": ago(days=40)}, [r]) is None


def test_a_slow_builder_is_late_only_past_its_own_usual_delay():
    slow, published = history([30, 34, 32])  # riscv64 takes ~32 h
    published["3.16.0.4"] = ago(hours=50)
    st = state({"server|slow": slow}, published)
    assert late_keys(st, ["3.16.0.4", "3.16.0.3"]) == []          # 50 h < 96 h
    published["3.16.0.4"] = ago(hours=100)
    assert late_keys(st, ["3.16.0.4", "3.16.0.3"]) == ["server|slow"]


# -- the mirror ------------------------------------------------------------------

def test_rows_on_a_stuck_mirror_are_not_alerted_one_by_one():
    on_mirror = row("3.16.0.20", channel=ds.MIRROR, processor="x86_64", baseline="3.16.0.20")
    st = state({"server|f": on_mirror}, {"3.16.1.3": ago(days=5), "3.16.0.20": ago(days=6)})
    assert late_keys(st, ["3.16.1.3", "3.16.0.20"], mirror="3.16.0.20") == []
    # ... but the mirror itself is late:
    found = ds.mirror_lag(st, "server", "3.16.0.20", ["3.16.1.3", "3.16.0.20"], NOW)
    assert found["missing"] == "3.16.1.3"


def test_a_row_behind_its_own_mirror_is_alerted():
    on_mirror = row("3.16.0.18", channel=ds.MIRROR, processor="riscv64", baseline="3.16.0.18")
    st = state({"server|f": on_mirror}, {"3.16.0.20": ago(days=5), "3.16.0.18": ago(days=6)})
    assert late_keys(st, ["3.16.0.20", "3.16.0.18"], mirror="3.16.0.20") == ["server|f"]


def test_a_current_mirror_is_not_late():
    st = state({}, {"3.16.0.20": ago(days=5)})
    assert ds.mirror_lag(st, "server", "3.16.0.20", ["3.16.0.20"], NOW) is None


# -- the book ----------------------------------------------------------------------

def test_first_seen_is_kept_across_runs_and_the_baseline_stays():
    first = ds.Book(ds.empty(), NOW - datetime.timedelta(days=2))
    first.confirm("k", {"version": "3.16.0.1", "channel": "c", "processor": "p"})
    doc = first.document({}, {})
    second = ds.Book(doc, NOW)
    r = second.confirm("k", {"version": "3.16.0.2", "channel": "c", "processor": "p"})
    assert r["first_seen"]["3.16.0.1"] == ago(days=2)
    assert r["first_seen"]["3.16.0.2"] == iso(NOW)
    assert r["baseline"] == "3.16.0.1"


def test_a_bad_state_document_reads_as_empty():
    assert ds.parse(b"not json")["rows"] == {}
    assert ds.parse(b'{"schema": 99, "rows": {"a": 1}}')["rows"] == {}
