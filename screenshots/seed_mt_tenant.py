# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Seed each tenant's own database for the multi-tenant screenshot tier.

Runs INSIDE the Multi-Tenant SaaS VM (make screenshots-mt-seed pipes it in),
after seed_mt.py has created and auto-provisioned the tenants.  The control
plane never writes a tenant's hosts or its metered backup usage -- agents and
the storage meter do -- so this fills them the way seed_ent.py fills engine
tables: deterministic completed-state rows, written through the product's own
routing (the multitenancy engine bridged in, ``tenant_scope`` +
``resolve_engine``), so every row lands in that tenant's silo database and
nowhere else.

Per tenant: a handful of approved demo hosts, the metered ``used_bytes`` on
its backup quota, and 31 days of usage samples (the operator's usage view).
One tenant is put over its alert threshold so the quota warning shows.

The provider's storage agent for the tenant's pool directory is enrolled in
the tenant's account and chosen as the pool target's storage host, as the
tenant does once that agent reports in (fleet-backups.html, "Storage from
your provider").  Without it the target card would say no storage host runs
its seals, prunes and checks.  A pool on restate-proxy takes that agent's
name as its proxy address the way the server's save path does, so the card
reads restate-proxy rather than "not set up yet".

Each tenant also gets its threat model, saved through the product's own
posture service as the questionnaire saves it: until one exists every page
carries the "No threat model yet" banner, which is not what these shots are
about.

Idempotent: hosts are matched by FQDN, usage samples by day; the quota row's
meter fields are overwritten.
"""
import asyncio
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import sessionmaker

logging.disable(logging.WARNING)

from backend.licensing.license_service import license_service  # noqa: E402
from backend.licensing.module_loader import module_loader  # noqa: E402
from backend.multitenancy import bridge  # noqa: E402
from backend.persistence.models import (  # noqa: E402
    BackupQuota,
    BackupTarget,
    BackupUsageSample,
    Host,
)
from backend.persistence.models.tenancy import RegistryTenant  # noqa: E402
from backend.persistence.partitions import (  # noqa: E402
    PARTITION_REGISTRY,
    PARTITION_TENANT,
    resolve_engine,
)
from backend.persistence.tenant_context import tenant_scope  # noqa: E402

GIB = 1024**3
AUTHOR = "admin@sysmanage.org"
# slug -> threat-model answers (the questionnaire's own option values)
THREAT_MODELS = {
    "northwind": {"org": "small_business", "data": ["health", "personal"],
                  "regs": ["hipaa"], "adversary": ["opportunistic", "targeted_criminal"],
                  "exposure": "some_exposed", "third_party": "yes", "admins": "few",
                  "downtime": "hours", "data_loss": "a_day", "risk": "low"},
    "bluewater": {"org": "small_business", "data": ["personal"], "regs": ["none_known"],
                  "adversary": ["opportunistic"], "exposure": "some_exposed",
                  "third_party": "yes", "admins": "few", "downtime": "hours",
                  "data_loss": "a_day", "risk": "medium"},
    "harbor": {"org": "enterprise", "data": ["payment_cards", "personal"],
               "regs": ["pci_dss"], "adversary": ["opportunistic", "targeted_criminal", "insider"],
               "exposure": "some_exposed", "third_party": "yes", "admins": "many",
               "downtime": "minutes", "data_loss": "minutes", "risk": "low"},
}  # fmt: skip
# What an agent that can run restate's storage jobs advertises.
STORAGE_CAPABILITIES = {"capabilities": ["backup"],
                        "commands": ["backup_configure", "backup_run", "backup_restore"]}

# slug -> (hosts, used bytes, daily growth in bytes)
TENANT_DATA = {
    "northwind": (
        [("nw-records-db-01", "Ubuntu", "24.04", "10.20.1.11"),
         ("nw-records-app-01", "Ubuntu", "24.04", "10.20.1.21"),
         ("nw-pacs-01", "RHEL", "9.5", "10.20.2.10"),
         ("nw-frontdesk-07", "Windows", "11", "10.20.9.57")],
        1530 * GIB, 9 * GIB,
    ),
    "bluewater": (
        [("bw-dispatch-01", "Debian", "12", "10.40.0.15"),
         ("bw-edi-gw-01", "Ubuntu", "22.04", "10.40.0.31"),
         ("bw-yard-kiosk-03", "Ubuntu", "24.04", "10.40.7.23")],
        930 * GIB, 6 * GIB,
    ),
    "harbor": (
        [("hcu-core-01", "RHEL", "9.5", "10.60.1.10"),
         ("hcu-core-02", "RHEL", "9.5", "10.60.1.11"),
         ("hcu-web-01", "Ubuntu", "24.04", "10.60.2.20"),
         ("hcu-atm-gw-01", "FreeBSD", "14.3", "10.60.3.5"),
         ("hcu-teller-12", "Windows", "11", "10.60.9.112")],
        3480 * GIB, 14 * GIB,
    ),
}


async def _start_engines():
    result = license_service.initialize(update_now=False)
    if asyncio.iscoroutine(result):
        await result
    module_loader.initialize()
    for code in ("multitenancy_engine", "advisor_engine"):
        if not await module_loader.ensure_module_available(code):
            raise SystemExit(f"{code} is not available -- is this the multitenant VM?")


def _tenants():
    with sessionmaker(bind=resolve_engine(PARTITION_REGISTRY))() as session:
        return [(str(t.id), t.slug) for t in session.query(RegistryTenant).all()]


def _seed_hosts(session, slug, hosts, now):
    have = {h.fqdn for h in session.query(Host).all()}
    added = 0
    for short, platform, release, ipv4 in hosts:
        fqdn = f"{short}.{slug}.example"
        if fqdn in have:
            continue
        session.add(Host(
            id=uuid.uuid4(), active=True, fqdn=fqdn, ipv4=ipv4,
            status="up", approval_status="approved", last_access=now,
            platform="Windows" if platform == "Windows" else (
                "FreeBSD" if platform == "FreeBSD" else "Linux"),
            platform_release=f"{platform} {release}",
            machine_architecture="x86_64",
        ))
        added += 1
    return added


def _seed_pool_storage(session, slug, now):
    """Enroll the provider's storage agent for this tenant's pool directory
    and make it the storage host of each pool target, as the tenant does on
    the target's Edit dialog.  A pool on restate-proxy then takes the agent's
    name as its proxy address through the server's own save-path helper
    (backup_proxy.adopt_storage_host), so the card reads restate-proxy."""
    from backend.services import backup_proxy  # noqa: PLC0415

    targets = (session.query(BackupTarget)
               .filter(BackupTarget.pool_id.isnot(None)).all())  # fmt: skip
    if not targets:
        return 0
    fqdn = f"{slug}-pool-storage.provider.example"
    host = session.query(Host).filter(Host.fqdn == fqdn).first()
    if host is None:
        host = Host(id=uuid.uuid4(), fqdn=fqdn, platform="Linux",
                    platform_release="Ubuntu 24.04", machine_architecture="x86_64")  # fmt: skip
        session.add(host)
    host.active, host.status, host.approval_status = True, "up", "approved"
    host.last_access = now
    host.ipv4 = "10.250.14.20"
    host.agent_capabilities = json.dumps(STORAGE_CAPABILITIES)
    session.flush()
    for target in targets:
        if target.storage_host_id is None:
            target.storage_host_id = host.id
        if str(target.storage_host_id) == str(host.id):
            backup_proxy.adopt_storage_host(target, host)
    return len(targets)


def _seed_threat_model(session, slug):
    """The tenant's threat model, once, through the real posture service."""
    from backend.services import posture_service  # noqa: PLC0415

    answers = THREAT_MODELS.get(slug)
    if answers is None or posture_service.current_threat_model(session) is not None:
        return False
    posture_service.save_threat_model(
        module_loader.get_module("advisor_engine"), session, answers, AUTHOR)
    return True


def _seed_usage(session, used, growth, now):
    quota = session.query(BackupQuota).order_by(BackupQuota.created_at).first()
    if quota is None:
        quota = BackupQuota(created_at=now, alert_percent=85, grace_days=7)
        session.add(quota)
    quota.used_bytes = used
    quota.metered_at = now
    quota.updated_at = now
    samples = {s.day: s for s in session.query(BackupUsageSample).all()}
    for back in range(31):
        day = (now - timedelta(days=back)).strftime("%Y-%m-%d")
        level = max(used - back * growth, growth)
        sample = samples.get(day) or BackupUsageSample(day=day)
        sample.pool_id = quota.pool_id
        sample.peak_bytes = level + growth // 3
        sample.last_bytes = level
        sample.quota_bytes = quota.quota_bytes
        sample.updated_at = now
        session.add(sample)


def main():
    asyncio.run(_start_engines())
    bridge.bridge_loaded_engine(module_loader.get_module("multitenancy_engine"))
    # Naive UTC, like the server's own DateTime columns.
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    tenants = _tenants()
    if not tenants:
        raise SystemExit("no tenants in the registry -- run make screenshots-mt-seed's"
                         " REST step (seed_mt.py) first")
    for tenant_id, slug in tenants:
        data = TENANT_DATA.get(slug)
        if data is None:
            print(f"  = {slug}: not a demo tenant, left alone")
            continue
        hosts, used, growth = data
        with tenant_scope(tenant_id):
            engine = resolve_engine(PARTITION_TENANT, tenant_id)
            with sessionmaker(bind=engine)() as session:
                added = _seed_hosts(session, slug, hosts, now)
                pooled = _seed_pool_storage(session, slug, now)
                modeled = _seed_threat_model(session, slug)
                _seed_usage(session, used, growth, now)
                session.commit()
        print(f"  + {slug} ({engine.url.database}): {added} new hosts,"
              f" {used // GIB} GiB used, {pooled} pool target(s) on its storage host"
              f"{', threat model saved' if modeled else ''}")
    print("tenant databases seeded.")


main()
