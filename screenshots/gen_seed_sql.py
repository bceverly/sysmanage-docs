#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Generate seed_inventory.sql from fixtures.json for the documentation screenshots.

Host hardware (CPU/memory), storage devices, network interfaces, and installed
software have NO REST ingestion path -- they normally arrive over the agent
WebSocket and are persisted by a background queue worker. Driving that reliably
from a throwaway fixture proved brittle, so for the screenshots we write the
inventory straight into the tables instead. Deterministic, and fixtures.json
stays the single source of truth.

Pending updates (and OS-upgrade candidates, which are pending updates with an
OS-release package manager) are written here too: agents report them over the
WebSocket only, and the REST updates report route is gone.

Writes seed_inventory.sql next to this script; the Makefile applies it inside the
VM via `psql -f /vagrant/seed_inventory.sql`.
"""
from __future__ import annotations

import json
import os
import re
import subprocess

HERE = os.path.dirname(__file__)

# Agent version shown on the demo hosts. Resolved fresh on every run (see main())
# to the most recent bceverly/sysmanage-agent tag via the GitHub API -- a simple
# curl, so there's no local agent checkout and no git dependency. The constant
# here is only the offline fallback; override with AGENT_VERSION=x.y.z.
AGENT_VERSION = "1.4.0"


def _latest_agent_tag() -> str | None:
    """Most recent vX.Y.Z(.B) tag of bceverly/sysmanage-agent via the GitHub API.
    Returns the version without a leading 'v', or None on any failure (offline,
    rate-limited, or no version tags)."""
    url = "https://api.github.com/repos/bceverly/sysmanage-agent/tags?per_page=100"
    try:
        res = subprocess.run(
            ["curl", "-fsSL", "-H", "Accept: application/vnd.github+json", url],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if res.returncode != 0:
            return None
        versions = []
        for tag in json.loads(res.stdout):
            match = re.fullmatch(r"v?(\d+(?:\.\d+)+)", (tag.get("name") or "").strip())
            if match:
                versions.append(match.group(1))
        if versions:
            versions.sort(key=lambda v: [int(p) for p in v.split(".")])
            return versions[-1]
    except Exception:
        return None
    return None


def _resolve_agent_version() -> str:
    """AGENT_VERSION env override -> latest sysmanage-agent tag -> offline fallback."""
    env = os.environ.get("AGENT_VERSION")
    if env and env.strip():
        return env.strip()
    return _latest_agent_tag() or AGENT_VERSION


def q(val) -> str:
    """SQL-quote a value (string -> 'escaped', None -> NULL, numbers/bools as-is)."""
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    return "'" + str(val).replace("'", "''") + "'"


def host_ref(fqdn: str) -> str:
    return f"(SELECT id FROM \"host\" WHERE fqdn={q(fqdn)})"


def first_ipv4(ips: list) -> str | None:
    for ip in ips or []:
        if ":" not in ip:
            return ip
    return None


def _manager(h: dict) -> str:
    """The package manager the host's own distribution uses."""
    platform = h.get("platform")
    if platform != "Linux":
        return {"FreeBSD": "pkg", "Windows": "winget", "Darwin": "brew"}.get(platform, "apt")
    release = (h.get("platform_release") or "").lower()
    if any(name in release for name in ("red hat", "rhel", "rocky", "alma", "fedora", "centos")):
        return "dnf"
    if "suse" in release:
        return "zypper"
    return "apt"


