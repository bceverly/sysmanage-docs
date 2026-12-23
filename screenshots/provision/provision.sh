#!/usr/bin/env bash
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

# Provision a clean Ubuntu VM with a running SysManage server + agent for taking
# documentation screenshots. Runs as root inside the Vagrant VM.
#
# This wraps the project's OWN install mechanism rather than reinventing it, so it
# tracks the real installer over time. The stages marked [VERIFY] are the ones to
# confirm against the current install flow on the first real run -- they invoke
# project scripts whose exact names/flags may evolve.
#
# Env in:  SYSMANAGE_ADMIN_PW  (admin password for the seeded instance)
set -euo pipefail

SRC=/srv/src
SERVER=/opt/sysmanage
AGENT=/opt/sysmanage-agent
ADMIN_USER="admin@sysmanage.org"
ADMIN_PW="${SYSMANAGE_ADMIN_PW:-ChangeMe-Dev-Only!}"

# The server's and agent's Python dependencies come from hash-locked copies of
# their requirements files kept in this repository (provision/*.lock.txt, built
# by `make locks`).  Each lock ends with "# input-sha256: <digest>" of the files
# it was compiled from; a lock older than the source it is installing for would
# install the wrong set of packages, so it stops here and says how to fix it.
require_current_lock() {
    lock="$1"
    shift
    want="$(cat "$@" | sha256sum | cut -d' ' -f1)"
    if ! grep -qx "# input-sha256: $want" "$lock"; then
        echo "ERROR: $(basename "$lock") is out of date: $* in $(pwd)" >&2
        echo "       changed after the lock was built." >&2
        echo "       To fix it, on the host:" >&2
        echo "         1. cd sysmanage-docs && make locks" >&2
        echo "         2. Run the screenshot target again." >&2
        exit 1
    fi
}

echo "=== [1/7] OS dependencies ==="
export DEBIAN_FRONTEND=noninteractive

# Ubuntu cloud images start apt-daily / unattended-upgrades on first boot, which
# races this script for the apt locks and kills the whole provision run:
#     E: Could not get lock /var/lib/apt/lists/lock. It is held by process N (apt)
# Hit on the Enterprise VM 2026-08-04, after the OSS and Professional VMs had
# already built -- i.e. it is a timing race, so it fails intermittently and
# re-running "fixes" it, which is exactly why it needs handling rather than luck.
#
# Three layers, because each covers a case the others miss: stop the timers so
# nothing NEW starts, wait out anything ALREADY running, and finally tell apt to
# wait rather than fail if something slips through later.
systemctl stop apt-daily.timer apt-daily-upgrade.timer >/dev/null 2>&1 || true
systemctl disable apt-daily.timer apt-daily-upgrade.timer >/dev/null 2>&1 || true
systemctl stop apt-daily.service apt-daily-upgrade.service >/dev/null 2>&1 || true
systemctl stop unattended-upgrades.service >/dev/null 2>&1 || true
# cloud-init installs packages too; let it finish rather than fight it.
if command -v cloud-init >/dev/null 2>&1; then
    cloud-init status --wait >/dev/null 2>&1 || true
fi

wait_for_apt() {
    local waited=0
    while pgrep -x apt >/dev/null 2>&1 \
       || pgrep -x apt-get >/dev/null 2>&1 \
       || pgrep -x dpkg >/dev/null 2>&1 \
       || pgrep -f unattended-upgrade >/dev/null 2>&1; do
        if [ "$waited" -ge 300 ]; then
            echo "  WARNING: apt still busy after ${waited}s -- continuing anyway"
            break
        fi
        if [ $((waited % 30)) -eq 0 ]; then
            echo "  waiting for the system's own apt to finish (${waited}s)..."
        fi
        sleep 5
        waited=$((waited + 5))
    done
}
wait_for_apt

# apt 2.4 (Ubuntu 22.04) honors this: block on a held lock instead of erroring.
echo 'DPkg::Lock::Timeout "600";' > /etc/apt/apt.conf.d/99-sysmanage-lock-timeout

# Point apt at the canonical archive before updating.
#
# The base box bakes in whatever mirror it was built against (currently
# mirrors.edge.kernel.org).  When that mirror's index cannot be refreshed apt
# does NOT fail -- it prints "Ign ... InRelease", silently keeps the stale
# package lists from the image, and the install then 404s on every single .deb
# because those exact versions have long been superseded.  Observed 2026-08-12:
# 17 consecutive "404 Not Found" fetches, which reads like a broken network
# rather than a stale index.
#
# archive.ubuntu.com is the canonical source and is what the mirrors mirror.
if [ -f /etc/apt/sources.list ]; then
    sed -i -E 's#https?://[^ ]*(archive\.ubuntu\.com|mirrors\.edge\.kernel\.org)/ubuntu#http://archive.ubuntu.com/ubuntu#g' \
        /etc/apt/sources.list
