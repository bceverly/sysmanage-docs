#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Seed the Enterprise recovery features for the Backup Operations page's
shots: fleet restores, the Recoveries card (a clone and restore drills), the
Clone to a virtual machine dialog and the Restore drills dialog.

Runs INSIDE the Enterprise screenshot VM against the sysmanage ORM, AFTER
seed_backups_ent.py: it uses that seed's nas-2 target (restate-proxy) and
the hosts and snapshots of seed_backups.py.  Apply via:
make screenshots-backups-ent-seed

WHAT IT HAS TO SHOW, AND WHY
----------------------------
  * A clone needs an Ubuntu x86_64 host whose backups are served through
    restate-proxy, from a storage host that can write the installer seed,
    and a KVM hypervisor host.  ubuntu-web-01 is on nas, whose storage
    host does not report ``clone_vm``, so the clone and drill shots use
    ubuntu-ws-07: it gets a policy on nas-2 with six
    nightly snapshots, and nas-2's storage host reports ``clone_vm``.
    debian-app-01 becomes the KVM hypervisor host (a privileged agent that
    reported KVM), so both dialogs offer it.
  * ubuntu-ws-07's inventory (CPU, memory, its disk and wired NIC) and a
    good capture for each snapshot, so its Backup card is up to date and the
    Rebuild over PXE dialog has a sheet to match a discovered machine against.
  * Restore drills for ubuntu-ws-07: weekly on debian-app-01's isolated drill
    network, with a service, a port and a file check.
  * Recoveries: ubuntu-ws-07's drill from yesterday PASSED (every check),
    the one a week before FAILED (the file check), and a clone made two days
    ago.  All finished: the backup tick never acts on a finished recovery,
    and each is marked destroyed so no teardown is attempted.
  * Fleet restores: one completed restore of /etc/ssh on three hosts, each
    from its own newest snapshot (two ok, one failed), and a completed
    preview.  Finished, so the fleet tick leaves them alone.

The drill also counts as restore evidence on the Restore readiness card.