# Believable pending updates per package manager: real package names with
# plausible current -> available versions (the seed used to show "sec-pkg-0",
# 1.0.0 -> 1.0.1, and apt on the RHEL host).
_CATALOG = {
    "apt": {
        "security": [("openssl", "3.0.13-0ubuntu3.4", "3.0.13-0ubuntu3.5"), ("libssh-4", "0.10.6-2build2", "0.10.6-2ubuntu0.1"),
                     ("sudo", "1.9.15p5-3ubuntu5", "1.9.15p5-3ubuntu5.1"), ("curl", "8.5.0-2ubuntu10.4", "8.5.0-2ubuntu10.5")],
        "system": [("linux-image-generic", "6.8.0.47.47", "6.8.0.48.48"), ("systemd", "255.4-1ubuntu8.4", "255.4-1ubuntu8.5"),
                   ("libc6", "2.39-0ubuntu8.3", "2.39-0ubuntu8.4"), ("tzdata", "2024a-3ubuntu1.1", "2025b-0ubuntu0.24.04"),
                   ("dpkg", "1.22.6ubuntu6.1", "1.22.6ubuntu6.2")],
        "application": [("nginx", "1.24.0-2ubuntu7.1", "1.24.0-2ubuntu7.2"), ("python3-urllib3", "2.0.7-1", "2.0.7-1ubuntu0.1")],
    },
    "dnf": {
        "security": [("openssl-libs", "3.2.2-6.el10", "3.2.2-6.el10_0.1"), ("kernel", "6.12.0-55.9.1.el10", "6.12.0-55.12.1.el10")],
        "system": [("glibc", "2.39-37.el10", "2.39-38.el10"), ("systemd", "256-14.el10", "256-16.el10")],
        "application": [("postgresql-server", "16.8-1.el10", "16.9-1.el10")],
    },
    "zypper": {
        "security": [("openssl-3", "3.1.4-150600.5.21", "3.1.4-150600.5.24")],
        "system": [("kernel-default", "6.4.0-150600.23.33", "6.4.0-150600.23.38")],
        "application": [("nginx", "1.21.5-150600.10.6", "1.21.5-150600.10.9")],
    },
    "pkg": {
        "security": [("openssl", "3.0.15_1,1", "3.0.16,1"), ("curl", "8.11.1", "8.12.1")],
        "system": [("pkg", "2.0.6", "2.1.0")],
        "application": [("git", "2.47.1", "2.48.1")],
    },
    "winget": {
        "security": [("Microsoft.Edge", "131.0.2903.112", "132.0.2957.115"), ("Google.Chrome", "131.0.6778.205", "132.0.6834.84"),
                     ("Mozilla.Firefox", "133.0.3", "134.0.1"), ("Git.Git", "2.47.1", "2.48.1")],
        "system": [("Microsoft.VCRedist.2015+.x64", "14.40.33816.0", "14.42.34433.0")],
        "application": [("Microsoft.PowerShell", "7.4.6.0", "7.5.0.0"), ("Notepad++.Notepad++", "8.7.4", "8.7.5"),
                        ("7zip.7zip", "24.08", "24.09")],
    },
    "brew": {
        "security": [("openssl@3", "3.4.0", "3.4.1")],
        "system": [("python@3.13", "3.13.1", "3.13.2")],
        "application": [("git", "2.47.1", "2.48.1"), ("wget", "1.25.0", "1.25.0_1")],
    },
}


def _pending_updates(h: dict) -> list[dict]:
    """The host's pending updates as package_update column values."""
    u = h.get("updates", {})
    manager = _manager(h)
    names = _CATALOG[manager]
    rows = []
    for kind in ("security", "system", "application"):
        for i in range(u.get(kind, 0)):
            name, current, new = names[kind][i % len(names[kind])]
            rows.append({
                "package_name": name, "current_version": current, "available_version": new,
                "package_manager": manager,
                "update_type": "enhancement" if kind == "application" else kind,
                "size_bytes": 1048576, "requires_reboot": False,
            })
    # OS-upgrade candidate -> /os-upgrades page: an ordinary pending update whose
    # package manager is an OS-release one (ubuntu-release/freebsd-upgrade/...).
    up_os = h.get("os_upgrade")
    if up_os:
        rows.append({
            "package_name": up_os["package_name"],
            "current_version": up_os.get("current_version") or "unknown",
            "available_version": up_os.get("new_version"),
            "package_manager": up_os["package_manager"], "update_type": "enhancement",
            "size_bytes": up_os.get("update_size", 0),
            "requires_reboot": up_os.get("requires_reboot", True),
        })
    return rows