fi

# No DNSSEC validation in the resolver.  The vagrant box points
# systemd-resolved at 4.2.2.x / OpenDNS and validates DNSSEC through them;
# validation fails intermittently ("DNSSEC validation failed: missing-key")
# although the same servers answer plain queries fine.  apt then cannot resolve
# archive.ubuntu.com and logs nothing but "Tried to start delayed item ... but
# failed" (2026-10-11).  A throwaway screenshot VM gains nothing from it.
mkdir -p /etc/systemd/resolved.conf.d
printf '[Resolve]\nDNSSEC=no\n' > /etc/systemd/resolved.conf.d/90-no-dnssec.conf
systemctl restart systemd-resolved 2>/dev/null || true

# IPv4 only.  The libvirt NAT network gives the VM no IPv6 route, but
# archive.ubuntu.com publishes AAAA records and apt tries them first: the
# index refresh happened to get through over IPv4 and then EVERY package
# download failed "connect (101: Network is unreachable)" against 2620:2d:...
# (2026-10-11).  The VM never needs IPv6 to reach a mirror.
echo 'Acquire::ForceIPv4 "true";' > /etc/apt/apt.conf.d/99force-ipv4
# The same trap waits for curl (the Node tarball), pip and npm, which apt's setting
# does not reach: have the resolver hand out IPv4 addresses first, system-wide.
grep -q '^precedence ::ffff:0:0/96' /etc/gai.conf 2>/dev/null \
    || echo 'precedence ::ffff:0:0/96  100' >> /etc/gai.conf

# `apt-get update` exits 0 even when it could not refresh an index, so check
# explicitly: continuing with stale lists is what produced the 404 storm.
# mktemp, not a fixed /tmp name: this runs as root (MITRE "Lucky 13" #11).
APT_LOG="$(mktemp)"
apt-get update -y 2>&1 | tee "$APT_LOG"
if grep -qE '^(Ign|Err)' "$APT_LOG"; then
    echo "  apt index refresh was incomplete -- retrying once:"
    grep -E '^(Ign|Err)' "$APT_LOG" | head -5
    apt-get update -y 2>&1 | tee "$APT_LOG"
    if grep -qE '^Err' "$APT_LOG"; then
        echo "ERROR: apt cannot refresh its package index." >&2
        echo "       Installing against stale lists 404s on every package," >&2
        echo "       which looks like a network fault but is not." >&2
        grep -E '^Err' "$APT_LOG" | head -10 >&2
        exit 1
    fi
fi

apt-get install -y postgresql postgresql-contrib python3 python3-venv python3-pip \
    gettext build-essential libpq-dev git rsync curl jq ca-certificates gnupg
