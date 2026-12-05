#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Seed the federation controller's view of backups across sites.

Runs INSIDE the Enterprise screenshot VM against the sysmanage ORM, AFTER
seed_ent.py (it uses that seeder's federation sites and their directory
hosts).  Apply via:  make screenshots-backups-ent-seed.  The shots
render only under federation_role=coordinator, so they are captured in
screenshots-ent-roles Pass A.

WHAT IT HAS TO SHOW, AND WHY
----------------------------
  * Each enrolled site's latest backup STATUS, as the site pushes it up --
    recorded through the controller's own ingest service
    (federation_rollup_service.record_backup_rollup_snapshot), so the row is
    exactly what a real push leaves: its backup targets (name, location,
    default, hosts, how full, needs attention) and never a path; its hosts
    by status, verification and restore readiness; the oldest last good
    backup; and the few hosts that need a look at the site.
      - us-east-1: healthy, two targets (its own nas and "Offsite" in DC2).
      - eu-west-1: one host failed and one overdue, its target 88% full.
      - ap-south-1 (degraded link): its offsite target needs attention and
        three hosts were never backed up.
  * Two fleet-wide backup tag policies (backup_tag_policy) on the
    controller's Policies page, each assigned to the three enrolled sites:
    acknowledged by us-east-1 and eu-west-1; ap-south-1 still pending for
    the newer version of one, an error on the other (its link is degraded).

The pending site (us-west-2) has no status yet.  Idempotent: clears the
backup rollups and the two named policies first.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import sessionmaker

from backend.persistence import db
from backend.persistence.models import (
    FederationBackupRollup,
    FederationHostDirectory,
    FederationPolicy,
    FederationPolicyAssignment,
    FederationSite,
)
from backend.services import federation_rollup_service as rollup_svc

AUTHOR = "admin@sysmanage.org"
NOW = datetime.now(timezone.utc).replace(tzinfo=None)
GB = 1_000_000_000

# site -> what it reports: targets, hosts by status, verification, readiness,
# hours since its oldest good backup, repository bytes, attention hosts
# (directory host index, status, hours since last good or None for never)
ROLLUPS = {
    "us-east-1": {
        "targets": [
            {"name": "nas", "location": "DC1", "is_default": True, "hosts": 118,
             "problem": False, "used_percent": 61.4},
            {"name": "Offsite", "location": "DC2", "is_default": False, "hosts": 24,
             "problem": False, "used_percent": 37.9},
        ],
        "status": {"ok": 140, "running": 2},
        "verification": {"verified": 131, "unverified": 9, "running": 2},
        "readiness": {"ready": 138, "unproven": 4, "rpo_breached": 0, "never_backed_up": 0},
        "oldest_hours": 26, "bytes": 18_400 * GB, "attention": [],
    },
    "eu-west-1": {
        "targets": [
            {"name": "nas", "location": "Dublin", "is_default": True, "hosts": 87,
             "problem": False, "used_percent": 88.2},
        ],
        "status": {"ok": 85, "failed": 1, "overdue": 1},
        "verification": {"verified": 80, "unverified": 6, "failed": 1},
        "readiness": {"ready": 82, "unproven": 3, "rpo_breached": 2, "never_backed_up": 0},
        "oldest_hours": 61, "bytes": 9_150 * GB,
        "attention": [(0, "failed", 61), (1, "overdue", 50)],
    },
    "ap-south-1": {
        "targets": [
            {"name": "nas", "location": "Singapore", "is_default": True, "hosts": 50,
             "problem": False, "used_percent": 44.0},
            {"name": "Offsite", "location": "Jurong", "is_default": False, "hosts": 0,
             "problem": True, "used_percent": None},
        ],
        "status": {"ok": 50, "never": 3},
        "verification": {"verified": 47, "off": 3},
        "readiness": {"ready": 47, "unproven": 3, "rpo_breached": 0, "never_backed_up": 3},
        "oldest_hours": 30, "bytes": 4_870 * GB,
        "attention": [(0, "never", None), (1, "never", None), (2, "never", None)],
    },
}

