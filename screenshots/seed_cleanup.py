#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Seed old kernels and unneeded packages (package & kernel hygiene) for the
Package Cleanup page's shots: a host's cleanup card and, on Enterprise, the
cleanup policies with the fleet's reclaimable space.

Runs INSIDE the screenshot VM against the sysmanage ORM, like the other
seeders, AFTER screenshots-seed.  Apply via:  make screenshots-cleanup-seed

WHAT IT HAS TO SHOW, AND WHY
----------------------------
  * ubuntu-web-01 runs kernel 7.0.0-44 (booted three days ago and proven by
    that boot) with 7.0.0-41 to -43 also installed.  The server computes what
    is kept from the boot history: the running kernel, and 7.0.0-43, the
    last other kernel that booted and stayed up -- so 7.0.0-41 and -42 are
    the old ones.  Its latest plan (an hour ago) removes their packages and
    three unneeded libraries and keeps python3-websockets because the agent
    needs it, with the space it frees.
  * rhel-db-01 and debian-app-01 have plans too, so the fleet report lists
    three hosts with the most reclaimable space first.
  * debian-app-01 has a NEWER kernel installed than the one it runs
    (6.12.57 installed, 6.12.48 running, booted nine days ago), so it needs
    a reboot and says why ("Kernel ... is installed; ... is running", the
    agent's own words), and its card keeps three kernels: the running one,
    the newest installed one (the next boot) and the last one that booted
    and stayed up -- the old 6.12.38 goes.
  * Enterprise: two cleanup policies -- weekly removal on the production tag,
    keeping three kernels and never removing the nginx packages, and a
    report-only one on the staging tag.  Their next run is days away, so
    nothing fires during the capture.

Every run is finished (``planned``): nothing waits on a demo agent.
Idempotent: clears the boot history, cleanup runs and cleanup policies first.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import sessionmaker

from backend.persistence import db, models

AUTHOR = "admin@sysmanage.org"
DOMAIN = "corp.northstar.io"
NOW = datetime.now(timezone.utc).replace(tzinfo=None)
MB = 1_048_576
HOSTS = ("ubuntu-web-01", "rhel-db-01", "debian-app-01")


def _host(session, name):
    return session.query(models.Host).filter(models.Host.fqdn == f"{name}.{DOMAIN}").first()


def _clear(session):
    for model in (models.PackageCleanupRun, models.PackageCleanupRollout,
                  models.PackageCleanupPolicy, models.HostKernelBoot):  # fmt: skip
        session.query(model).delete()
    session.flush()


# pylint: disable-next=too-many-arguments,too-many-positional-arguments
def _kernels(session, host, running, installed, booted_days_ago, previous=None):
    """The host's kernels and its boot history: this boot on ``running`` and
    an earlier boot on ``previous`` (by default the next kernel down), each
    proven."""
    details = host.os_details
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except ValueError:
            details = None
    details = dict(details or {})
    details.update({"kernel_release": running, "installed_kernels": installed})
    host.os_details = json.dumps(details)  # a Text column
    host.boot_time = NOW - timedelta(days=booted_days_ago)
    earlier = sorted(installed, reverse=True)
    boots = [(running, host.boot_time)]
    previous = previous or next((k for k in earlier if k != running), None)
    if previous:
        boots.append((previous, host.boot_time - timedelta(days=12)))
    for release, at in boots:
        session.add(models.HostKernelBoot(
            id=uuid.uuid4(), host_id=host.id, boot_time=at, kernel_release=release,
            first_seen_at=at + timedelta(minutes=1), last_seen_at=NOW - timedelta(minutes=5),
            proven_at=at + timedelta(minutes=16),
        ))  # fmt: skip


# pylint: disable-next=too-many-arguments,too-many-positional-arguments
def _plan(session, host, running, protected, old, orphans, kept, reclaim_mb, cache_mb):
    packages = [{"name": n, "kernel": k, "reason": "old_kernel"} for n, k in old]
    packages += [{"name": n, "kernel": None, "reason": "unneeded"} for n in orphans]
    keep = [{"name": n, "kernel": k, "reason": "protected"} for n, k in kept]
    keep += [{"name": "python3-websockets", "kernel": None, "reason": "agent_needs"}]
    session.add(models.PackageCleanupRun(
        id=uuid.uuid4(), host_id=host.id, mode="plan", status="planned", trigger="manual",
        requested_by=AUTHOR, protected=protected, packages=packages, kept=keep,
        running_kernel=running, reclaimable_bytes=reclaim_mb * MB,
        cache_bytes=cache_mb * MB, cache_status="measured",
        created_at=NOW - timedelta(hours=1, minutes=4), completed_at=NOW - timedelta(hours=1),
    ))  # fmt: skip


def _ubuntu(session, host):
    kernels = [f"7.0.0-{n}-generic" for n in (44, 43, 42, 41)]
    _kernels(session, host, kernels[0], kernels, booted_days_ago=3)
    old = []
    for release in kernels[2:]:
        abi = release.removesuffix("-generic")
        names = (f"linux-image-{release}", f"linux-modules-{release}",
                 f"linux-headers-{release}", f"linux-headers-{abi}")  # fmt: skip
        old += [(name, release) for name in names]
    kept = [(f"linux-image-{k}", k) for k in kernels[:2]]
    _plan(session, host, kernels[0],
          [{"release": kernels[0], "reason": "running"},
           {"release": kernels[1], "reason": "last_proven"}],
          old, ["libllvm19", "libfwupd2", "python3-netifaces"], kept,
          reclaim_mb=1_184, cache_mb=412)  # fmt: skip


def _rhel(session, host):
    kernels = ["6.12.0-55.12.1.el10_0.x86_64", "6.12.0-55.9.1.el10_0.x86_64",
               "6.12.0-55.3.1.el10_0.x86_64"]  # fmt: skip
    _kernels(session, host, kernels[0], kernels, booted_days_ago=6)
    old = [(f"kernel-core-{kernels[2]}", kernels[2]), (f"kernel-modules-{kernels[2]}", kernels[2])]
    _plan(session, host, kernels[0],
          [{"release": kernels[0], "reason": "running"},
           {"release": kernels[1], "reason": "last_proven"}],
          old, ["perl-Term-ANSIColor"], [(f"kernel-core-{k}", k) for k in kernels[:2]],
          reclaim_mb=236, cache_mb=168)  # fmt: skip


def _debian(session, host):
    kernels = ["6.12.57+deb13-amd64", "6.12.48+deb13-amd64", "6.12.41+deb13-amd64",
               "6.12.38+deb13-amd64"]  # fmt: skip
    running = kernels[1]
    _kernels(session, host, running, kernels, booted_days_ago=9, previous=kernels[2])
    # The agent's reboot reason (update_manager._kernel_reason).
    host.reboot_required = True
    host.reboot_required_reason = f"Kernel {kernels[0]} is installed; {running} is running"
    host.reboot_required_updated_at = NOW - timedelta(hours=2)
    old = [(f"linux-image-{kernels[3]}", kernels[3])]
    _plan(session, host, running,
          [{"release": running, "reason": "running"},
           {"release": kernels[0], "reason": "newest"},
           {"release": kernels[2], "reason": "last_proven"}],
          old, ["libgdbm-compat4t64"], [(f"linux-image-{k}", k) for k in kernels[:3]],
          reclaim_mb=97, cache_mb=94)  # fmt: skip


def _policies(session):
    """Enterprise: weekly removal on production, report only on staging."""
    tags = {t.name: t for t in session.query(models.Tag).filter(
        models.Tag.name.in_(("production", "staging")))}  # fmt: skip
    rows = (
        ("Production: weekly cleanup", "production", "0 3 * * 0", "apply", 3, True,
         False, ["nginx*"]),
        ("Staging: what cleanup would free", "staging", "0 6 * * 1", "report", 2, True,
         True, []),
    )  # fmt: skip
    for name, tag, cron, mode, keep, orphans, caches, never in rows:
        session.add(models.PackageCleanupPolicy(
            id=uuid.uuid4(), name=name, enabled=True,
            tag_id=tags[tag].id if tag in tags else None, cron=cron, mode=mode,
            keep_kernels=keep, remove_orphans=orphans, clean_caches=caches,
            never_remove=never, stages=None, max_failure_pct=0,
            next_run=NOW + timedelta(days=3), last_run=NOW - timedelta(days=4),
            created_by=AUTHOR, created_at=NOW - timedelta(days=30),
            updated_at=NOW - timedelta(days=30),
        ))  # fmt: skip
    return len(rows)


def main() -> None:
    """Seed it all in one transaction."""
    session = sessionmaker(bind=db.get_engine())()
    try:
        _clear(session)
        hosts = {n: _host(session, n) for n in HOSTS}
        missing = [n for n, h in hosts.items() if h is None]
        if missing:
            print(f"  missing {', '.join(missing)} -- run make screenshots-seed first")
            session.commit()
            return
        _ubuntu(session, hosts["ubuntu-web-01"])
        _rhel(session, hosts["rhel-db-01"])
        _debian(session, hosts["debian-app-01"])
        count = _policies(session)
        session.commit()
        print(f"  + kernels, boot history and cleanup plans on {len(hosts)} hosts; "
              f"{count} cleanup policies")
    finally:
        session.close()


if __name__ == "__main__":
    main()