# The web UI is React + Vite, which needs Node 18+. Ubuntu's default 'nodejs' is
# Node 12 -- Vite crashes on its optional-chaining call syntax (enableCompileCache?.()).
# Install the pinned Node 22 LTS release tarball from nodejs.org (it carries a
# matching npm) unless a current one is already there.  22.22+ specifically:
# react-router 8 declares engines node >=22.22.0.
#
# The tarball is checked against two digests pinned here, never fetched next to
# it: the SHA-256 nodejs.org publishes in the release's SHASUMS256.txt and our
# own SHA-512 of the same file.  (It replaced NodeSource's setup script piped
# into bash, which ran whatever that URL served on the day.)  To move to a
# newer 22.x: set NODE_VERSION, copy the two linux tarballs' lines from
# https://nodejs.org/dist/<version>/SHASUMS256.txt, and run sha512sum on each
# downloaded tarball for the SHA-512s.
NODE_VERSION=v22.24.0
NODE_PREFIX=/usr/local/lib/nodejs
if ! node -e 'const [a,b]=process.versions.node.split(".").map(Number);process.exit(a>22||(a===22&&b>=22)?0:1)' 2>/dev/null; then
    case "$(uname -m)" in
        x86_64)
            NODE_ARCH=x64
            NODE_SHA256=d97f6cf3dcda8aac8401ffc168b0e6b6debb387a10816752e40e4bc88de33fa2
            NODE_SHA512=e1d50aa71e315ed29d37c7e0cbe15f8572380ace91041273b5e77a14c42e2930bc49083cfbb7ca3f904c140c38070075e84b12465da3ad0a638f04165039f87d
            ;;
        aarch64)
            NODE_ARCH=arm64
            NODE_SHA256=2c80687029b236cb3db838be270e061391b6cee0bf32ac9aa303a3f15c405152
            NODE_SHA512=b3a1e33ed76743dc392d93e28ee4c4923ff79c0700b99c880501fab7782e21a2b68b5725250a6ca35055771337a927e48ff596e2e2973067f2053c04769ef61a
            ;;
        *)
            echo "ERROR: no pinned Node $NODE_VERSION tarball for $(uname -m)." >&2
            echo "       Add its two digests to the case statement in provision.sh." >&2
            exit 1
            ;;
    esac
    echo "Installing Node $NODE_VERSION ($NODE_ARCH) from nodejs.org..."
    # Purge the distro Node 12 stack first so no old node or npm is left on
    # PATH beside the new one.
    apt-get purge -y libnode-dev libnode72 nodejs npm >/dev/null 2>&1 || true
    apt-get autoremove -y >/dev/null 2>&1 || true
    NODE_TARBALL="node-$NODE_VERSION-linux-$NODE_ARCH.tar.xz"
    NODE_TMP="$(mktemp -d)"
    curl -fsSL -o "$NODE_TMP/$NODE_TARBALL" "https://nodejs.org/dist/$NODE_VERSION/$NODE_TARBALL"
    if ! echo "$NODE_SHA256  $NODE_TMP/$NODE_TARBALL" | sha256sum -c --quiet - \
        || ! echo "$NODE_SHA512  $NODE_TMP/$NODE_TARBALL" | sha512sum -c --quiet -; then
        echo "ERROR: $NODE_TARBALL does not match its pinned SHA-256 and SHA-512." >&2
        echo "       Nothing was installed.  Download it again; if it still does not" >&2
        echo "       match, do not use it: compare with nodejs.org's SHASUMS256.txt." >&2
        rm -rf "$NODE_TMP"
        exit 1
    fi
    rm -rf "${NODE_PREFIX:?}/node-$NODE_VERSION-linux-$NODE_ARCH"
    mkdir -p "$NODE_PREFIX"
    tar -xJf "$NODE_TMP/$NODE_TARBALL" -C "$NODE_PREFIX"
    rm -rf "$NODE_TMP"
    for bin in node npm npx corepack; do
        ln -sfn "$NODE_PREFIX/node-$NODE_VERSION-linux-$NODE_ARCH/bin/$bin" "/usr/local/bin/$bin"
    done
    hash -r
    node --version
fi

echo "=== [2/7] copy working copies into /opt (never mutate the synced source) ==="
# On a RE-provision the previous stack is still running; its Vite dev server
# keeps writing into frontend/node_modules/.vite, which races the 'rm -rf'
# below and aborts it with "Directory not empty". Stop the old stack (and kill
# any stragglers holding files) before removing the trees so re-provisioning an
# existing box works, not just a fresh one.
if [ -d "$SERVER" ]; then ( cd "$SERVER" && make stop >/dev/null 2>&1 ) || true; fi
pkill -f 'vite' 2>/dev/null || true
pkill -f '/opt/sysmanage' 2>/dev/null || true
sleep 2
rm -rf "$SERVER" "$AGENT"
cp -a "$SRC/sysmanage" "$SERVER"
cp -a "$SRC/sysmanage-agent" "$AGENT"

echo "=== [3/7] PostgreSQL: role + database ==="
systemctl enable --now postgresql
# Run from /tmp: the provisioner's CWD is /home/vagrant, which the postgres user
# can't enter, and psql prints a "could not change directory" warning otherwise.
cd /tmp
sudo -u postgres psql -tc "SELECT 1 FROM pg_roles WHERE rolname='sysmanage'" | grep -q 1 || \
    sudo -u postgres psql -c "CREATE ROLE sysmanage LOGIN PASSWORD 'sysmanage';"
sudo -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname='sysmanage'" | grep -q 1 || \
    sudo -u postgres createdb -O sysmanage sysmanage

echo "=== [4/7] server config (/etc/sysmanage.yaml) ==="
# Self-referencing, HTTP dev mode so no certs are needed for screenshots.
#
# Two deliberate choices to avoid the red "Configuration Security Warning" banner
# (backend/api/security.py checks for these):
#   * NO security.admin_userid / admin_password -- leaving default admin creds in the
#     YAML trips the banner. The admin user is instead created directly in stage [5]
#     via create_admin_user(), so the YAML creds aren't needed.
#   * email.enabled: true with smtp.host=localhost -- the email service treats
#     "localhost" as configured without credentials, so email is "on" for the UI
#     (it doesn't need to actually send for screenshots).
cat > /etc/sysmanage.yaml <<YAML
registry:
  host: localhost
  port: 5432
  user: sysmanage
  password: sysmanage
  name: sysmanage
