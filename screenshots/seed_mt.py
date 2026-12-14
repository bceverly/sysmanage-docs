#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Seed the multi-tenant screenshot tier through the control-plane API.

Runs from the host against the Multi-Tenant SaaS VM (after
``make screenshots-mt-build``), the way a platform operator sets a server up:

  1. two backup storage pools (a shared default pool and a dedicated one);
  2. three tenants, each auto-provisioned the product's own way -- its own
     ``tenant_<slug>`` database, OpenBAO role and placement, migrations, the
     default pool and its backup key vault;
  3. per tenant: an edition, a host quota, an email-domain allowlist, an
     enrollment token, the admin's grant and a backup quota; one tenant is
     placed on the dedicated pool (provisioned before the default pool
     exists, since a tenant already on a pool cannot be reassigned).

Demo hosts and backup usage live in each tenant's own database, which no
control-plane endpoint writes; seed_mt_tenant.py adds them inside the VM.

Idempotent: every step looks for what it would create first (tenants by slug,
pools by name, tokens by label, grants by tenant) or tolerates "already
there" answers, so a re-run changes nothing.  Unlike seed_fleet.py this one
FAILS the run when a tenant cannot be created or provisioned: the tier's
shots are worthless without them.
"""
from __future__ import annotations

import sys

from seed import ADMIN, _req, login

CP = "/v1/control-plane"
GIB = 1024**3
TIB = 1024**4

POOLS = [
    {
        "name": "Shared pool (us-east)",
        "location": "us-east datacenter, rack 14",
        "kind": "shared",
        "capacity_bytes": 40 * TIB,
        "storage_root": "/srv/backup-pools/shared",
        "host_mount_point": "/srv/backup-pools/shared",
        "seal_mode": "none",
        "transport": "proxy",
        "proxy_port": 8443,
        "is_default": True,
        "default_quota_bytes": 2 * TIB,
        "default_min_keep_last": 7,
        "notes": "Every new tenant starts here.",
    },
    {
        "name": "Dedicated pool (harbor)",
        "location": "us-east datacenter, rack 15",
        "kind": "dedicated",
        "capacity_bytes": 12 * TIB,
        "storage_root": "/srv/backup-pools/harbor",
        "host_mount_point": "/srv/backup-pools/harbor",
        "zfs_dataset_root": "tank/backups/harbor",
        "seal_mode": "zfs_snapshot",
        "transport": "proxy",
        "proxy_port": 8443,
        "is_default": False,
        "default_quota_bytes": 8 * TIB,
        "default_min_keep_last": 14,
        "notes": "Contracted single-tenant storage.",
    },
]

TENANTS = [
    {"name": "Northwind Clinics", "slug": "northwind", "edition": "enterprise",
     "domain": "northwindclinics.example", "max_hosts": 250,
     "quota_bytes": 2 * TIB, "pool": None, "default": True},
    {"name": "Bluewater Logistics", "slug": "bluewater", "edition": "professional",
     "domain": "bluewater-logistics.example", "max_hosts": 100,
     "quota_bytes": 1 * TIB, "pool": None, "default": False},
    {"name": "Harbor Credit Union", "slug": "harbor", "edition": "enterprise",
     "domain": "harborcu.example", "max_hosts": 500,
     "quota_bytes": 6 * TIB, "pool": "Dedicated pool (harbor)", "default": False},
]


def _ok(status: int) -> bool:
    return 200 <= status < 300


def _list(path: str, token: str) -> list:
    """The rows of a list endpoint: a bare list, or the one list in its
    body -- ``items``, or a named key such as ``tenants`` ({"tenants": [...],
    "total": n}, which this read as empty and so lost a tenant it had just
    made, 2026-12-03)."""
    status, body = _req("GET", path, token=token)
    if not _ok(status):
        return []
    if isinstance(body, list):
        return body
    if not isinstance(body, dict):
        return []
    if isinstance(body.get("items"), list):
        return body["items"]
    lists = [v for v in body.values() if isinstance(v, list)]
    return lists[0] if len(lists) == 1 else []


def _pools(token: str) -> dict:
    return {p["name"]: p for p in _list(f"{CP}/backup-pools", token)}


def seed_pools(token: str, wanted: list) -> dict:
    have = _pools(token)
    for pool in wanted:
        if pool["name"] in have:
            print(f"  = pool {pool['name']}")
            continue
        status, body = _req("POST", f"{CP}/backup-pools", token=token, body=pool)
        print(f"  {'+' if _ok(status) else '!'} pool {pool['name']} (HTTP {status})")
        if not _ok(status):
            print(f"    {body}")
    return _pools(token)


def ensure_tenant(token: str, spec: dict) -> dict:
    tenants = {t["slug"]: t for t in _list(f"{CP}/tenants", token)}
    if spec["slug"] not in tenants:
        status, body = _req("POST", f"{CP}/tenants", token=token, body={
            "name": spec["name"], "slug": spec["slug"], "edition": spec["edition"]})
        if not _ok(status) and status != 409:
            raise SystemExit(f"tenant {spec['slug']}: HTTP {status} {body}")
        tenants = {t["slug"]: t for t in _list(f"{CP}/tenants", token)}
        print(f"  + tenant {spec['name']}")
    else:
        print(f"  = tenant {spec['name']}")
    return tenants[spec["slug"]]


def ensure_provisioned(token: str, tenant: dict) -> None:
    tid = tenant["id"]
    status, body = _req("GET", f"{CP}/tenants/{tid}/placement", token=token)
    if _ok(status) and (body or {}).get("dbname"):
        print(f"    = provisioned ({body['dbname']})")
        return
    status, body = _req("POST", f"{CP}/tenants/{tid}/auto-provision", token=token,
                        body={"tier": "silo"})
    if not _ok(status):
        raise SystemExit(f"auto-provision {tenant['slug']}: HTTP {status} {body}")
    print(f"    + provisioned ({body.get('dbname')})")


def _admin_user_id(token: str) -> str | None:
    for user in _list(f"{CP}/users", token):
        if user.get("email", "").lower() == ADMIN.lower():
            return user["id"]
    status, body = _req("POST", f"{CP}/users", token=token, body={"email": ADMIN})
    return body.get("id") if _ok(status) else None


def _step(label: str, status: int, body) -> None:
    if _ok(status) or status == 409:
        print(f"    + {label}")
    else:
        print(f"    ! {label}: HTTP {status} {body}")


def seed_tenant_details(token: str, tenant: dict, spec: dict, admin_id, pools) -> None:
    tid = tenant["id"]
    _step("host quota", *_req("PATCH", f"{CP}/tenants/{tid}/limits", token=token,
                              body={"limits": {"max_hosts": spec["max_hosts"]}}))
    # The admin's grant BEFORE the tenant's email domain: a grant is checked
    # against the domain allowlist when it is made, and admin@sysmanage.org is
    # not in harborcu.example -- so every grant was refused and the tenant
    # switcher shot showed no tenants (2026-12-03).
    if admin_id:
        grants = [g for g in _list(f"{CP}/grants", token)
                  if g.get("tenant_id") == tid and g.get("user_id") == admin_id]
        if not grants:
            _step("admin grant", *_req("POST", f"{CP}/grants", token=token, body={
                "user_id": admin_id, "tenant_id": tid, "role": "admin",
                "is_default": spec["default"]}))
    domains = {d["domain"] for d in _list(f"{CP}/tenants/{tid}/email-domains", token)}
    if spec["domain"] not in domains:
        _step(f"domain {spec['domain']}", *_req(
            "POST", f"{CP}/tenants/{tid}/email-domains", token=token,
            body={"domain": spec["domain"]}))
    labels = {t.get("label") for t in _list(f"{CP}/tenants/{tid}/enrollment-tokens", token)}
    if "Data center rollout" not in labels:
        _step("enrollment token", *_req(
            "POST", f"{CP}/tenants/{tid}/enrollment-tokens", token=token,
            body={"label": "Data center rollout", "expires_in_days": 30, "max_uses": 200}))
    if spec["pool"] and spec["pool"] in pools:
        pool_id = pools[spec["pool"]]["id"]
        status, body = _req("GET", f"{CP}/tenants/{tid}/backup-storage", token=token)
        # On no pool the server answers JSON null, which seed._req hands back
        # as {"_raw": "null"} -- truthy, so this skipped putting Harbor on its
        # pool (2026-12-03).
        if not (_ok(status) and body and body.get("_raw") != "null"):
            _step(f"moved to {spec['pool']}", *_req(
                "PUT", f"{CP}/tenants/{tid}/backup-storage", token=token,
                body={"pool_id": pool_id, "quota_bytes": spec["quota_bytes"],
                      "min_keep_last": 14}))
    _step("backup quota", *_req("PATCH", f"{CP}/tenants/{tid}/backup-quota", token=token,
                                body={"quota_bytes": spec["quota_bytes"],
                                      "alert_percent": 85, "grace_days": 7}))


def main() -> int:
    token = login()
    status, body = _req("GET", f"{CP}/status", token=token)
    if not _ok(status) or not body.get("multitenancy_enabled"):
        print(f"multitenancy is not enabled on this server (HTTP {status}: {body});"
              " run make screenshots-mt-build first")
        return 1
    print("Seeding the multi-tenant tier via /api/v1/control-plane ...")
    admin_id = _admin_user_id(token)
    # Auto-provisioning puts a new tenant on the DEFAULT pool, and a tenant on
    # a pool cannot be moved by assignment (409).  So the tenants that belong
    # on the dedicated pool are provisioned while no default pool exists yet
    # (a fresh VM) and then assigned; the shared default pool comes after.
    dedicated = [s for s in TENANTS if s["pool"]]
    shared = [s for s in TENANTS if not s["pool"]]
    pools = seed_pools(token, [p for p in POOLS if not p["is_default"]])
    for spec in dedicated:
        tenant = ensure_tenant(token, spec)
        ensure_provisioned(token, tenant)
        seed_tenant_details(token, tenant, spec, admin_id, pools)
    pools = seed_pools(token, [p for p in POOLS if p["is_default"]])
    for spec in shared:
        tenant = ensure_tenant(token, spec)
        ensure_provisioned(token, tenant)
        seed_tenant_details(token, tenant, spec, admin_id, pools)
    print("multi-tenant control plane seeded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
