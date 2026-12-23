#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Seed the commands a host refused by its own command policy, for the
security pages' screenshots (Verify It Yourself, What the Agent Can and
Cannot Do).

Runs INSIDE the screenshot VM against the sysmanage ORM, like the other
seeders.  Apply via:  make screenshots-security-seed

WHAT IT HAS TO SHOW, AND WHY
----------------------------
  * rhel-db-01's owner narrowed its agent to inventory and security scans
    (``command_policy: {allow: [inventory, security]}`` in its configuration
    file).  Three commands sent to it since were refused by the host: a
    reboot (system), a package install (updates) and a script (scripts).
  * The host page lists them in its "Refused by this host's command policy"
    banner, with the classes the host accepts; the audit log holds one
    entry per refusal.

THE REAL CODE PATH: each refusal goes through the server's own handling of
an agent's refused command result (backend/services/command_policy_refusals
record_if_refused), so the audit entries are written, and sealed into the
audit chain, exactly as a real refusal is.

Idempotent WITHOUT deleting anything: audit entries are chained, and
removing one would show as a gap.  A host that already has refusals in the
listing window is left as it is.

Run AFTER screenshots-seed (demo hosts).
"""

import uuid
from types import SimpleNamespace

from sqlalchemy.orm import sessionmaker

from backend.persistence import db
from backend.persistence.models import Host
from backend.services import command_policy_refusals

DOMAIN = "corp.northstar.io"
HOST = "rhel-db-01"
ALLOWED = ["inventory", "security"]
# Oldest first: the banner lists them newest first.
REFUSED = [
    ("install_packages", "updates"),
    ("execute_script", "scripts"),
    ("reboot_system", "system"),
]


def _result(command_type, command_class):
    """A command result as the agent sends it when its policy refuses."""
    return {
        "command_id": str(uuid.uuid4()),
        "command_type": command_type,
        "success": False,
        "error": (
            f"Refused by this host's command policy: {command_class} commands "
            "are not accepted here (command_policy.allow in the agent "
            "configuration file)."
        ),
        "result": {
            "refused": command_policy_refusals.REFUSAL_CODE,
            "command_class": command_class,
            "allowed_classes": ALLOWED,
        },
    }


def main():
    session = sessionmaker(bind=db.get_engine())()
    try:
        host = session.query(Host).filter(Host.fqdn == f"{HOST}.{DOMAIN}").first()
        if host is None:
            print(f"  ! {HOST}.{DOMAIN} not found: run make screenshots-seed first")
            raise SystemExit(1)
        if command_policy_refusals.recent_refusals(session, str(host.id)):
            print(f"  = {host.fqdn} already has refused commands; left as they are")
            return
        connection = SimpleNamespace(host_id=host.id, hostname=host.fqdn)
        for command_type, command_class in REFUSED:
            recorded = command_policy_refusals.record_if_refused(
                session, connection, _result(command_type, command_class)
            )
            if not recorded:
                print(f"  ! the server did not record the {command_type} refusal")
                raise SystemExit(1)
            # One commit per refusal, so each gets its own timestamp.
            session.commit()
        print(
            f"  + {len(REFUSED)} commands refused by {host.fqdn}'s command policy "
            f"(accepts: {', '.join(ALLOWED)})"
        )
    finally:
        session.close()


if __name__ == "__main__":
    main()