api:
  host: 0.0.0.0
  port: 8080
  # The seeders and capture run on the HOST and reach VM_IP:8080 directly;
  # this VM has no nginx and lives on a private libvirt NAT network.  Without
  # this the Phase 22 bind policy turns 0.0.0.0 into 127.0.0.1 and every seed
  # fails "Connection refused" (2026-10-12).
  allow_public_bind: true
webui:
  host: 0.0.0.0
  port: 3000
  ssl: false
  https: false
security:
  jwt_secret: "dev-screenshot-secret-not-for-production"
email:
  enabled: true
  smtp:
    host: localhost
    port: 25
    use_tls: false
    use_ssl: false
    username: ""
    password: ""
    timeout: 30
  from_address: noreply@demo.sysmanage.org
  from_name: SysManage Demo
  templates:
    subject_prefix: "[SysManage]"
# PRIVACY: disable server-side GeoIP entirely. The server otherwise geolocates the
# public IP an agent reports (and the VM's own real agent would report the
# operator's real WAN IP), which would put a real home location on the /map view.
# With this off, NO IP is ever resolved; the demo map markers come solely from the
# fake coordinates seed_geo.sql writes directly into the host rows.
geo_lookup:
  enabled: false
# The demo hosts are REST fixtures with no agent behind them, so they never send
# a heartbeat. At the 5-minute default the monitor marks every approved host
# down (and active=false) partway through a capture run, which silently empties
# anything that resolves only ACTIVE hosts -- the config-management inventory
# counts land on "0 hosts" and the feature looks broken in the docs. A window
# longer than the life of the VM keeps the demo fleet up.
monitoring:
  heartbeat_timeout: 10080
YAML

echo "=== [5/7] install + migrate the server ==="
cd "$SERVER"
# The server needs Python 3.11+, and this box (Ubuntu 22.04) ships 3.10.  Build
# the venv from the interpreter the real server package uses: the system python3
# when it is new enough, else the pinned python-build-standalone build the
# server's own helper installs under /opt/sysmanage/python.  (The server's
# `make setup-venv` would only leave an existing venv alone, so it is not run.)
SERVER_PY="$(sh installer/python/install-python-linux.sh)" || {
    echo "No Python 3.11+ for the server (installer/python/install-python-linux.sh failed)"; exit 1; }
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    rm -rf .venv
    "$SERVER_PY" -m venv .venv
fi
# The project's Python dependencies (alembic, fastapi, sqlalchemy, ...) come
# from the hash-locked copy of its requirements.txt kept in this repository
# (provision/requirements-server.lock.txt), so the VM installs exactly the
# files that lock names and pip refuses anything else.
require_current_lock /vagrant/provision/requirements-server.lock.txt requirements.txt
echo "Installing Python dependencies (a few minutes)..."
.venv/bin/python -m pip install --require-hashes -r /vagrant/provision/requirements-server.lock.txt
# [VERIFY] OpenBAO bring-up + DB migration. `make migrate` runs the migration
# chain; on a multitenancy-enabled build this also needs OpenBAO running. For the
# OSS/collapsed screenshot build, the default single-DB path applies.
make migrate || { echo "migrate failed -- check deps / OpenBAO / DB config"; exit 1; }

# Initial admin user. The secure installer (scripts/_sysmanage_secure_installation.py)
# only creates this interactively, so we call its create_admin_user() directly with
# the four keys it actually reads (email/password/first_name/last_name); 'email'
# becomes the login userid. On a re-provision the user already exists and the insert
# fails the unique constraint -- harmless, the '|| echo' swallows it.
.venv/bin/python - <<PY || echo "NOTE: admin user already exists (re-provision) or create-admin hook changed"
import sys
sys.path.insert(0, ".")
from scripts._sysmanage_secure_installation import create_admin_user
create_admin_user(
    {
        "email": "${ADMIN_USER}",
        "password": "${ADMIN_PW}",
        "first_name": "Admin",
        "last_name": "User",
    },
    salt=None,
)
PY

echo "=== [6/7] start the server (backend + frontend) ==="
# [VERIFY] `make start` launches backend + frontend (+ OpenBAO). For a headless VM
# it must run detached; adjust to the project's service/daemon mechanism.
nohup make start > /var/log/sysmanage-start.log 2>&1 &
sleep 30
curl -fsS http://localhost:8080/api/health >/dev/null 2>&1 && echo "backend up" || echo "backend not responding yet (see /var/log/sysmanage-start.log)"

echo "=== [7/7] configure + start the agent (gives one real, fully-populated host) ==="
cat > "$AGENT/sysmanage-agent.yaml" <<YAML
server:
  hostname: "127.0.0.1"
  port: 8080
  use_https: false
  verify_ssl: true
