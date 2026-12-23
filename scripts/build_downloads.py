#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Build the Download page (download/index.html) from data/downloads.yaml.

Nothing goes on the page unchecked.  The current release of the server and
the agent is the newest one any official channel serves (GitHub releases,
the Launchpad PPA, the mirror: scripts/current_release.py).  Each direct
download is tried at that version, then at earlier releases, newest first,
up to WALK_BACK of them; the newest one whose file AND checksum answer is
linked with its version, marked "a newer build is in progress" when it is not
the current release.  Each repository row shows what that repository holds
right now: the PPA per Ubuntu series and processor (Launchpad's API), Copr
per chroot, the openSUSE Build Service, the AUR, the Snap Store, and the
mirror's own APT and RPM repositories.

What a run confirmed is published as download/state.json and read back by
the next run (scripts/download_state.py).  A service that does not answer
(a timeout, a 5xx, DNS) never drops a row: the row keeps its last confirmed
entry.  Only a definitive "not there" for every version tried drops it, and a
page with fewer rows than the last good one is refused unless every row it
loses was dropped definitively.  Rows that lag their builder's usual delay
are written to an alerts file for the deploy's issues job.

    python scripts/build_downloads.py                 # rewrite download/index.html
    python scripts/build_downloads.py --out FILE --state-out FILE --alerts-out FILE
    python scripts/build_downloads.py --github        # also check Homebrew/winget
    python scripts/build_downloads.py --check         # offline: data and page agree

Exit status: 0 written; 1 the data or page is wrong; 2 nothing written (no
current release could be found, the previous state could not be read, or the
page would lose rows without a definitive reason) -- the page keeps its last
checked contents and --state-out gets the previous state unchanged.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

import download_state as ds
from current_release import Resolution, report, resolve_all
from release_fetch import (Fetcher, Unreachable, base_version, is_older, iso, newest,
                           now_utc)  # fmt: skip

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "data" / "downloads.yaml"
PAGE = REPO / "download" / "index.html"
STATE_URL = "https://sysmanage.org/download/state.json"
LAUNCHPAD = "https://api.launchpad.net/1.0/~bceverly/+archive/ubuntu/"
COPR = "https://copr.fedorainfracloud.org/api_3/package"
COPR_CHROOTS = "https://copr.fedorainfracloud.org/api_3/build-chroot/list"
OBS = "https://download.opensuse.org/repositories/home:/bryaneverly/"
AUR = "https://aur.archlinux.org/rpc/v5/info"
SNAP = "https://api.snapcraft.io/v2/snaps/info/"
RAW = "https://raw.githubusercontent.com/"
# How many releases a direct download may fall back through, the current one
# included.  The mirror keeps the last five versions (prune-r2.yml), so an
# older file would not be there anyway; past that the row is dropped.
WALK_BACK = 5
LAG_PREFIX = "Download lag: "
MIRROR_PREFIX = "Download mirror behind: "
SHA_RE = re.compile(r"\b[0-9a-fA-F]{64}\b")

# Data strings that are prose, rendered with their i18n key.
PROSE = {
    "all processors": "download.label.all",
    "Apple silicon and Intel": "download.label.mac",
    "Current releases": "download.release.current",
    "Rolling release": "download.release.rolling",
}


def chan_id(chan: dict) -> str:
    return chan["name"] + (f"/{chan['arch']}" if chan["kind"] == "rpm" else "")


class Checker:
    """What each channel and file holds for one product, recorded in the
    state book as it goes."""

    def __init__(self, fetch: Fetcher, repo: str, resolution: Resolution, github: bool,
                 book: ds.Book, pkg_tool: str = "") -> None:  # fmt: skip
        self.fetch, self.repo, self.github, self.book = fetch, repo, github, book
        self.product = resolution.product
        self.version = resolution.version or ""
        self.released = resolution.released()
        self.pkg_tool = pkg_tool
        self.notes: List[str] = []
        # (archive, series, arch) -> (version, publication link), from _ppa
        self.ppa_pubs: Dict[Tuple[str, str, str], Tuple[str, str]] = {}
        self.silent: set = set()  # channels that did not answer this run
        self.where = ("", "", "")  # (family id, family name, release) being built

    def url(self, path: str, version: Optional[str] = None) -> str:
        return f"{self.repo}/{path.format(v=version or self.version, pkg=self.pkg_tool)}"

    def key(self, *parts: str) -> str:
        return "|".join((self.product, self.where[0], self.where[2]) + parts)

    def title(self, processor: str) -> str:
        return f"{self.product} {self.where[1]} {self.where[2]} {processor}"

    def candidates(self) -> List[str]:
        older = [v for v in self.released if is_older(v, self.version)]
        return [self.version] + older[:WALK_BACK - 1]

    # -- repository channels -------------------------------------------------

    def channel(self, chan: dict) -> Optional[dict]:
        """``{"name", "current": [...], "older": {arch: version}, "listed"}``
        or None when the channel holds nothing for this row."""
        prefix = self.key("chan", chan_id(chan)) + "|"
        try:
            found = getattr(self, f"_{chan['kind']}")(chan)
        except Unreachable as error:
            self.silent.add(chan_id(chan))
            kept = self.book.kept_with_prefix(prefix, str(error))
            self.notes.append(f"{chan['name']} did not answer; kept {len(kept)} confirmed row(s): {error}")
            return self.shape(chan, {row["processor"]: row["version"] for _k, row in kept})
        if found is None:  # not checked in this run (--github not given)
            self.book.unchecked.update(k for k in self.book.previous.get("rows", {}) if k.startswith(prefix))
            return {"name": chan["name"], "current": [], "older": {}, "listed": True}
        found = {arch: ver for arch, ver in found.items() if ver}
        for arch, ver in found.items():
            self.book.confirm(prefix + arch, {
                "kind": "channel", "channel": chan["name"], "processor": arch, "version": ver,
                "title": self.title(arch)})  # fmt: skip
            if ver != self.version:
                self.notes.append(f"{chan['name']} {chan.get('series') or chan.get('repo') or ''}"
                                  f" {arch}: holds {ver}, not {self.version}")  # fmt: skip
        for key in self.book.previous.get("rows", {}):
            if key.startswith(prefix) and key[len(prefix):] not in found:
                self.book.drop(key, f"{chan['name']} no longer publishes it")
        if not found:
            self.notes.append(f"{chan['name']} {json.dumps(chan)}: nothing published")
            return None
        return self.shape(chan, found)

    def shape(self, chan: dict, found: Dict[str, str]) -> Optional[dict]:
        # A repository AHEAD of the newest release another channel names is
        # listed as current, never as "older version".
        current = [arch for arch, ver in found.items() if not is_older(ver, self.version)]
        older = {arch: ver for arch, ver in found.items() if is_older(ver, self.version)}
        if not current and not older:
            return None
        return {"name": chan["name"], "current": current, "older": older, "listed": False,
                "url": chan.get("page", "").format(**chan) or None}  # fmt: skip

    def _ppa(self, chan: dict) -> Dict[str, str]:
        query = urllib.parse.urlencode({
            "ws.op": "getPublishedBinaries", "binary_name": chan["archive"],
            "exact_match": "true", "status": "Published", "ws.size": "300"})  # fmt: skip
        body = self.fetch.get(f"{LAUNCHPAD}{chan['archive']}?{query}")
        found: Dict[str, str] = {}
        for entry in json.loads(body or b"{}").get("entries", []):
            series, arch = entry["distro_arch_series_link"].rsplit("/", 2)[-2:]
            if series == chan["series"] and arch in chan["arches"]:
                found[arch] = base_version(entry["binary_package_version"])
                self.ppa_pubs[(chan["archive"], series, arch)] = (found[arch], entry["self_link"])
        return found

    def _apt(self, chan: dict) -> Dict[str, str]:
        found = {}
        for arch in chan["arches"]:
            body = self.fetch.get(f"{self.repo}/{chan['base']}/dists/stable/main/binary-{arch}/Packages")
            versions = re.findall(r"^Version: (\S+)", (body or b"").decode(), re.M)
            if versions:
                found[arch] = newest(base_version(v) for v in versions)
        return found

    def _rpm(self, chan: dict) -> Dict[str, str]:
        for version in self.candidates():
            if self.fetch.exists(self.url(chan["path"], version)):
                return {chan["arch"]: version}
        return {}

    def _copr(self, chan: dict) -> Dict[str, str]:
        """Each listed chroot's newest built version.  Copr calls a build
        failed when any one chroot fails (ppc64le, s390x, riscv64 often do), so
        the last wholly succeeded build can be releases behind: a chroot that
        built in the latest build counts from it, the rest from that one."""
        query = urllib.parse.urlencode({
            "ownername": "bceverly", "projectname": chan["project"],
            "packagename": chan["project"], "with_latest_succeeded_build": "True",
            "with_latest_build": "True"})  # fmt: skip
        builds = json.loads(self.fetch.get(f"{COPR}?{query}") or b"{}").get("builds") or {}
        found: Dict[str, str] = {}
        for build, chroots in ((builds.get("latest") or {}, self._copr_built),
                               (builds.get("latest_succeeded") or {}, None)):  # fmt: skip
            version = base_version((build.get("source_package") or {}).get("version", ""))
            names = chroots(build) if chroots else build.get("chroots", [])
            for chroot in names:
                if chroot in chan["chroots"] and version:
                    found.setdefault(chroot.rsplit("-", 1)[-1], version)
        return found

    def _copr_built(self, build: dict) -> List[str]:
        """The chroots that succeeded in one Copr build ([] if unknown)."""
        if not build.get("id"):
            return []
        body = self.fetch.get(f"{COPR_CHROOTS}?build_id={int(build['id'])}")
        items = json.loads(body or b"{}").get("items") or []
        return [item.get("name", "") for item in items if item.get("state") == "succeeded"]

    def _obs(self, chan: dict) -> Dict[str, str]:
        found = {}
        for arch in chan["arches"]:
            body = self.fetch.get(f"{OBS}{chan['repo']}/{arch}/")
            names = re.findall(rf"{re.escape(chan['package'])}-(\d[\d.]*)-[\w.]+\.{arch}\.rpm",
                               (body or b"").decode())  # fmt: skip
            if names:
                found[arch] = newest(names)
        return found

    def _aur(self, chan: dict) -> Dict[str, str]:
        body = self.fetch.get(f"{AUR}?arg[]={chan['package']}")
        results = json.loads(body or b"{}").get("results") or []
        return {"any": base_version(results[0]["Version"])} if results else {}

    def _snap(self, chan: dict) -> Dict[str, str]:
        body = self.fetch.get(SNAP + chan["package"], {"Snap-Device-Series": "16"})
        return {c["channel"]["architecture"]: base_version(c["version"])
                for c in json.loads(body or b"{}").get("channel-map", [])
                if c["channel"]["name"] == chan["channel"]}  # fmt: skip

    def _github(self, chan: dict) -> Optional[Dict[str, str]]:
        """Homebrew and winget live on GitHub: checked by the deploy job
        (--github); a local build lists them unchecked."""
        if not self.github:
            return None
        for version in self.candidates():
            body = self.fetch.get(RAW + chan["raw"].format(v=version))
            if body is not None:
                text = body.decode(errors="replace")
                return {"any": version if version in text else base_version(text) or "?"}
        return {}

    # -- direct downloads ----------------------------------------------------

    def file_row(self, item: dict) -> Optional[dict]:
        """The newest of the last WALK_BACK releases whose file and
        checksum both answer; the last confirmed one if a service is silent."""
        key = self.key("file", item["label"])
        tried = self.candidates()
        try:
            for version in tried:
                url = self.url(item["path"], version)
                body = self.fetch.get(url + ".sha256")
                if body is None and item.get("checksum") != "optional":
                    continue
                if not self.fetch.exists(url):
                    continue
                match = SHA_RE.search(body.decode(errors="replace")) if body else None
                # SHA-512 beside it (every release from late December 2026).
                sha512 = url + ".sha512" if self.fetch.exists(url + ".sha512") else None
                return self.book.confirm(key, {
                    "kind": "file", "channel": ds.MIRROR, "processor": item["label"],
                    "version": version, "url": url, "sha": url + ".sha256" if body else None,
                    "sha512": sha512, "sha256": match.group(0).lower() if match else None,
                    "title": self.title(item["label"])})  # fmt: skip
        except Unreachable as error:
            self.notes.append(f"kept the last confirmed {item['label']}: {error}")
            return self.book.keep(key, str(error))
        self.book.drop(key, f"no file and checksum for {', '.join(tried)}")
        self.notes.append(f"download missing at {', '.join(tried)}: {self.url(item['path'])}")
        return None

    def files(self, files: List[dict]) -> List[dict]:
        return [row for row in (self.file_row(item) for item in files) if row]

    def ppa_files(self, chan: dict) -> List[dict]:
        """Launchpad's own .deb for each processor in the channel's ``files``
        (the ones the mirror does not carry, such as riscv64), with the
        SHA-256 Launchpad publishes for it.  An older build is linked with
        its version: Launchpad's riscv64 builders often lag a release."""
        out = []
        for arch in chan.get("files", []):
            key = self.key("lp-file", arch)
            if chan_id(chan) in self.silent:
                kept = self.book.keep(key, "Launchpad did not answer")
                out += [kept] if kept else []
                continue
            row = self.ppa_file(chan, arch, key)
            out += [row] if row else []
        return out

    def ppa_file(self, chan: dict, arch: str, key: str) -> Optional[dict]:
        pub = self.ppa_pubs.get((chan["archive"], chan["series"], arch))
        if pub is None:
            self.book.drop(key, "Launchpad publishes no .deb")
            self.notes.append(f"Launchpad {chan['archive']} {chan['series']} {arch}: no .deb")
            return None
        version, link = pub
        try:
            # binaryFileUrls with include_meta exists only on the devel API.
            body = self.fetch.get(link.replace("/1.0/", "/devel/", 1)
                                  + "?ws.op=binaryFileUrls&include_meta=true")  # fmt: skip
        except Unreachable as error:
            return self.book.keep(key, str(error))
        debs = [f for f in json.loads(body or b"[]") if f.get("url", "").endswith(".deb")]
        if not debs or not debs[0].get("sha256"):
            self.book.drop(key, "Launchpad lists no .deb with a checksum")
            return None
        return self.book.confirm(key, {
            "kind": "file", "channel": "Launchpad", "processor": arch, "version": version,
            "url": debs[0]["url"], "sha": None, "sha256": debs[0]["sha256"], "label": arch,
            "title": self.title(arch)})  # fmt: skip


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def prose(text: str) -> str:
    key = PROSE.get(text)
    return f'<span data-i18n="{key}">{esc(text)}</span>' if key else esc(text)


def render_channel(chan: dict) -> str:
    name = esc(chan["name"])
    if chan.get("url"):  # a package page to build from (the AUR)
        name = f'<a href="{esc(chan["url"])}">{name}</a>'
    parts = [f'<span class="dl-channel">{name}</span>']
    if chan["current"] == ["any"]:
        parts.append(prose("all processors"))
    elif chan["current"]:
        parts.append(esc(", ".join(chan["current"])))
    for arch, ver in sorted(chan["older"].items()):
        label = "" if arch == "any" else f"{esc(arch)}: "
        parts.append(f'<span class="dl-older">{label}<span data-i18n="download.older">'
                     f"older version</span> {esc(ver)}</span>")  # fmt: skip
    return " ".join(parts)


def render_files(files: List[dict], current: str) -> str:
    out = []
    for item in files:
        label = item.get("label") or item["processor"]
        line = (f'<a class="dl-file" href="{esc(item["url"])}">{prose(label)}</a>'
                f' <span class="dl-ver">{esc(item["version"])}</span>')  # fmt: skip
        if is_older(item["version"], current):
            line += (' <span class="dl-older" data-i18n="download.newer_building">'
                     "a newer build is in progress</span>")  # fmt: skip
        if item.get("sha512"):
            line += f' <a class="dl-sum" href="{esc(item["sha512"])}">SHA-512</a>'
        if item.get("sha"):
            line += f' <a class="dl-sum" href="{esc(item["sha"])}">SHA-256</a>'
        elif item.get("sha256"):  # published as a value, not a file (Launchpad)
            line += (f' <details class="dl-sum"><summary>SHA-256</summary>'
                     f'<code>{esc(item["sha256"])}</code></details>')  # fmt: skip
        out.append(f"<li>{line}</li>")
    return f'<ul class="dl-files">{"".join(out)}</ul>' if out else ""


def sha256_commands(commands: str) -> str:
    """The SHA-256 form of a family's check commands, for a release the
    mirror has no .sha512 for yet (releases before late December 2026)."""
    return commands.replace("sha512sum -c", "sha256sum -c").replace(".sha512", ".sha256")


def render_family(family: dict, rows: List[Tuple[dict, List[dict], List[dict]]],
                  current: str, product: str) -> str:  # fmt: skip
    body = []
    for row, channels, files in rows:
        repo = "<br>".join(render_channel(c) for c in channels) or "-"
        body.append(f'<tr><th scope="row">{prose(row["release"])}</th>'
                    f"<td>{repo}</td><td>{render_files(files, current) or '-'}</td></tr>")  # fmt: skip
    # The commands name a file: the newest one this family actually links.
    linked = newest(f["version"] for _r, _c, files in rows for f in files)
    commands = family.get("commands", "").replace("VERSION", linked or current).strip()
    if not any(f.get("sha512") for _r, _c, files in rows for f in files):
        commands = sha256_commands(commands)
    block = (f'<pre><code>{esc(commands)}</code></pre>' if commands else "")
    return (
        f'<section class="dl-family" id="{product}-{family["id"]}">'
        f'<h3>{esc(family["name"])}</h3>{block}'
        '<table class="dl-table"><thead><tr>'
        '<th scope="col" data-i18n="download.col.release">Version</th>'
        '<th scope="col" data-i18n="download.col.repository">Repository</th>'
        '<th scope="col" data-i18n="download.col.download">Download</th>'
        f'</tr></thead><tbody>{"".join(body)}</tbody></table></section>'
    )


def build_row(check: Checker, row: dict) -> Tuple[List[dict], List[dict]]:
    channels = [c for c in (check.channel(ch) for ch in row.get("channels", [])) if c]
    files = check.files(row.get("files", []))
    for chan in row.get("channels", []):
        if chan["kind"] == "ppa" and chan.get("files"):
            files += check.ppa_files(chan)
    return channels, files


def build_product(check: Checker, product: dict) -> Tuple[str, List[str]]:
    sections = []
    for family in product["families"]:
        rows = []
        for row in family["rows"]:
            check.where = (family["id"], family["name"], row["release"])
            channels, files = build_row(check, row)
            if channels or files:
                rows.append((row, channels, files))
            else:
                check.notes.append(f"row dropped: {product['id']} {family['name']} {row['release']}")
        if rows:
            sections.append(render_family(family, rows, check.version, product["id"]))
    stamp = check.book.now.strftime("%Y-%m-%d")
    head = (f'<p class="dl-version"><span data-i18n="download.version">Current release:</span> '
            f'<strong>{esc(check.version)}</strong> &middot; '
            f'<span data-i18n="download.checked">Every link checked on</span> {stamp}</p>')  # fmt: skip
    return head + "\n".join(sections), [f"{product['id']} {check.version}: {n}" for n in check.notes]


def record_mirror(book: ds.Book, resolution: Resolution) -> None:
    key = f"{resolution.product}|mirror"
    chan = resolution.channels.get("mirror") or {}
    if chan.get("newest"):
        book.confirm(key, {"kind": "mirror", "product": resolution.product, "channel": ds.MIRROR,
                           "processor": "index", "version": chan["newest"]})  # fmt: skip
    elif chan.get("error"):
        book.keep(key, chan["error"])


def markers(product_id: str) -> Tuple[str, str]:
    return f"<!-- downloads:{product_id} -->", f"<!-- /downloads:{product_id} -->"


def inject(page: str, product_id: str, content: str) -> str:
    start, end = markers(product_id)
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    if not pattern.search(page):
        raise SystemExit(f"{PAGE}: no {start} ... {end} markers")
    return pattern.sub(lambda _m: f"{start}\n{content}\n{end}", page, count=1)


def check_offline(data: dict) -> int:
    page = PAGE.read_text(encoding="utf-8")
    problems = []
    for product in data["products"]:
        start, end = markers(product["id"])
        if start not in page or end not in page:
            problems.append(f"page lacks {start}")
        if not (product.get("releases") or {}).get("github"):
            problems.append(f"{product['id']}: releases.github is needed (current_release.py)")
        for family in product["families"]:
            for row in family["rows"]:
                for item in row.get("files", []):
                    if "{v}" not in item["path"]:
                        problems.append(f"{item['path']}: no {{v}}, it would never follow a release")
                    if "{pkg}" in item["path"] and not data.get("pkg_tool_version"):
                        problems.append(f"{item['path']}: {{pkg}} needs pkg_tool_version")
                    if item.get("checksum") not in (None, "optional"):
                        problems.append(f"{item['path']}: checksum may only be 'optional'")
    for problem in problems:
        print(f"ERROR: {problem}")
    print("[OK] downloads data and page agree" if not problems else "FAIL: downloads")
    return 1 if problems else 0


def issue_title(key: str, row: dict) -> str:
    """One title per row: a repository and a download of one processor at
    one place differ by the word after it."""
    kind = "download" if row.get("kind") == "file" else "repository"
    return f"{LAG_PREFIX}{row.get('title', key)} {kind} ({row.get('channel', '')})"


def alert_groups(state: dict, answers: Dict[str, Resolution], kept: List[str], now,
                 gone: Optional[Dict[str, dict]] = None) -> dict:  # fmt: skip
    """The issues the deploy's issues job keeps in step (github_issues.py).
    ``gone``: the previous run's rows this run no longer has (dropped, or
    taken out of data/downloads.yaml); a row off the page cannot lag, so its
    issue is settled too, or it would stay open for ever."""
    released = {p: sorted(set(r.released()) | set(state["published"].get(p, {})), reverse=True)
                for p, r in answers.items()}  # fmt: skip
    mirror = {p: (r.channels.get("mirror") or {}).get("newest") for p, r in answers.items()}
    late, settled = ds.late_rows(state, released, mirror, now, kept)
    rows = state["rows"]
    wanted = {}
    for item in late:
        row = item["row"]
        title = issue_title(item["key"], row)
        wanted[title] = (
            f"`{item['key']}` still shows {row['version']}; it lacks {item['missing']}, published "
            f"{ds.hours(item['lag'])} ago.  This channel and processor usually take under "
            f"{ds.hours(item['limit'])} (learned: three times their median delay, held between "
            f"24 hours and 7 days).\n\nLast confirmed {row.get('last_confirmed')}; "
            f"{row.get('url') or ''}\n\nClosed automatically when the row catches up.")  # fmt: skip
    settled_titles = [issue_title(k, rows[k]) for k in settled]
    settled_titles += [issue_title(k, row) for k, row in sorted((gone or {}).items())]
    mirror_wanted, mirror_settled = {}, []
    for product, resolution in answers.items():
        title = f"{MIRROR_PREFIX}{ds.MIRROR} {product}"
        found = ds.mirror_lag(state, product, mirror[product], released[product], now)
        if found:
            mirror_wanted[title] = (
                f"The mirror's {product} index still names {found['version']}; the newest release "
                f"is {resolution.version}, and {found['missing']} was published "
                f"{ds.hours(found['lag'])} ago (limit {ds.hours(found['limit'])}).  Every direct "
                f"download on the page falls back to older files until the mirror is published.")  # fmt: skip
        elif mirror[product]:
            mirror_settled.append(title)
    return {"groups": [
        {"prefix": LAG_PREFIX, "wanted": wanted, "settled": settled_titles},
        {"prefix": MIRROR_PREFIX, "wanted": mirror_wanted, "settled": mirror_settled}]}  # fmt: skip


def read_previous(fetch: Fetcher, source: str) -> dict:
    if source.startswith("https://"):
        return ds.parse(fetch.get(source))
    path = Path(source)
    return ds.parse(path.read_bytes() if path.exists() else None)


def write_json(path: Optional[Path], doc: dict) -> None:
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def build(args: argparse.Namespace, data: dict, fetch: Fetcher) -> int:
    """The online build; see the module doc for the exit status."""
    try:
        previous = read_previous(fetch, args.state_in)
    except Unreachable as error:
        print(f"WARNING: the previous state did not answer ({error}); nothing written")
        return 2
    answers = resolve_all(fetch, data)
    for resolution in answers.values():
        print("\n".join(report(resolution)))
    if not all(r.version for r in answers.values()):
        print("WARNING: no channel named a current release; nothing written")
        write_json(args.state_out, previous)
        return 2
    book = ds.Book(previous, now_utc())
    page = PAGE.read_text(encoding="utf-8")
    for product in data["products"]:
        resolution = answers[product["id"]]
        record_mirror(book, resolution)
        check = Checker(fetch, data["repository"], resolution, args.github, book,
                        str(data.get("pkg_tool_version", "")))  # fmt: skip
        content, notes = build_product(check, product)
        page = inject(page, product["id"], content)
        for note in notes:
            print(f"  note: {note}")
    for key, why in sorted(book.dropped.items()):
        print(f"  dropped (definitive): {key}: {why}")
    lost = book.lost()
    if lost:
        for key in lost:
            print(f"  REFUSED: {key} would leave the page without a definitive reason")
        print("WARNING: page not written; it keeps its last checked contents")
        write_json(args.state_out, previous)
        return 2
    published = {p: ds.merge_published(previous["published"].get(p, {}), r.published)
                 for p, r in answers.items()}  # fmt: skip
    state = book.document({p: r.version for p, r in answers.items()}, published)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    write_json(args.state_out, state)
    gone = {k: r for k, r in previous.get("rows", {}).items()
            if k not in state["rows"] and r.get("kind") != "mirror"}  # fmt: skip
    write_json(args.alerts_out, alert_groups(state, answers, sorted(book.kept), book.now, gone))
    print(f"[OK] wrote {args.out} ({len(book.rows)} rows, {len(book.kept)} kept from "
          f"{previous.get('generated', 'no earlier run')}, generated {iso(book.now)})")  # fmt: skip
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--out", type=Path, default=PAGE)
    parser.add_argument("--github", action="store_true",
                        help="also check the Homebrew tap and winget-pkgs (deploy job)")
    parser.add_argument("--check", action="store_true", help="offline consistency check")
    parser.add_argument("--state-in", default=STATE_URL,
                        help="the previous state: a URL or a file (default: the live site's)")
    parser.add_argument("--state-out", type=Path, help="write this run's state here")
    parser.add_argument("--alerts-out", type=Path, help="write the lag alerts here")
    args = parser.parse_args(argv)
    data = yaml.safe_load(DATA.read_text(encoding="utf-8"))
    if args.check:
        return check_offline(data)
    return build(args, data, Fetcher())


if __name__ == "__main__":
    sys.exit(main())