POLICIES = [
    # (name, description, definition, version)
    ("Web servers: nightly, 30 kept",
     "Every site's web tier backs up to its off-site target.",
     {"name": "Web servers", "tag": "web", "priority": 50, "enabled": True,
      "settings": {"interval_hours": 24, "window_start_hour": 2, "keep_last": 30},
      "target": {"name": "Offsite"}}, 2),
    ("Databases: every 6 hours, 60 kept",
     "Database hosts back up four times a day to the site's default target.",
     {"name": "Databases", "tag": "database", "priority": 40, "enabled": True,
      "settings": {"interval_hours": 6, "window_start_hour": None, "keep_last": 60},
      "target": {"location": "DC1"}}, 1),
]
# site -> (status for the web policy, status for the database policy)
PUSH = {
    "us-east-1": ("acknowledged", "acknowledged"),
    "eu-west-1": ("acknowledged", "acknowledged"),
    "ap-south-1": ("pending", "error"),
}
PUSH_ERROR = "Site unreachable: connection timed out after 30 s"


def _clear(session):
    session.query(FederationBackupRollup).delete()
    names = [p[0] for p in POLICIES]
    ids = [p.id for p in session.query(FederationPolicy).filter(
        FederationPolicy.name.in_(names))]  # fmt: skip
    if ids:
        session.query(FederationPolicyAssignment).filter(
            FederationPolicyAssignment.policy_id.in_(ids)).delete(synchronize_session=False)
        session.query(FederationPolicy).filter(
            FederationPolicy.id.in_(ids)).delete(synchronize_session=False)
    session.flush()


def _ago(hours):
    return (NOW - timedelta(hours=hours)).isoformat() if hours is not None else None


def _rollup(session, site, spec):
    directory = (session.query(FederationHostDirectory)
                 .filter(FederationHostDirectory.site_id == site.id)
                 .order_by(FederationHostDirectory.fqdn).all())  # fmt: skip
    attention = [{"host_id": str(directory[i].host_id), "fqdn": directory[i].fqdn,
                  "status": status, "last_good_at": _ago(hours)}
                 for i, status, hours in spec["attention"] if i < len(directory)]  # fmt: skip
    body = {
        "configured": True,
        "target_problem": any(t["problem"] for t in spec["targets"]),
        "hosts_with_policy": sum(spec["status"].values()),
        "attention_count": len(spec["attention"]),
        "never_backed_up": spec["status"].get("never", 0),
        "repository_bytes": spec["bytes"],
        "oldest_last_good_at": _ago(spec["oldest_hours"]),
        "status_counts": spec["status"],
        "verification_counts": spec["verification"],
        "readiness_counts": spec["readiness"],
        "attention_hosts": attention,
        "targets": spec["targets"],
    }
    rollup_svc.record_backup_rollup_snapshot(
        session, site_id=site.id, body=body, snapshot_at=NOW - timedelta(minutes=4))


def _policies(session, sites):
    for index, (name, description, definition, version) in enumerate(POLICIES):
        policy = FederationPolicy(
            id=uuid.uuid4(), policy_type="backup_tag_policy", name=name,
            description=description, definition_json=json.dumps(definition),
            version=version, created_by=AUTHOR, created_at=NOW - timedelta(days=12),
            updated_at=NOW - timedelta(days=1 if version > 1 else 12), is_active=True,
        )  # fmt: skip
        session.add(policy)
        session.flush()
        for site_name, statuses in PUSH.items():
            site = sites.get(site_name)
            if site is None:
                continue
            status = statuses[index]
            done = status == "acknowledged"
            session.add(FederationPolicyAssignment(
                policy_id=policy.id, site_id=site.id,
                assigned_at=NOW - timedelta(days=12), assigned_by=AUTHOR,
                push_status=status,
                last_push_attempt_at=NOW - timedelta(minutes=20 if done else 6),
                last_push_error=PUSH_ERROR if status == "error" else None,
                push_attempts=3 if status == "error" else 1,
                pushed_version=version if done else (version - 1 or None),
            ))  # fmt: skip


def main() -> None:
    session = sessionmaker(bind=db.get_engine())()
    try:
        _clear(session)
        sites = {s.name: s for s in session.query(FederationSite).all()}
        missing = [name for name in ROLLUPS if name not in sites]
        if missing:
            print(f"  missing federation sites {', '.join(missing)} -- run "
                  "make screenshots-ent-seed first")
            session.commit()
            return
        for name, spec in ROLLUPS.items():
            _rollup(session, sites[name], spec)
        _policies(session, sites)
        session.commit()
        print(f"  + backup status for {len(ROLLUPS)} sites; {len(POLICIES)} backup tag "
              "policies assigned to them")
    finally:
        session.close()


if __name__ == "__main__":
    main()