YAML
cd "$AGENT"
# The agent needs Python 3.11+ too, so its venv comes from the server's
# interpreter, and its dependencies from the hash-locked copy of its
# requirements.txt (+ constraints-test.txt, which its own setup-venv applies).
require_current_lock /vagrant/provision/requirements-agent.lock.txt requirements.txt constraints-test.txt
rm -rf .venv
"$SERVER_PY" -m venv .venv
./.venv/bin/python -m pip install --require-hashes -r /vagrant/provision/requirements-agent.lock.txt \
    || echo "WARNING: the agent's Python dependencies did not install; the VM will have no real host (see the pip output above)."
nohup ./.venv/bin/python main.py > /var/log/sysmanage-agent.log 2>&1 &

# ---- Licensed tiers (opt-in: SYSMANAGE_PRO=1, SYSMANAGE_TIER=professional|enterprise)
# Install the tier's Cython engines from the PREBUILT, versioned bundles the Pro+
# repo already ships (storage/modules/<code>/<ver>/<plat>/<arch>/<py>/<code>.tar.gz),
# drop in a self-signed license for that tier, and verify the engines load. We do
# NOT compile anything: a matching linux/x86_64/<py> bundle already exists for every
# engine, so building would just waste minutes AND drag in deadsnakes +
# python3.11..3.14 (build-modules-force loops every installed Python). The engine
# list + license modules/features are DERIVED from the tier (get_modules_for_tier /
# get_features_for_tier), so professional installs the Pro engines and enterprise
# installs the full Enterprise set. The box is LEFT licensed so the matching capture
# pass runs against loaded engines; the OSS shots come from the separate, never-
# licensed `make screenshots` run.
if [ "${SYSMANAGE_PRO:-0}" = "1" ]; then
    PRO=/srv/src/sysmanage-professional-plus
    SVPY=/opt/sysmanage/.venv/bin/python
    MODDIR=/var/lib/sysmanage/modules
    LICDIR=/var/lib/sysmanage/license
    # The server venv's Python ABI -- the ONLY version we install engines for.
    PYVER="$("$SVPY" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
    PLAT=linux; ARCH=x86_64
    # License tier to grant: professional | enterprise (default professional).
    TIER="${SYSMANAGE_TIER:-professional}"
    if [ ! -d "$PRO" ]; then
        echo "PRO: $PRO not synced -- run with SYSMANAGE_PRO=1 set before 'vagrant up'"; exit 1
    fi
    # Engines to install = exactly the modules this tier's license grants (derived
    # from the canonical signing-side definitions, minus proplus_core which is a
    # frontend plugin bundle handled separately). A professional build installs the
    # Pro engines; an enterprise build installs the full Enterprise set (federation,
    # air-gap, virtualization, observability, fleet, automation, IdP, mirroring, ...).
    ENGINES="$(PYTHONPATH="$PRO" "$SVPY" -c "from backend.licensing.features import get_modules_for_tier; print(' '.join(m for m in get_modules_for_tier('$TIER') if m != 'proplus_core'))")"
    if [ -z "$ENGINES" ]; then
        echo "PRO: could not resolve engine list for tier '$TIER'"; exit 1
    fi

    echo "=== [PRO 1/4] install prebuilt $TIER engines ($PLAT/$ARCH/$PYVER, NO compile) ==="
    mkdir -p "$MODDIR" "$LICDIR"
    for code in $ENGINES; do
        # Highest version that has a bundle for THIS Python ABI (sort -V on the
        # version dir, which is the 3rd path component under the module).
        # Prefer an exact CPython-ABI build (<py>, e.g. 3.10); fall back to the
        # abi3 (limited-API) build -- this mirrors the server's module_loader,
        # which loads a single abi3 .so on any CPython >= 3.10. Engines migrated
        # to abi3 (one .so per platform/arch), so the exact-<py> path usually no
        # longer exists and only linux/x86_64/abi3/<code>.tar.gz is present.
        # ``|| true``: with set -e + pipefail, a no-match ls would otherwise abort
        # the whole provision on the command substitution before the -z check.
        tb=""
        for _abi in "$PYVER" abi3; do
            tb="$(ls -1 "$PRO"/storage/modules/"$code"/*/"$PLAT"/"$ARCH"/"$_abi"/"$code".tar.gz 2>/dev/null \
                  | sort -V | tail -1 || true)"
            [ -n "$tb" ] && break
        done
        if [ -z "$tb" ]; then
            echo "  WARN: no $PLAT/$ARCH/$PYVER (or abi3) bundle for $code -- skipping (engine will not load)"
            continue
        fi
        # Extract into the same per-version layout module_loader produces, so the
        # engine's locales/ sit beside its .so for i18n binding.
        dest="$MODDIR/${code}_${PYVER}"
        rm -rf "$dest"; mkdir -p "$dest"
        tar -xzf "$tb" -C "$dest"
        # version dir is 4 levels up from the tarball: <ver>/<plat>/<arch>/<py>/<code>.tar.gz
        ver="$(basename "$(dirname "$(dirname "$(dirname "$(dirname "$tb")")")")")"
        echo "  $code v$ver"
    done

    # Frontend plugin bundles (IIFE JS): the Pro+ UI pages render from these. The
    # plugin loader / serving endpoint (backend/api/plugin_bundle.py) is a pure
    # filesystem glob of <modules_path>/*-plugin.iife.js -- no DB row, no download,
    # no per-file license check -- so we just drop the highest-version bundle for
    # each licensed module (engines + proplus_core) plus the top-level proplus
    # bootstrap into place. Architecture/Python-independent (it's browser JS).
    # NOTE: several Enterprise engines (virtualization, observability,
    # repository_mirroring, external_idp, both air-gap, federation_site) ship NO
    # frontend plugin bundle -- their UI is OSS-native (host-detail tabs / Settings
    # tabs gated on the engine being licensed), so a missing plugin here is normal.
    echo "  + frontend plugin bundles:"
    for code in $ENGINES proplus_core; do
        # ``|| true`` so a no-match ls doesn't abort provisioning (set -e + pipefail).
        pj="$(ls -1 "$PRO"/storage/modules/"$code"/*/"$code"-plugin.iife.js 2>/dev/null \
              | sort -V | tail -1 || true)"
        if [ -z "$pj" ]; then
            echo "    (no plugin bundle for $code -- OSS-native UI or none)"
            continue
        fi
        cp -f "$pj" "$MODDIR/${code}-plugin.iife.js"
        echo "    ${code}-plugin.iife.js"
    done
    # NOTE: do NOT copy the top-level storage/modules/proplus-plugin.iife.js.
    # It is a LEGACY monolithic bundle that re-registers a subset of the
    # contributions (health host-tab, vulnerabilities nav, CVE Database +
    # License settings tabs, compliance nav) that the per-engine bundles above
    # already provide. Shipping both double-registers those items, producing
    # duplicate menu entries / tabs. The per-engine bundles are the complete,
    # current set, so this file is pure overlap and is intentionally skipped.
    rm -f "$MODDIR/proplus-plugin.iife.js"

    echo "=== [PRO 2/4] register engines in proplus_module_cache (offline; no license server) ==="
    # The loader resolves each licensed engine through the proplus_module_cache
    # table; with no row it would try to download from the license server (which
    # this box has no URL for). Upsert one row per extracted engine .so so the
    # loader finds them locally on startup -- the same trick the air-gap overlay
    # installer uses.
    cd /opt/sysmanage && PYTHONPATH=/opt/sysmanage "$SVPY" - <<'PY'