def update_sql(h: dict) -> list[str]:
    """SQL giving the host its pending updates, as the agent's WebSocket report
    (handle_package_updates_update) stores them: the host's rows replaced, and
    updates_updated_at stamped so the host reads as checked, not never-checked."""
    ref = host_ref(h["fqdn"])
    out = [f"DELETE FROM package_update WHERE host_id={ref};"]
    for row in _pending_updates(h):
        out.append(
            "INSERT INTO package_update (id, host_id, package_name, current_version, "
            "available_version, package_manager, update_type, size_bytes, requires_reboot, "
            "held, status, discovered_at, created_at, updated_at) VALUES (gen_random_uuid(), "
            f"{ref}, {q(row['package_name'])}, {q(row['current_version'])}, "
            f"{q(row['available_version'])}, {q(row['package_manager'])}, "
            f"{q(row['update_type'])}, {q(row['size_bytes'])}, {q(row['requires_reboot'])}, "
            "false, 'available', NOW(), NOW(), NOW());"
        )
    reboot = bool(h.get("updates", {}).get("requires_reboot", False))
    out.append(
        f"UPDATE \"host\" SET updates_updated_at=NOW(), reboot_required={q(reboot)} "
        f"WHERE fqdn={q(h['fqdn'])};"
    )
    return out