Idempotent: clears its own rows (fleet restores, recoveries, drill policies
and ubuntu-ws-07's policy and snapshots) first.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import sessionmaker

from backend.persistence import db
from backend.persistence.models import (
    BackupDrillPolicy,
    BackupFleetRestore,
    BackupFleetRestoreTarget,
    BackupPolicy,
    BackupRecovery,
    BackupRun,
    BackupSnapshot,
    BackupTarget,
    Host,
    NetworkInterface,
    StorageDevice,
)

AUTHOR = "admin@sysmanage.org"
REQUESTER = "dana.ortiz@corp.northstar.io"
DOMAIN = "corp.northstar.io"
NOW = datetime.now(timezone.utc).replace(tzinfo=None)
GB = 1_000_000_000
RESTATE = "4.1.0.2"
SOURCE = "ubuntu-ws-07"
HYPERVISOR = "debian-app-01"
NAS2 = "nas-2"
# What a restate 4.1 storage host behind restate-proxy reports, with the
# installer seed it writes for a clone.
STORAGE_ABILITIES = ["clone_vm", "keep_snapshot", "keep_yearly", "proxy_bandwidth", "sign",
                     "signatures"]  # fmt: skip
PROBES = [
    {"kind": "service", "unit": "ssh"},
    {"kind": "port", "port": 22},
    {"kind": "file", "path": "/etc/ssh/sshd_config",
     "sha256": "9b1f3c0e5d7a2b4c6e8f0a1b3c5d7e9f1a2b3c4d5e6f708192a3b4c5d6e7f809"},
]  # fmt: skip


def _host(session, name):
    return session.query(Host).filter(Host.fqdn == f"{name}.{DOMAIN}").first()


def _snap(at):
    return at.strftime("%Y%m%dT%H%M%SZ")


def _clear(session, source):
    session.query(BackupFleetRestoreTarget).delete()
    session.query(BackupFleetRestore).delete()
    session.query(BackupRecovery).delete()
    session.query(BackupDrillPolicy).delete()
    if source is not None:
        session.query(BackupRun).filter(BackupRun.host_id == source.id).delete()
        session.query(BackupSnapshot).filter(BackupSnapshot.host_id == source.id).delete()
        session.query(BackupPolicy).filter(BackupPolicy.host_id == source.id).delete()
    session.flush()


def _hypervisor(host):
    """A KVM host that can take a guest now (backup_clone.hypervisors)."""
    host.active = True
    host.last_access = NOW  # awake at capture (provision.sh's long heartbeat timeout)
    host.is_agent_privileged = True
    host.virtualization_types = json.dumps(["kvm"])


def _inventory(session, source):
    """What the agent of a Precision 3660 workstation reports, so the
    Rebuild over PXE dialog has a sheet to match a machine against."""
    source.machine_architecture = "x86_64"
    source.platform_release = source.platform_release or "Ubuntu 24.04.3 LTS"
    source.cpu_model = "13th Gen Intel(R) Core(TM) i7-13700"
    source.cpu_cores, source.cpu_threads = 16, 24
    source.memory_total_mb = 65_536
    session.query(StorageDevice).filter(StorageDevice.host_id == source.id).delete()
    session.query(NetworkInterface).filter(NetworkInterface.host_id == source.id).delete()
    session.add(StorageDevice(
        id=uuid.uuid4(), host_id=source.id, device_name="/dev/nvme0n1p2", device_type="disk",
        mount_point="/", filesystem="ext4", total_size_bytes=1_000_204_886_016,
        used_size_bytes=212_000_000_000, available_size_bytes=788_204_886_016,
        last_updated=NOW,
    ))  # fmt: skip
    session.add(NetworkInterface(
        id=uuid.uuid4(), host_id=source.id, interface_name="enp0s31f6",
        interface_type="ethernet", mac_address="9c:7b:ef:3a:51:0d",
        ipv4_address="10.20.3.47", netmask="255.255.255.0", mtu=1500, speed_mbps=1000,
        is_up=True, last_updated=NOW,
    ))  # fmt: skip


def _capture(session, policy, source, name, at):
    """The nightly capture that made the snapshot, so the host's Backup card
    reads up to date."""
    finished = at + timedelta(minutes=9)
    session.add(BackupRun(
        id=uuid.uuid4(), policy_id=policy.id, host_id=source.id, action="capture",
        status="ok", exit_code=0, queued_at=at - timedelta(seconds=20), started_at=at,
        finished_at=finished, snapshot=name, restate_version=RESTATE, requested_by="system",
        parameters=json.dumps({"policy_id": str(policy.id), "action": "capture"}),
    ))  # fmt: skip


def _source_policy(session, source, nas2):
    """ubuntu-ws-07 backed up to nas-2 (restate-proxy), six nights."""
    policy = BackupPolicy(
        id=uuid.uuid4(), host_id=source.id, target_id=nas2.id, enabled=True,
        interval_hours=24, keep_last=14, check_interval_days=7, quiesce=False,
        quiesce_with="[]", keep_paths="[]", skip_paths="[]",
        repository_bytes=int(18.4 * GB), config_version=1, host_acked_version=1,
        storage_acked_version=1, restate_version=RESTATE, storage_restate_version=RESTATE,
        storage_protects=True,
        host_abilities=json.dumps(["cache", "diff", "list", "packages", "status", "verify"]),
        storage_abilities=json.dumps(STORAGE_ABILITIES),
        created_at=NOW - timedelta(days=9), created_by=AUTHOR,
        updated_at=NOW - timedelta(days=9),
    )  # fmt: skip
    session.add(policy)
    session.flush()
    names = []
    # The last 01:12 already past, then the five nights before it: a run
    # between midnight and 01:12 used to move only the newest night back a
    # day, onto the night before's name (uq_backup_snapshot_name).
    last = NOW.replace(hour=1, minute=12, second=0, microsecond=0)
    if last > NOW:
        last -= timedelta(days=1)
    for day in range(6, 0, -1):
        at = last - timedelta(days=day - 1)
        names.append(_snap(at))
        session.add(BackupSnapshot(
            id=uuid.uuid4(), policy_id=policy.id, host_id=source.id, name=names[-1],
            created_at=at, bytes=int(17.9 * GB), new_bytes=int(0.4 * GB),
            unique_bytes=int(0.2 * GB), files=48_200 + day, signed=False,
            seen_at=at + timedelta(minutes=9), gone_at=None,
        ))  # fmt: skip
        _capture(session, policy, source, names[-1], at)
    session.flush()
    return policy, names


def _recovery(session, source, hypervisor, policy, **fields):
    created = fields.pop("created_at")
    session.add(BackupRecovery(
        id=uuid.uuid4(), source_host_id=source.id, policy_id=policy.id,
        target_host_id=hypervisor.id, source_action="leave",
        options=json.dumps({"destroyed": True, "drill_network": fields["kind"] == "drill"}),
        created_at=created, updated_at=fields["finished_at"], **fields,
    ))  # fmt: skip


def _verdict(file_ok):
    checks = [{"kind": "boots", "passed": True}]
    for probe in PROBES:
        ok = file_ok or probe["kind"] != "file"
        checks.append(dict(probe, passed=ok, detail=None if ok else "sha256 differs"))
    return json.dumps({"passed": all(c["passed"] for c in checks), "checks": checks})


def _drills_and_clone(session, source, hypervisor, policy, names):
    session.add(BackupDrillPolicy(
        id=uuid.uuid4(), host_id=source.id, enabled=True, interval_days=7,
        hypervisor_host_id=hypervisor.id, network=None, probes=json.dumps(PROBES),
        last_started_at=NOW - timedelta(days=1, hours=1), created_by=AUTHOR,
        updated_at=NOW - timedelta(days=12),
    ))  # fmt: skip
    started = NOW - timedelta(days=1, hours=1)
    _recovery(session, source, hypervisor, policy, kind="drill", state="done",
              snapshot=names[-2], name=f"drill-{SOURCE}-{started:%m%d%H%M}",
              result=_verdict(True), requested_by=AUTHOR, created_at=started,
              finished_at=started + timedelta(minutes=21))  # fmt: skip
    started = NOW - timedelta(days=8, hours=1)
    _recovery(session, source, hypervisor, policy, kind="drill", state="failed",
              snapshot=names[0], name=f"drill-{SOURCE}-{started:%m%d%H%M}",
              result=_verdict(False), message="A drill check failed",
              requested_by=AUTHOR, created_at=started,
              finished_at=started + timedelta(minutes=24))  # fmt: skip
    started = NOW - timedelta(days=2, hours=5)
    _recovery(session, source, hypervisor, policy, kind="clone", state="done",
              snapshot=names[-3], name=f"{SOURCE}-upgrade-test", requested_by=REQUESTER,
              approved_by=AUTHOR, created_at=started,
              finished_at=started + timedelta(minutes=18))  # fmt: skip


def _fleet(session, hosts):
    """A finished restore of /etc/ssh on three hosts, and a preview."""
    started = NOW - timedelta(days=3, hours=4)
    job = BackupFleetRestore(
        id=uuid.uuid4(), name="Put back sshd configuration after the bad push",
        include=json.dumps(["/etc/ssh"]), exclude=json.dumps([]),
        before_at=started - timedelta(hours=2), in_place=True, dry_run=False,
        allow_unsigned=True, concurrency=5, status="completed", created_by=REQUESTER,
        created_at=started, approved_by=AUTHOR, finished_at=started + timedelta(minutes=14),
        mode="restore",
    )  # fmt: skip
    session.add(job)
    results = (("ubuntu-web-01", "ok", None), ("debian-app-01", "ok", None),
               ("rhel-db-01", "failed",
                "restate: /etc/ssh/ssh_host_ed25519_key: permission denied on the target"))
    for position, (name, status, message) in enumerate(results):
        session.add(BackupFleetRestoreTarget(
            id=uuid.uuid4(), job_id=job.id, host_id=hosts[name].id, status=status,
            position=position, snapshot=_snap(started - timedelta(hours=3, minutes=position)),
            message=message, started_at=started + timedelta(minutes=position),
            finished_at=started + timedelta(minutes=4 + position * 3),
        ))  # fmt: skip
    started = NOW - timedelta(hours=6)
    preview = BackupFleetRestore(
        id=uuid.uuid4(), name="What would a restore of /etc/nginx put back?",
        include=json.dumps(["/etc/nginx"]), exclude=json.dumps([]), before_at=None,
        in_place=False, dry_run=True, allow_unsigned=False, concurrency=5,
        status="completed", created_by=AUTHOR, created_at=started,
        finished_at=started + timedelta(minutes=3), mode="restore",
    )  # fmt: skip
    session.add(preview)
    for position, name in enumerate(("ubuntu-web-01", "debian-app-01")):
        session.add(BackupFleetRestoreTarget(
            id=uuid.uuid4(), job_id=preview.id, host_id=hosts[name].id, status="ok",
            position=position, snapshot=_snap(started - timedelta(hours=5)),
            started_at=started, finished_at=started + timedelta(minutes=2 + position),
        ))  # fmt: skip


def main() -> None:
    """Seed it all in one transaction."""
    session = sessionmaker(bind=db.get_engine())()
    try:
        names = (SOURCE, HYPERVISOR, "ubuntu-web-01", "rhel-db-01")
        hosts = {n: _host(session, n) for n in names}
        nas2 = session.query(BackupTarget).filter(BackupTarget.name == NAS2).first()
        _clear(session, hosts[SOURCE])
        missing = [n for n, h in hosts.items() if h is None]
        if missing or nas2 is None:
            print(f"  missing {', '.join(missing) or 'the nas-2 target'} -- run "
                  "make screenshots-backups-seed and screenshots-backups-ent-seed first")
            session.commit()
            return
        _hypervisor(hosts[HYPERVISOR])
        _inventory(session, hosts[SOURCE])
        policy, snaps = _source_policy(session, hosts[SOURCE], nas2)
        _drills_and_clone(session, hosts[SOURCE], hosts[HYPERVISOR], policy, snaps)
        _fleet(session, hosts)
        session.commit()
        print(f"  + {SOURCE} on {NAS2} ({len(snaps)} snapshots), {HYPERVISOR} a KVM host; "
              "weekly drills (one passed, one failed), a clone; two fleet restores")
    finally:
        session.close()


if __name__ == "__main__":
    main()