import hashlib, json, platform
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy.orm import sessionmaker
from backend.persistence import db
from backend.persistence.models import ProPlusModuleCache

MODULES_DIR = Path("/var/lib/sysmanage/modules")
SYSTEM = platform.system().lower()
MACHINE = {"x86_64": "x86_64", "amd64": "x86_64",
           "aarch64": "aarch64", "arm64": "aarch64"}.get(
    platform.machine().lower(), platform.machine().lower())


def sha512(path):
    h = hashlib.sha512()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


Session = sessionmaker(bind=db.get_engine())
now = datetime.now(timezone.utc).replace(tzinfo=None)
inserted = updated = 0
with Session() as s:
    # Per-engine dirs are named "<code>_<pyver>" (e.g. health_engine_3.10).
    for d in sorted(MODULES_DIR.glob("*_[0-9].[0-9]*")):
        if not d.is_dir():
            continue
        pyv = d.name.rsplit("_", 1)[1]
        code = d.name[: -(len(pyv) + 1)]
        sos = sorted(d.glob("*.so"))
        if not sos:
            print(f"  no .so in {d}")
            continue
        so = sos[0]
        try:
            ver = json.loads((d / "metadata.json").read_text())["version"]
        except Exception:
            ver = "unknown"
        digest = sha512(so)
        row = (s.query(ProPlusModuleCache)
               .filter_by(module_code=code, platform=SYSTEM,
                          architecture=MACHINE, python_version=pyv)
               .first())
        if row is None:
            s.add(ProPlusModuleCache(
                module_code=code, version=ver, platform=SYSTEM,
                architecture=MACHINE, python_version=pyv,
                file_path=str(so), file_hash=digest, downloaded_at=now))
            inserted += 1
        else:
            row.version = ver
            row.file_path = str(so)
            row.file_hash = digest
            row.downloaded_at = now
            updated += 1
    s.commit()
