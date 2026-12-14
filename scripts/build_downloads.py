#!/usr/bin/env python3
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Build the Download page (download/index.html) from data/downloads.yaml.

Nothing goes on the page unchecked.  For the current release of the server
and the agent (read from the mirror), every direct download must answer 200,
its ``.sha256`` is linked only if it answers too, and each repository row
shows what that repository holds right now: the PPA per Ubuntu series and
processor (Launchpad's API), Copr per chroot, the openSUSE Build Service,
the AUR, the Snap Store, and the mirror's own APT and RPM repositories.  A
repository that holds an older version says so; a row with nothing left is
dropped, and everything dropped or behind is printed.

Run by the deploy job (on every push to main and every tag) so the published
page follows the newest release, and by hand with ``make downloads``.

    python scripts/build_downloads.py                 # rewrite download/index.html
    python scripts/build_downloads.py --out FILE      # write elsewhere (deploy)
    python scripts/build_downloads.py --github        # also check Homebrew/winget
    python scripts/build_downloads.py --check         # offline: data and page agree

Exit status: 0 written; 1 the data or page is wrong; 2 a service could not be
asked (a timeout or a 5xx -- not a 404), so nothing was written and the page
keeps its last checked contents.
"""

from __future__ import annotations

import argparse
import datetime
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "data" / "downloads.yaml"
PAGE = REPO / "download" / "index.html"
TIMEOUT = 30
AGENT = "sysmanage-docs-download-page"
VERSION_RE = re.compile(r"\d+(?:\.\d+){3}")
LAUNCHPAD = "https://api.launchpad.net/1.0/~bceverly/+archive/ubuntu/"
COPR = "https://copr.fedorainfracloud.org/api_3/package"
OBS = "https://download.opensuse.org/repositories/home:/bryaneverly/"
AUR = "https://aur.archlinux.org/rpc/v5/info"
SNAP = "https://api.snapcraft.io/v2/snaps/info/"
RAW = "https://raw.githubusercontent.com/"

# Data strings that are prose, rendered with their i18n key.
PROSE = {
    "all processors": "download.label.all",
    "Apple silicon and Intel": "download.label.mac",
    "Current releases": "download.release.current",
    "Rolling release": "download.release.rolling",
}


class Unreachable(Exception):
    """A service did not answer (timeout, 5xx): the build stops, so a
    failure on their side never drops a row that really exists."""


class Fetcher:
    """GETs with a cache; None for 404/403/410 (absent), Unreachable else."""

    def __init__(self) -> None:
        self.cache: Dict[Tuple[str, Tuple], Optional[bytes]] = {}

    def get(self, url: str, headers: Optional[Dict[str, str]] = None) -> Optional[bytes]:
        key = (url, tuple(sorted((headers or {}).items())))
        if key not in self.cache:
            self.cache[key] = self._get(url, headers or {})
        return self.cache[key]

    @staticmethod
    def _get(url: str, headers: Dict[str, str]) -> Optional[bytes]:
        # https only: some URLs come from API answers (Launchpad links), and
        # urllib would also open file:// or ftp://.
        if not url.startswith("https://"):
            raise Unreachable(f"{url}: not an https URL")
        request = urllib.request.Request(url, headers={"User-Agent": AGENT, **headers})
        last = "no answer"
        for _attempt in range(3):
            try:
                # nosemgrep: dynamic-urllib-use-detected -- the scheme is checked to be https above
                with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # nosec B310  # https only, checked above
                    return response.read()
            except urllib.error.HTTPError as error:
                if error.code in (403, 404, 410):
                    return None
                last = f"HTTP {error.code}"
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                last = str(error)
        raise Unreachable(f"{url}: {last}")

    def exists(self, url: str) -> bool:
        return self.get(url) is not None


def base_version(text: str) -> Optional[str]:
    match = VERSION_RE.search(text or "")
    return match.group(0) if match else None


class Checker:  # pylint: disable=too-few-public-methods
    """What each channel holds for one product's current version."""

    def __init__(self, fetch: Fetcher, repo: str, version: str, github: bool) -> None:
        self.fetch, self.repo, self.version, self.github = fetch, repo, version, github
        self.notes: List[str] = []
        # (archive, series, arch) -> (version, publication link), from _ppa
        self.ppa_pubs: Dict[Tuple[str, str, str], Tuple[str, str]] = {}

    def url(self, path: str) -> str:
        return f"{self.repo}/{path.format(v=self.version)}"

    def channel(self, chan: dict) -> Optional[dict]:
        """``{"name", "current": [...], "older": {arch: version}, "listed"}``
        or None when the channel holds nothing for this row."""
        kind = chan["kind"]
        found: Dict[str, str] = getattr(self, f"_{kind}")(chan)
        if found is None:
            return {"name": chan["name"], "current": [], "older": {}, "listed": True}
        current = [arch for arch, ver in found.items() if ver == self.version]
        older = {arch: ver for arch, ver in found.items() if ver and ver != self.version}
        for arch, ver in older.items():
            self.notes.append(f"{chan['name']} {chan.get('series') or chan.get('repo') or ''}"
                              f" {arch}: holds {ver}, not {self.version}")  # fmt: skip
        if not current and not older:
            self.notes.append(f"{chan['name']} {json.dumps(chan)}: nothing published")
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

    def ppa_files(self, chan: dict) -> List[dict]:
        """Launchpad's own .deb for each processor in the channel's ``files``
        (the ones the mirror does not carry, such as riscv64), with the
        SHA-256 Launchpad publishes for it.  An older build is linked and
        marked older: Launchpad's riscv64 builders often lag a release."""
        out = []
        for arch in chan.get("files", []):
            pub = self.ppa_pubs.get((chan["archive"], chan["series"], arch))
            if pub is None:
                self.notes.append(f"Launchpad {chan['archive']} {chan['series']} {arch}: no .deb")
                continue
            version, link = pub
            # binaryFileUrls with include_meta exists only on the devel API.
            body = self.fetch.get(link.replace("/1.0/", "/devel/", 1)
                                  + "?ws.op=binaryFileUrls&include_meta=true")  # fmt: skip
            debs = [f for f in json.loads(body or b"[]") if f.get("url", "").endswith(".deb")]
            if not debs:
                self.notes.append(f"Launchpad {chan['archive']} {chan['series']} {arch}: no file")
                continue
            out.append({"label": arch, "url": debs[0]["url"], "sha": None,
                        "sha256": debs[0].get("sha256"),
                        "older": version if version != self.version else None})  # fmt: skip
        return out

    def _apt(self, chan: dict) -> Dict[str, str]:
        found = {}
        for arch in chan["arches"]:
            body = self.fetch.get(f"{self.repo}/{chan['base']}/dists/stable/main/binary-{arch}/Packages")
            versions = re.findall(r"^Version: (\S+)", (body or b"").decode(), re.M)
            if versions:
                found[arch] = self.version if any(
                    base_version(v) == self.version for v in versions) else base_version(versions[-1])  # fmt: skip
        return found

    def _rpm(self, chan: dict) -> Dict[str, str]:
        return {chan["arch"]: self.version} if self.fetch.exists(self.url(chan["path"])) else {}

    def _copr(self, chan: dict) -> Dict[str, str]:
        query = urllib.parse.urlencode({
            "ownername": "bceverly", "projectname": chan["project"],
            "packagename": chan["project"], "with_latest_succeeded_build": "True"})  # fmt: skip
        body = json.loads(self.fetch.get(f"{COPR}?{query}") or b"{}")
        build = (body.get("builds") or {}).get("latest_succeeded") or {}
        version = base_version((build.get("source_package") or {}).get("version", ""))
        return {c.rsplit("-", 1)[-1]: version for c in build.get("chroots", [])
                if c in chan["chroots"]}  # fmt: skip

    def _obs(self, chan: dict) -> Dict[str, str]:
        found = {}
        for arch in chan["arches"]:
            body = self.fetch.get(f"{OBS}{chan['repo']}/{arch}/")
            names = re.findall(rf"{re.escape(chan['package'])}-(\d[\d.]*)-[\w.]+\.{arch}\.rpm",
                               (body or b"").decode())  # fmt: skip
            if names:
                found[arch] = self.version if self.version in names else max(
                    names, key=lambda v: [int(p) for p in v.split(".")])  # fmt: skip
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
        body = self.fetch.get(RAW + chan["raw"].format(v=self.version))
        if body is None:
            return {}
        return {"any": self.version if self.version in body.decode(errors="replace")
                else base_version(body.decode(errors="replace")) or "?"}  # fmt: skip

    def files(self, files: List[dict]) -> List[dict]:
        out = []
        for item in files:
            url = self.url(item["path"])
            if not self.fetch.exists(url):
                self.notes.append(f"download missing: {url}")
                continue
            out.append({"label": item["label"], "url": url,
                        "sha": url + ".sha256" if self.fetch.exists(url + ".sha256") else None})  # fmt: skip
            if out[-1]["sha"] is None:
                self.notes.append(f"no checksum beside: {url}")
        return out


def current_version(fetch: Fetcher, repo: str, product: dict) -> str:
    source = product["version_from"]
    if "latest_txt" in source:
        text = (fetch.get(f"{repo}/{source['latest_txt']}") or b"").decode()
        versions = [base_version(text)]
    else:
        body = (fetch.get(f"{repo}/{source['apt_packages']}") or b"").decode()
        block = re.findall(rf"^Package: {re.escape(product['package'])}\n(?:.+\n)*?Version: (\S+)",
                           body, re.M)  # fmt: skip
        versions = [base_version(v) for v in block]
    versions = [v for v in versions if v]
    if not versions:
        raise SystemExit(f"no current version found for {product['id']} ({source})")
    return max(versions, key=lambda v: [int(p) for p in v.split(".")])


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


def render_files(files: List[dict]) -> str:
    out = []
    for item in files:
        line = f'<a class="dl-file" href="{esc(item["url"])}">{prose(item["label"])}</a>'
        if item.get("older"):
            line += (f' <span class="dl-older"><span data-i18n="download.older">'
                     f'older version</span> {esc(item["older"])}</span>')  # fmt: skip
        if item["sha"]:
            line += f' <a class="dl-sum" href="{esc(item["sha"])}">SHA-256</a>'
        elif item.get("sha256"):  # published as a value, not a file (Launchpad)
            line += (f' <details class="dl-sum"><summary>SHA-256</summary>'
                     f'<code>{esc(item["sha256"])}</code></details>')  # fmt: skip
        out.append(f"<li>{line}</li>")
    return f'<ul class="dl-files">{"".join(out)}</ul>' if out else ""


def render_family(family: dict, rows: List[Tuple[dict, List[dict], List[dict]]],
                  version: str, product: str) -> str:  # fmt: skip
    body = []
    for row, channels, files in rows:
        repo = "<br>".join(render_channel(c) for c in channels) or "-"
        body.append(f'<tr><th scope="row">{prose(row["release"])}</th>'
                    f"<td>{repo}</td><td>{render_files(files) or '-'}</td></tr>")  # fmt: skip
    commands = family.get("commands", "").replace("VERSION", version).strip()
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


def build_product(fetch: Fetcher, repo: str, product: dict, github: bool) -> Tuple[str, List[str]]:
    version = current_version(fetch, repo, product)
    check = Checker(fetch, repo, version, github)
    sections = []
    for family in product["families"]:
        rows = []
        for row in family["rows"]:
            channels = [c for c in (check.channel(ch) for ch in row.get("channels", [])) if c]
            files = check.files(row.get("files", []))
            for chan in row.get("channels", []):
                if chan["kind"] == "ppa" and chan.get("files"):
                    files += check.ppa_files(chan)
            if channels or files:
                rows.append((row, channels, files))
            else:
                check.notes.append(f"row dropped: {product['id']} {family['name']} {row['release']}")
        if rows:
            sections.append(render_family(family, rows, version, product["id"]))
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    head = (f'<p class="dl-version"><span data-i18n="download.version">Current release:</span> '
            f'<strong>{esc(version)}</strong> &middot; '
            f'<span data-i18n="download.checked">Every link checked on</span> {stamp}</p>')  # fmt: skip
    return head + "\n".join(sections), [f"{product['id']} {version}: {n}" for n in check.notes]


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
        for family in product["families"]:
            for row in family["rows"]:
                for item in row.get("files", []):
                    if "{v}" not in item["path"]:
                        problems.append(f"{item['path']}: no {{v}}, it would never follow a release")
    for problem in problems:
        print(f"ERROR: {problem}")
    print("[OK] downloads data and page agree" if not problems else "FAIL: downloads")
    return 1 if problems else 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--out", type=Path, default=PAGE)
    parser.add_argument("--github", action="store_true",
                        help="also check the Homebrew tap and winget-pkgs (deploy job)")
    parser.add_argument("--check", action="store_true", help="offline consistency check")
    args = parser.parse_args(argv)
    data = yaml.safe_load(DATA.read_text(encoding="utf-8"))
    if args.check:
        return check_offline(data)
    fetch = Fetcher()
    page = PAGE.read_text(encoding="utf-8")
    try:
        for product in data["products"]:
            content, notes = build_product(fetch, data["repository"], product, args.github)
            page = inject(page, product["id"], content)
            for note in notes:
                print(f"  note: {note}")
    except Unreachable as error:
        print(f"WARNING: {error} -- nothing written; the page keeps its last checked contents")
        return 2
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    print(f"[OK] wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
