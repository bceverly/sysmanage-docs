#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Seed the off-site cloud copy (S3 Glacier Deep Archive) of the backup
target for the Professional+ backups page's Cloud copy shots.

Runs INSIDE the Professional (and Enterprise) screenshot VM against the
sysmanage ORM, AFTER seed_backups.py (it needs that seeder's target "nas" on
freebsd-build-01).  Apply via:  make screenshots-backups-pro-seed

WHAT IT HAS TO SHOW, AND WHY
----------------------------
  * The Cloud copy (off-site) card: nas copied to
    s3://northstar-offsite-backups/sysmanage/ in us-east-2, Deep Archive,
    Object Lock checked and on, the size stored, the last good upload (last
    night's incremental) and the next one, the monthly cost estimate from the
    licensed backup_engine, and the last job.
  * Five datasets in the bucket -- the restate dataset and four hosts'
    repositories -- each with a full from the start of the month and daily
    incrementals since, under one key (k2; k1 retired when the key was
    rotated and kept because older streams need it).
  * The storage host's datasets as its agent last reported them, so the
    Settings dialog lists them with what one full copy costs, and one other
    dataset (the file shares) not yet in the copy.

The next upload is hours away and the last one is recent, so the off-site
tick neither starts a job nor marks the copy overdue during the capture.
No credentials are real: the access key is a hint only, the OpenBAO paths
point nowhere.  Idempotent: clears the cloud copy tables first.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import sessionmaker

from backend.persistence import db
from backend.persistence.models import (
    BackupOffsiteCopy,
    BackupOffsiteKey,
    BackupOffsiteRun,
    BackupOffsiteStream,
    BackupTarget,
)

AUTHOR = "admin@sysmanage.org"
NOW = datetime.now(timezone.utc).replace(tzinfo=None)
GIB = 1024**3
MIB = 1024**2
PART = 256 * MIB
BUCKET = "northstar-offsite-backups"
PREFIX = "sysmanage/"
# dataset (under the target's ZFS dataset) -> (full GiB, daily incremental MiB)
DATASETS = {
    "": (3.2, 40),
    "/ubuntu-web-01": (61.5, 420),
    "/rhel-db-01": (148.0, 1_150),
    "/debian-app-01": (22.4, 160),
    "/freebsd-build-01": (35.8, 290),
}
OTHER = ("zroot/shares", 412 * GIB, "/srv/shares")


def _clear(session):
    for model in (BackupOffsiteStream, BackupOffsiteRun, BackupOffsiteKey, BackupOffsiteCopy):
        session.query(model).delete()
    session.flush()


def _copy(session, target):
    copy = BackupOffsiteCopy(
        id=uuid.uuid4(), target_id=target.id, enabled=True, bucket=BUCKET,
        region="us-east-2", prefix=PREFIX, storage_class="DEEP_ARCHIVE", object_lock=True,
        settings=json.dumps({}), credentials_ref=f"secret/data/sysmanage/offsite/{target.id}",
        access_key_hint="AKIA...7Q2M", next_run_at=NOW.replace(minute=0, second=0) + timedelta(hours=14),
        lock_verified=True,
        checked_at=NOW - timedelta(days=24),
        created_by=AUTHOR, created_at=NOW - timedelta(days=40),
        updated_by=AUTHOR, updated_at=NOW - timedelta(days=12),
    )  # fmt: skip
    session.add(copy)
    session.flush()
    return copy


def _keys(session, copy):
    for kid, made, retired in (("k1", 40, 12), ("k2", 12, None)):
        session.add(BackupOffsiteKey(
            id=uuid.uuid4(), copy_id=copy.id, key_id=kid,
            key_ref=f"secret/data/sysmanage/offsite/{copy.id}/{kid}", created_by=AUTHOR,
            created_at=NOW - timedelta(days=made),
            retired_at=NOW - timedelta(days=retired) if retired is not None else None,
        ))  # fmt: skip


def _stream(session, copy, run_id, dataset, snapshot, base, kind, size, at):
    parts = max(1, -(-size // PART))
    retention = 210 if kind == "full" else 180
    session.add(BackupOffsiteStream(
        id=uuid.uuid4(), copy_id=copy.id, run_id=run_id, dataset=dataset, snapshot=snapshot,
        base_snapshot=base, kind=kind, key_id="k2", storage_class="DEEP_ARCHIVE",
        retention_days=retention,
        parts=json.dumps([f"{PREFIX}{dataset}/{snapshot}/part-{n:05d}" for n in range(parts)]),
        part_count=parts, bytes_stored=size, stream_bytes=size,
        manifest_key=f"{PREFIX}{dataset}/{snapshot}/manifest.json",
        created_at=at, uploaded_at=at, expires_at=at + timedelta(days=retention),
    ))  # fmt: skip


def _uploads(session, copy, target):
    """A full twelve days ago (the new key's first upload), then nightly
    incrementals, the newest nine hours ago."""
    days = 12
    runs = []
    for back in range(days, -1, -1):
        at = (NOW - timedelta(days=back)).replace(hour=2, minute=0, second=0, microsecond=0)
        at = min(at, NOW - timedelta(hours=9))
        run_id = uuid.uuid4()
        runs.append((run_id, at, back == days))
    previous = None
    total = 0
    for run_id, at, full in runs:
        snapshot = "sysmanage-offsite-" + at.strftime("%Y%m%dT%H%M%SZ")
        moved = 0
        for suffix, (full_gib, daily_mib) in DATASETS.items():
            size = int(full_gib * GIB) if full else daily_mib * MIB
            _stream(session, copy, run_id, target.zfs_dataset + suffix, snapshot,
                    None if full else previous, "full" if full else "incremental", size, at)  # fmt: skip
            moved += size
        session.add(BackupOffsiteRun(
            id=run_id, copy_id=copy.id, host_id=target.storage_host_id, action="upload",
            status="ok", queued_at=at - timedelta(minutes=1), started_at=at,
            finished_at=at + timedelta(minutes=240 if full else 18), requested_by="system",
            key_id="k2", snapshot=snapshot, bytes_moved=moved,
            secrets_released_at=at,
        ))  # fmt: skip
        previous = snapshot
        total += moved
    copy.last_run_id = runs[-1][0]
    # The last good upload is the newest run's finish, so the card's two
    # times agree.
    last_at, last_full = runs[-1][1], runs[-1][2]
    copy.last_ok_at = last_at + timedelta(minutes=240 if last_full else 18)
    return total


def _host_datasets(copy, target):
    listed = [{"name": target.zfs_dataset + suffix, "used": int(full * GIB * 1.1),
               "send_bytes": int(full * GIB),
               "mountpoint": target.storage_path + suffix} for suffix, (full, _d) in DATASETS.items()]
    name, size, mount = OTHER
    listed.append({"name": name, "used": size, "send_bytes": size, "mountpoint": mount})
    copy.host_datasets = json.dumps(listed)
    copy.host_datasets_at = copy.last_ok_at


def main() -> None:
    session = sessionmaker(bind=db.get_engine())()
    try:
        _clear(session)
        target = session.query(BackupTarget).filter(BackupTarget.name == "nas").first()
        if target is None or not target.zfs_dataset:
            print("  no ZFS backup target \"nas\" -- run seed_backups.py first")
            session.commit()
            return
        copy = _copy(session, target)
        _keys(session, copy)
        total = _uploads(session, copy, target)
        _host_datasets(copy, target)
        session.commit()
        print(f"  + cloud copy of {target.name} to s3://{BUCKET}/{PREFIX}: "
              f"{len(DATASETS)} datasets, {total / GIB:.1f} GiB uploaded")
    finally:
        session.close()


if __name__ == "__main__":
    main()