print(f"  module cache: {inserted} inserted, {updated} updated")
PY

    echo "=== [PRO 3/4] self-signed $TIER license + public key ==="
    # pro_keygen mints an ephemeral keypair, signs a tier=$TIER license (modules +
    # features derived from the canonical tier definitions), and writes
    # public_key.pem so THIS box (and only this box) trusts it. Run under the
    # server venv with the Pro+ repo on sys.path (it has the signer + cryptography);
    # no separate Pro+ venv needed.
    TIER="$TIER" PRO_PLUS_DIR="$PRO" OUT_DIR="$LICDIR" "$SVPY" /vagrant/pro_keygen.py
    LIC="$(cat "$LICDIR/license.jwt")"
    LIC="$LIC" LICDIR="$LICDIR" "$SVPY" - <<'PY' || echo "  (yaml license inject failed)"
import os, yaml
cfg = yaml.safe_load(open('/etc/sysmanage.yaml'))
# phone_home_url="" is the crux: without it, config.config defaults it to the real
# license.sysmanage.org, and get_public_key_pem() fetches the PRODUCTION public key
# (overwriting our self-signed public_key.pem) so this demo license fails signature
# verification and the server drops to Community. Blanking it makes fetch fail fast,
# falling back to our cached self-signed key -- and disables the download/phone-home
# background tasks (they all guard on a truthy phone_home_url). Validation is purely
# local, so the engines activate offline.
# public_key_path names our self-signed key as the operator's own choice: the
# server trusts only the pinned license.sysmanage.org key in its cache file
# (ROADMAP 28.14, backend/licensing/public_key.py) and ignores any other key
# found there, so without it the demo license never validates and every
# licensed page comes out empty.
cfg['license'] = {
    'key': os.environ['LIC'],
    'modules_path': '/var/lib/sysmanage/modules',
    'phone_home_url': '',
    'public_key_path': os.path.join(os.environ['LICDIR'], 'public_key.pem'),
}
yaml.safe_dump(cfg, open('/etc/sysmanage.yaml', 'w'), sort_keys=False)
PY

    echo "=== [PRO 4/4] restart + verify loaded engines (box stays $TIER-licensed) ==="
    cd /opt/sysmanage && make stop >/dev/null 2>&1 || true
    nohup make start > /var/log/sysmanage-start.log 2>&1 &
    sleep 35
    echo "  server-info:"
    curl -fsS http://localhost:8080/api/v1/server-info 2>/dev/null \
        | "$SVPY" -c "import sys,json; d=json.load(sys.stdin); print('    tier:', d.get('license_tier'), '| loaded_engines:', d.get('loaded_engines'))" \
        2>/dev/null || echo "    (server-info unavailable -- check /var/log/sysmanage-start.log)"
fi

# ---- Multi-tenant SaaS tier (SYSMANAGE_PRO=1 SYSMANAGE_TIER=multitenant_saas) ----
# The licensed block above already installed the tier's engines (the Enterprise
# set plus multitenancy_engine) and signed a multitenant_saas license.  Multi-
# tenancy also needs OpenBAO: each tenant's database credentials are leased
# from its database secrets engine.  OpenBAO runs the way a developer's server
# runs it -- `make start` starts it from /opt/sysmanage/openbao.hcl and unseals
# it from /opt/sysmanage/.vault_credentials -- with its storage OUTSIDE
# /opt/sysmanage, so a re-provision (which recopies /opt/sysmanage) keeps the
# tenants' secrets.  A dev-mode OpenBAO would keep them in memory and lose them
# at the next restart, and a systemd OpenBAO would collide with the one
# `make start` launches on the same port.
#
# Then the product's own one-time bootstrap (scripts/provision_bootstrap.py,
# as root: token from the init material, Postgres role through peer auth) and
# multitenancy + self-service provisioning turned on.  The tenants themselves
# are made by seed_mt.py through the control-plane API, as an operator would.
if [ "${SYSMANAGE_PRO:-0}" = "1" ] && [ "${SYSMANAGE_TIER:-}" = "multitenant_saas" ]; then
    SVPY=/opt/sysmanage/.venv/bin/python
    BAO_VERSION=2.5.4
    BAO_DATA=/var/lib/openbao
    BAO_INIT="$BAO_DATA/init.json"

    echo "=== [MT 1/4] OpenBAO $BAO_VERSION (checksum-verified release, as the server package installs it) ==="
    if ! command -v bao >/dev/null 2>&1; then
        BAO_URL="https://github.com/openbao/openbao/releases/download/v${BAO_VERSION}"
        BAO_DEB="openbao_${BAO_VERSION}_linux_amd64.deb"
        BAO_TMP="$(mktemp -d)"
        curl -fsSL -o "$BAO_TMP/checksums-linux.txt" "$BAO_URL/checksums-linux.txt"
        curl -fsSL -o "$BAO_TMP/$BAO_DEB" "$BAO_URL/$BAO_DEB"
        expected="$(awk -v n="$BAO_DEB" '$2 == n || $2 == "*" n {print $1; exit}' "$BAO_TMP/checksums-linux.txt")"
        actual="$(sha256sum "$BAO_TMP/$BAO_DEB" | awk '{print $1}')"
        if [ -z "$expected" ] || [ "$expected" != "$actual" ]; then
            echo "MT: OpenBAO checksum mismatch (expected '$expected', got '$actual') -- refusing to install"; exit 1
        fi
        # Only the binary: the package's own openbao.service would hold port
        # 8200 against the OpenBAO `make start` runs.
        dpkg-deb -x "$BAO_TMP/$BAO_DEB" "$BAO_TMP/x"
        install -m 0755 "$(find "$BAO_TMP/x" -type f -name bao | head -1)" /usr/local/bin/bao
        rm -rf "$BAO_TMP"
    fi
    bao version

    echo "=== [MT 2/4] initialize + unseal (scripts/openbao_init_unseal.py) ==="
    mkdir -p "$BAO_DATA/data" /etc/sysmanage
    chmod 700 "$BAO_DATA"
    cat > /opt/sysmanage/openbao.hcl <<HCL
