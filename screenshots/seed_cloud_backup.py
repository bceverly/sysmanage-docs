#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Seed iCloud Photos backup (ROADMAP 24.12, Community) for the Backups page.

Runs INSIDE the screenshot VM against the sysmanage ORM, right after
seed_backups.py (it needs that seeder's backup target and storage host).
Apply via:  make screenshots-backups-seed

WHAT IT HAS TO SHOW
-------------------
  * The "Cloud backup" section with iCloud backup ENABLED on the storage host
    (freebsd-build-01): the pinned icloudpd version and where the photos are
    kept under the storage path.
  * One account in each state the table can show:
      - Alex Rivera   Up to date: last run 37 new, the rest already present;
      - Sam Chen      Running: a download in progress (its progress line);
      - Jordan Lee    Waiting for the two-factor code: the "Enter code"
                      button the code-dialog shot presses;
      - Priya Patel   Needs sign-in: Apple's sign-in ran out;
      - Morgan Diaz   Failed: Advanced Data Protection without web access.
  * iCloud Drive, Contacts, Calendars and Notes (cloud_backup_kind rows)
    turned on per account, each with its own schedule and status, so the
    page's per-service tables (one row per account) show each kind on, off
    and in trouble: Drive up to date, running, and warning that its sign-in
    ends within five days;
    Contacts and Calendars with the address books and calendars they found;
    Notes from iCloud with locked notes left out, from a Mac
    (macos-studio-01), and refused for Advanced Data Protection.  The storage
    host advertises the Drive / CardDAV-CalDAV / Notes tools and Enable
    records their pinned versions; the Mac advertises the Notes export.

The storage host is inactive in the VM, so the cloud tick starts nothing; the
running and waiting jobs report "now", so its stuck-job reaper (3 hours
silent, 12 hours waiting) leaves them alone for the whole capture.

SEED_BACKUPS_ALT=1 (make screenshots-backups-alt) leaves iCloud backup NOT
enabled and no accounts, for the "Enable iCloud backup" shot.

Idempotent: clears its own rows first.
"""

import json
import os
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import sessionmaker

from backend.persistence import db
from backend.persistence.models import (
    BackupTarget,
    CloudBackupAccount,
    CloudBackupEnable,
    CloudBackupKind,
    CloudBackupRun,
    Host,
)

AUTHOR = "admin@sysmanage.org"
NOW = datetime.now(timezone.utc).replace(tzinfo=None)
GB = 1_000_000_000
ICLOUDPD = "1.32.3"  # the agent's pinned version (cloud_backup/tool.py)
# What Enable installs beside it (the agent's kind_tools.py pins).
TOOLS = {
    "rclone": {"version": "1.76.0", "method": "binary"},
    "vdirsyncer": {"version": "0.21.0", "method": "venv"},
    "pyicloud": {"version": "2026.11.2", "method": "venv"},
}
# The capability groups and commands the agents advertise for the kinds
# (sysmanage-agent core/capabilities.py).
STORAGE_GROUPS = ("cloud_drive", "cloud_dav", "cloud_notes_icloud")
STORAGE_COMMANDS = ("cloud_drive_run", "cloud_dav_run", "cloud_notes_run")
MAC = "macos-studio-01.corp.northstar.io"
ALT = os.environ.get("SEED_BACKUPS_ALT", "").strip().lower() in ("1", "true", "yes")

# (name, Apple ID, state, days since sign-in, last good hours ago, photos,
#  GB stored)
ACCOUNTS = (
    ("Alex Rivera", "alex.rivera@example.com", "ok", 20, 5, 18_432, 96.4),
    ("Sam Chen", "sam.chen@example.com", "running", 41, 26, 9_210, 41.7),
    ("Jordan Lee", "jordan.lee@example.com", "waiting_code", None, None, None, None),
    ("Priya Patel", "priya.patel@example.com", "needs_sign_in", 61, 50, 27_905, 158.2),
    ("Morgan Diaz", "morgan.diaz@example.com", "failed", 12, 75, 4_388, 19.6),
)


def _clear(session):
    for model in (CloudBackupRun, CloudBackupKind, CloudBackupAccount, CloudBackupEnable):
        session.query(model).delete()
    session.flush()


def _enable(session, target, storage):
    session.add(CloudBackupEnable(
        id=uuid.uuid4(), target_id=target.id, host_id=storage.id, status="ok",
        tool_version=ICLOUDPD, install_method="pip", tools=json.dumps(TOOLS),
        cloud_root=f"{target.storage_path}/cloud-photos",
        requested_by=AUTHOR, requested_at=NOW - timedelta(days=21, minutes=4),
        finished_at=NOW - timedelta(days=21),
    ))  # fmt: skip


# pylint: disable-next=too-many-arguments
def _run(session, account, storage, action, status, *, started, minutes=None,
         result=None, progress=None, counts=None, code_requested=None):  # fmt: skip
    downloaded, present, failed = counts or (None, None, None)
    finished = started + timedelta(minutes=minutes) if minutes is not None else None
    session.add(CloudBackupRun(
        id=uuid.uuid4(), target_id=account.target_id, account_id=account.id,
        host_id=storage.id, action=action, status=status,
        queued_at=started - timedelta(seconds=15), started_at=started, finished_at=finished,
        requested_by="system" if action == "download" else AUTHOR,
        progress=json.dumps(progress) if progress else None,
        result=json.dumps(result) if result else None,
        exit_code=None if finished is None else (0 if status == "ok" else 1),
        downloaded=downloaded, present=present, failed_count=failed,
        password_released_at=started, code_requested_at=code_requested,
    ))  # fmt: skip


def _history(session, account, storage, state, last_good):
    """The account's last finished download, and a job running now."""
    if state in ("ok", "running") and last_good is not None:
        good = NOW - timedelta(hours=last_good)
        _run(session, account, storage, "download", "ok", started=good - timedelta(minutes=9),
             minutes=9, result={"reason": None, "duration": 540}, counts=(37, account.photos_local - 37, 0))  # fmt: skip
    if state == "running":
        _run(session, account, storage, "download", "running", started=NOW - timedelta(minutes=18),
             progress={"downloaded": 214, "at": NOW.isoformat()})  # fmt: skip
    elif state == "needs_sign_in":
        _run(session, account, storage, "download", "needs_sign_in", started=NOW - timedelta(hours=2),
             minutes=1, result={"reason": "session_expired"})  # fmt: skip
    elif state == "failed":
        _run(session, account, storage, "download", "failed", started=NOW - timedelta(hours=3),
             minutes=1, result={"reason": "web_access_off"})  # fmt: skip
    elif state == "waiting_code":
        _run(session, account, storage, "connect", "waiting_code", started=NOW - timedelta(minutes=2),
             code_requested=NOW - timedelta(minutes=1))  # fmt: skip


# Apple ID -> {kind: (state, days since sign-in / password, last good hours
# ago, items, GB, details, from the Mac, run)}.  ``run`` is the kind's job
# now or its last one: (status, reason) -- "running" is a download going on.
KINDS = {
    "alex.rivera@example.com": {
        "drive": ("ok", 8, 6, 2_314, 41.2, None, False, None),
        "contacts": ("ok", 25, 5, 612, 0.02, {"collections": ["Contacts"]}, False, None),
        "calendars": ("ok", 25, 5, 4_871, 0.09,
                      {"collections": ["Home", "Work", "Family"]}, False, None),
        "notes": ("ok", 20, 7, 384, 1.6, {"locked": 2}, False, None),
    },
    "sam.chen@example.com": {
        "drive": ("ok", 12, 30, 1_106, 18.9, None, False, ("running", None)),
        "contacts": ("ok", 25, 4, 238, 0.01, {"collections": ["Contacts"]}, False, None),
        "notes": ("ok", 14, 9, 157, 0.4, None, True, None),
    },
    "jordan.lee@example.com": {
        "contacts": ("ok", 25, 3, 95, 0.004, {"collections": ["Contacts"]}, False, None),
    },
    "priya.patel@example.com": {
        # Signed in 27 days ago: inside the five days before the 30-day
        # sign-in ends, so the line warns and reads Needs sign-in.
        "drive": ("ok", 27, 20, 3_942, 66.0, None, False, None),
        "calendars": ("ok", 25, 6, 2_210, 0.05, {"collections": ["Home", "School"]}, False, None),
    },
    "morgan.diaz@example.com": {
        "contacts": ("ok", 25, 2, 418, 0.02, {"collections": ["Contacts"]}, False, None),
        "notes": ("failed", None, None, None, None, None, False,
                  ("failed", "advanced_data_protection")),
    },
}
DAV_ACCOUNTS = {apple_id for apple_id, kinds in KINDS.items()
                if "contacts" in kinds or "calendars" in kinds}  # fmt: skip


def _kind_run(session, account, storage, kind, status, reason, mac_host):
    started = NOW - timedelta(minutes=12 if status == "running" else 150)
    host = mac_host if mac_host is not None else storage
    session.add(CloudBackupRun(
        id=uuid.uuid4(), target_id=account.target_id, account_id=account.id,
        host_id=host.id, kind=kind, action="export" if mac_host is not None else "download",
        status=status, queued_at=started - timedelta(seconds=15), started_at=started,
        finished_at=None if status == "running" else started + timedelta(minutes=1),
        requested_by="system",
        progress=json.dumps({"downloaded": 88, "at": NOW.isoformat()}) if status == "running" else None,
        result=json.dumps({"reason": reason}) if reason else None,
        exit_code=None if status == "running" else 1,
    ))  # fmt: skip


def _kinds(session, account, storage, mac):
    """The account's iCloud Drive, Contacts, Calendars and Notes."""
    for kind, (state, signed, good, items, stored, details, on_mac, run) \
            in KINDS.get(account.apple_id, {}).items():  # fmt: skip
        mac_host = mac if on_mac else None
        session.add(CloudBackupKind(
            id=uuid.uuid4(), account_id=account.id, kind=kind, enabled=True,
            interval_hours=24 if kind != "notes" else 12,
            window_start_hour=2 if kind == "drive" else None, state=state,
            session_created_at=NOW - timedelta(days=signed) if signed is not None else None,
            secret_ref=(f"secret/data/sysmanage/cloud-backup/{account.id}/drive"
                        if kind == "drive" else None),
            export_host_id=mac_host.id if mac_host is not None else None,
            last_good_at=NOW - timedelta(hours=good) if good is not None else None,
            items_local=items, bytes_local=int(stored * GB) if stored else None,
            details=json.dumps(details) if details else None,
            created_by=AUTHOR, created_at=NOW - timedelta(days=26),
            updated_at=NOW - timedelta(hours=1),
        ))  # fmt: skip
        if run is not None:
            _kind_run(session, account, storage, kind, run[0], run[1], mac_host)


def _advertise(host, groups, commands):
    """Add the kinds' groups and commands to the host's capability report."""
    report = json.loads(host.agent_capabilities) if host.agent_capabilities else None
    if not isinstance(report, dict):
        print(f"  note: {host.fqdn} has no capability report; left as it is")
        return
    for key, values in (("capabilities", groups), ("commands", commands)):
        found = report.setdefault(key, [])
        found.extend(v for v in values if v not in found)
    for key in ("not_applicable", "unavailable"):
        for group in groups:
            (report.get(key) or {}).pop(group, None)
    host.agent_capabilities = json.dumps(report)


def _accounts(session, target, storage, mac):
    for index, (name, apple_id, state, signed_in, last_good, photos, stored) \
            in enumerate(ACCOUNTS):  # fmt: skip
        account_id = uuid.uuid4()
        account = CloudBackupAccount(
            id=account_id, target_id=target.id, provider="icloud", apple_id=apple_id,
            display_name=name, library="PrimarySync", libraries=json.dumps(["PrimarySync"]),
            password_ref=f"secret/data/sysmanage/cloud-backup/{account_id}",
            password_set_at=NOW - timedelta(days=30 - index),
            dir_name="icloud-" + account_id.hex[:8], enabled=True, interval_hours=24,
            until_found=50,
            state="needs_sign_in" if state == "needs_sign_in" else
                  ("failed" if state == "failed" else ("new" if signed_in is None else "ok")),
            session_created_at=NOW - timedelta(days=signed_in) if signed_in is not None else None,
            last_good_at=NOW - timedelta(hours=last_good) if last_good is not None else None,
            last_full_at=NOW - timedelta(days=4) if last_good is not None else None,
            photos_local=photos, bytes_local=int(stored * GB) if stored else None,
            app_password_ref=(f"secret/data/sysmanage/cloud-backup/{account_id}/app"
                              if apple_id in DAV_ACCOUNTS else None),
            app_password_set_at=NOW - timedelta(days=25) if apple_id in DAV_ACCOUNTS else None,
            created_by=AUTHOR, created_at=NOW - timedelta(days=30 - index),
            updated_at=NOW - timedelta(hours=1),
        )  # fmt: skip
        session.add(account)
        session.flush()
        _history(session, account, storage, state, last_good)
        _kinds(session, account, storage, mac)


def main() -> None:
    session = sessionmaker(bind=db.get_engine())()
    try:
        _clear(session)
        target = session.query(BackupTarget).first()
        storage = target and session.query(Host).filter(Host.id == target.storage_host_id).first()
        if storage is None:
            print("  no backup target with a storage host -- run seed_backups.py first")
            session.commit()
            return
        if ALT:
            session.commit()
            print("  iCloud backup left NOT enabled (alternate state)")
            return
        _enable(session, target, storage)
        mac = session.query(Host).filter(Host.fqdn == MAC).first()
        _advertise(storage, STORAGE_GROUPS, STORAGE_COMMANDS)
        if mac is not None:
            _advertise(mac, ("cloud_notes",), ("cloud_notes_export",))
        _accounts(session, target, storage, mac)
        session.commit()
        print(f"  + iCloud backup enabled on {storage.fqdn} (icloudpd {ICLOUDPD}), "
              f"{len(ACCOUNTS)} accounts: up to date, running, waiting for a code, "
              f"needs sign-in, failed; Drive, Contacts, Calendars and Notes on "
              f"{sum(len(k) for k in KINDS.values())} lines")
    finally:
        session.close()


if __name__ == "__main__":
    main()