def main() -> int:
    # pylint: disable=global-statement  # module-level cache of the resolved agent
    # version, written once here so the SQL-emitting helpers can read it.
    global AGENT_VERSION
    AGENT_VERSION = _resolve_agent_version()
    print(f"  agent_version (demo hosts) = {AGENT_VERSION}")
    with open(os.path.join(HERE, "fixtures.json"), encoding="utf-8") as _fx:
        data = json.load(_fx)
    out = [
        "-- GENERATED by gen_seed_sql.py from fixtures.json -- do not edit by hand.",
        "-- Seeds host hardware/storage/network/software inventory and pending updates",
        "-- directly (no REST path exists for these). Idempotent: clears each host's rows first.",
        "",
    ]
    for h in data["hosts"]:
        # The pending-approval host stays as a bare fresh registration (no inventory,
        # no forced "up" status) so it reads as awaiting approval.
        if h.get("approve", True) is False:
            continue
        ref = host_ref(h["fqdn"])
        hw = h.get("hardware", {})
        fips = h.get("fips", {})
        arch = h.get("architecture")
        out.append(f"-- {h['fqdn']}")
        # OS-version + CPU/memory columns live on the host row; also stamp agent
        # version + up status. (OS columns feed the host-detail "Operating System"
        # pane and the dashboard OS-distribution tile.)  The fips_* columns feed
        # the Phase 14.4 FIPS Compliance dashboard + per-host FIPS tab; when a host
        # has no "fips" fixture block they seed as NULL (reads as "not applicable").
        out.append(
            "UPDATE \"host\" SET "
            f"platform={q(h.get('platform'))}, platform_release={q(h.get('platform_release'))}, "
            f"platform_version={q(h.get('platform_version'))}, "
            f"machine_architecture={q(arch)}, processor={q(arch)}, os_version_updated_at=NOW(), "
            f"cpu_vendor={q(hw.get('cpu_vendor'))}, cpu_model={q(hw.get('cpu_model'))}, "
            f"cpu_cores={q(hw.get('cpu_cores'))}, cpu_threads={q(hw.get('cpu_threads'))}, "
            f"cpu_frequency_mhz={q(hw.get('cpu_frequency_mhz'))}, "
            f"memory_total_mb={q(hw.get('memory_total_mb'))}, "
            f"fips_status={q(fips.get('status'))}, fips_enabled={q(fips.get('enabled'))}, "
            f"fips_available={q(fips.get('available'))}, "
            f"fips_kernel_enforced={q(fips.get('kernel_enforced'))}, "
            f"fips_vendor={q(fips.get('vendor'))}, "
            f"fips_package_version={q(fips.get('package_version'))}, "
            f"fips_updated_at={'NOW()' if fips else 'NULL'}, "
            f"agent_version={q(AGENT_VERSION)}, status='up', last_access=NOW() "
            f"WHERE fqdn={q(h['fqdn'])};"
        )
        # Storage devices.
        out.append(f"DELETE FROM storage_device WHERE host_id={ref};")
        for d in hw.get("storage_devices", []):
            out.append(
                "INSERT INTO storage_device (id, host_id, device_name, device_type, "
                "mount_point, filesystem, total_size_bytes, used_size_bytes, "
                "available_size_bytes, last_updated) VALUES (gen_random_uuid(), "
                f"{ref}, {q(d.get('name'))}, {q(d.get('device_type'))}, "
                f"{q(d.get('mount_point'))}, {q(d.get('filesystem'))}, "
                f"{q(d.get('total_size'))}, {q(d.get('used_size'))}, "
                f"{q(d.get('available_size'))}, NOW());"
            )
        # Network interfaces.
        out.append(f"DELETE FROM network_interface WHERE host_id={ref};")
        for n in hw.get("network_interfaces", []):
            out.append(
                "INSERT INTO network_interface (id, host_id, interface_name, "
                "mac_address, ipv4_address, netmask, mtu, speed_mbps, is_up, "
                "last_updated) VALUES (gen_random_uuid(), "
                f"{ref}, {q(n.get('name'))}, {q(n.get('mac_address'))}, "
                f"{q(first_ipv4(n.get('ip_addresses')))}, {q(n.get('subnet_mask'))}, "
                f"{q(n.get('mtu'))}, {q(n.get('speed_mbps'))}, "
                f"{q(n.get('is_active'))}, NOW());"
            )
        # Installed software.
        out.append(f"DELETE FROM software_package WHERE host_id={ref};")
        for p in h.get("software", []):
            out.append(
                "INSERT INTO software_package (id, host_id, package_name, "
                "package_version, package_description, package_manager, architecture, "
                "is_system_package, created_at, updated_at) VALUES (gen_random_uuid(), "
                f"{ref}, {q(p.get('package_name'))}, {q(p.get('version'))}, "
                f"{q(p.get('description'))}, {q(p.get('package_manager'))}, "
                f"{q(p.get('architecture'))}, false, NOW(), NOW());"
            )
        # Detected server roles (host-detail "Server Roles" tab). Integer PK is
        # auto-assigned, so it is omitted from the column list.
        out.append(f"DELETE FROM host_roles WHERE host_id={ref};")
        for r in h.get("roles", []):
            out.append(
                "INSERT INTO host_roles (host_id, role, package_name, "
                "package_version, service_name, service_status, is_active, "
                "detected_at, updated_at) VALUES ("
                f"{ref}, {q(r.get('role'))}, {q(r.get('package_name'))}, "
                f"{q(r.get('package_version'))}, {q(r.get('service_name'))}, "
                f"{q(r.get('service_status'))}, {q(r.get('is_active', True))}, "
                "NOW(), NOW());"
            )
        # SSL/TLS certificates (host-detail "Certificates" tab). Validity dates are
        # expressed relative to NOW() in fixtures (not_before_days/not_after_days) so
        # the inventory always looks freshly collected -- a negative not_after_days
        # would render as an expired cert.
        out.append(f"DELETE FROM host_certificates WHERE host_id={ref};")
        for c in h.get("certificates", []):
            nb = int(c.get("not_before_days", -30))
            na = int(c.get("not_after_days", 335))
            out.append(
                "INSERT INTO host_certificates (id, host_id, file_path, "
                "certificate_name, subject, issuer, not_before, not_after, "
                "serial_number, fingerprint_sha256, is_ca, key_usage, collected_at, "
                "created_at, updated_at) VALUES (gen_random_uuid(), "
                f"{ref}, {q(c.get('file_path'))}, {q(c.get('certificate_name'))}, "
                f"{q(c.get('subject'))}, {q(c.get('issuer'))}, "
                f"NOW() + ({nb} * INTERVAL '1 day'), "
                f"NOW() + ({na} * INTERVAL '1 day'), "
                f"{q(c.get('serial_number'))}, {q(c.get('fingerprint_sha256'))}, "
                f"{q(c.get('is_ca', False))}, {q(c.get('key_usage'))}, "
                "NOW(), NOW(), NOW());"
            )
        # Pending updates (Updates and OS Upgrades pages, host-detail Updates tab).
        out.extend(update_sql(h))
        out.append("")

    # Only made-up demo inventory goes in here (fixture hostnames, QEMU
    # 52:54:00 MACs, public certificate metadata); the fixture users and their
    # passwords are seeded over the REST API by seed.py, never written to SQL.
    sql = "\n".join(out) + "\n"
    with open(os.path.join(HERE, "seed_inventory.sql"), "w", encoding="utf-8") as fh:
        # codeql[py/clear-text-storage-sensitive-data] made-up demo inventory (MAC addresses) for screenshots; passwords never go here
        fh.write(sql)
    print(f"wrote seed_inventory.sql ({len(data['hosts'])} hosts)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