storage "file" {
  path = "$BAO_DATA/data"
}
listener "tcp" {
  address     = "127.0.0.1:8200"
  tls_disable = true
}
api_addr      = "http://127.0.0.1:8200"
disable_mlock = true
ui            = false
HCL
    cd /opt/sysmanage && make stop >/dev/null 2>&1 || true
    pkill -f 'bao server' 2>/dev/null || true
    sleep 2
    nohup bao server -config=/opt/sysmanage/openbao.hcl > /var/log/openbao-init.log 2>&1 &
    BAO_PID=$!
    "$SVPY" /opt/sysmanage/scripts/openbao_init_unseal.py \
        --addr http://127.0.0.1:8200 --keyfile "$BAO_INIT" \
        --app-token-file /etc/sysmanage/openbao-token
    # The credentials start-openbao.sh unseals from on every `make start`.
    "$SVPY" - "$BAO_INIT" > /opt/sysmanage/.vault_credentials <<'PY'
import json, sys
init = json.load(open(sys.argv[1]))
keys = init.get("unseal_keys") or init.get("keys_base64") or init.get("keys") or []
print(f"UNSEAL_KEY={keys[0]}")
print(f"ROOT_TOKEN={init['root_token']}")
PY
    chmod 600 /opt/sysmanage/.vault_credentials

    echo "=== [MT 3/4] provisioning bootstrap (scripts/provision_bootstrap.py) ==="
    BAO_ADDR=http://127.0.0.1:8200 "$SVPY" /opt/sysmanage/scripts/provision_bootstrap.py \
        --bao-init-file "$BAO_INIT"
    kill "$BAO_PID" 2>/dev/null || true
    sleep 2

    echo "=== [MT 4/4] multitenancy on + restart ==="
    "$SVPY" - <<'PY'
import yaml
cfg = yaml.safe_load(open('/etc/sysmanage.yaml'))
vault = cfg.setdefault('vault', {})
# token '' so the token file is used (a leftover dev-mode token would win).
vault.update({'enabled': True, 'url': 'http://127.0.0.1:8200', 'token': '',
              'token_file': '/etc/sysmanage/openbao-token', 'dev_mode': False,
              'verify_ssl': True})
cfg['multitenancy'] = {'enabled': True, 'self_service_provisioning': True}
yaml.safe_dump(cfg, open('/etc/sysmanage.yaml', 'w'), sort_keys=False)
PY
    cd /opt/sysmanage && make stop >/dev/null 2>&1 || true
    nohup make start > /var/log/sysmanage-start.log 2>&1 &
    sleep 40
    curl -fsS http://localhost:8080/api/v1/server-info 2>/dev/null \
        | "$SVPY" -c "import sys,json; d=json.load(sys.stdin); print('    tier:', d.get('license_tier'), '| multitenancy_engine loaded:', 'multitenancy_engine' in (d.get('loaded_engines') or []))" \
        2>/dev/null || echo "    (server-info unavailable -- check /var/log/sysmanage-start.log)"
fi

echo
echo "=== provision complete ==="
echo "Backend:  http://localhost:8080   Web UI: http://localhost:3000"
echo "Next (from the host): make screenshots-seed && make screenshots-capture"
