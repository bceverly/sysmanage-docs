#!/usr/bin/env bash
# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

#
# Prune the committed multi-format package repository under ./repo to the latest
# N versions of each package, then regenerate the indexes that have them.  The
# repo had grown past 9 GB (every version of every format), exceeding GitHub
# Pages' 1 GB site limit and failing the deploy.
#
# Formats: apt(.deb), rpm(.rpm), alpine(.apk), windows(.msi), macOS(.pkg),
# BSD(.tgz/.txz).  Only apt/rpm/alpine carry an index to regenerate after
# removal; the rest are direct-download, so removal alone suffices.
#
# Pages serves the CURRENT commit's files (not history), so committing the
# pruned tree shrinks the deployed artifact immediately.  This does NOT shrink
# .git (~9.5 GB of old binaries remain in history) -- clone size is unchanged
# until history is rewritten separately (git filter-repo / BFG).
#
# Usage:
#   DRY_RUN=1 KEEP=3 ./scripts/prune-package-repo.sh   # show projected result
#   DRY_RUN=0 KEEP=3 ./scripts/prune-package-repo.sh   # apply + regenerate
#
# Regen (DRY_RUN=0, where that format exists): dpkg-scanpackages + apt-ftparchive
# + gzip (apt); createrepo_c (rpm); apk (alpine).

set -uo pipefail

KEEP="${KEEP:-3}"
DRY_RUN="${DRY_RUN:-1}"
VERSION_RE='[0-9]+(\.[0-9]+)+(-[0-9]+)?'
PKG_RE="\.(deb|rpm|apk|msi|pkg|tgz|txz|exe)$"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO="$ROOT/repo"
[ -d "$REPO" ] || { echo "No repo/ at $REPO"; exit 1; }

REMOVE="$(mktemp)"; VERIFY_KEYRING=""; trap 'rm -f "$REMOVE" ${VERIFY_KEYRING:+"$VERIFY_KEYRING"}' EXIT
# Path relative to $REPO, for log lines.  Anchored prefix-strip, not a sed
# substitution: the sed form was unanchored (it would have cut "$REPO/" out of
# the MIDDLE of a path) and it left "$REPO" itself untouched, which is how a
# full /home/runner/work/... path ended up in the keyring log.
rel() { local p="${1#"$REPO"}"; p="${p#/}"; echo "${p:-.}"; }
# stdin: list → stdout: all but the latest KEEP (oldest first)
to_remove() { local -a a; mapfile -t a < <(sort -V); local n=${#a[@]}
  (( n > KEEP )) && printf '%s\n' "${a[@]:0:n-KEEP}"; return 0; }

[ "$DRY_RUN" = "1" ] && echo "=== DRY RUN (KEEP=$KEEP; DRY_RUN=0 to apply) ===" \
                     || echo "=== PRUNING to latest $KEEP versions ==="
start_bytes=$(du -sb "$REPO" | cut -f1)
echo "Starting repo/ size: $(du -sh "$REPO" | cut -f1)"

# Pass 1 -- version-DIRECTORY layouts (immediate children are version dirs that
# hold package files): apt pool/main, server/rpm/centos, the BSD/win/mac dirs.
# A version dir is never itself a parent: OpenBSD nests one directory per OS
# release inside it (openbsd/packages/<v>/7.9/, <v>/8.0/), and "7.9" looks
# like a version, so without this skip KEEP=1 would delete 7.9's package from
# every version it keeps.  Those release dirs go with their version dir (the
# rm -rf below; R2 deletes a pruned directory recursively).
find "$REPO" -type d | while IFS= read -r d; do
  basename "$d" | grep -qE "^${VERSION_RE}$" && continue
  for sub in "$d"/*/; do
    b=$(basename "$sub" 2>/dev/null) || continue
    if echo "$b" | grep -qE "^${VERSION_RE}$" && ls "$sub"*.* 2>/dev/null | grep -qE "$PKG_RE"; then
      echo "$d"; break
    fi
  done
done | sort -u | while IFS= read -r parent; do
  ls -1 "$parent" 2>/dev/null | grep -E "^${VERSION_RE}$" | to_remove \
    | while IFS= read -r v; do [ -n "$v" ] && echo "$parent/$v" >> "$REMOVE"; done
done

# Pass 2 -- FLAT layouts (version-named package files directly in a dir): rpm
# <distro>/<arch>, alpine indexes, etc. Keep latest N per package name.
find "$REPO" -type d | while IFS= read -r d; do
  ls "$d"/*.* 2>/dev/null | grep -qE "$PKG_RE" && echo "$d"
done | while IFS= read -r d; do
  b=$(basename "$d")
  echo "$b" | grep -qE "^${VERSION_RE}$" && continue   # version-dir child (Pass 1)
  for name in $(ls -1 "$d"/*.* 2>/dev/null | grep -E "$PKG_RE" \
                  | xargs -r -n1 basename | sed -E 's/[-_][0-9].*//' | sort -u); do
    ls -1 "$d/$name"[-_][0-9]*.* 2>/dev/null | grep -E "$PKG_RE" | to_remove \
      | while IFS= read -r f; do [ -n "$f" ] && echo "$f" >> "$REMOVE"; done
  done
done

sort -u -o "$REMOVE" "$REMOVE"
count=$(wc -l < "$REMOVE")
# The exact paths this run removes, relative to repo/, for the Makefile to
# delete from R2 one by one.  The push used to be `aws s3 sync --delete`,
# which also deleted every object a release had uploaded AFTER this job's
# pull -- the server's 3.11.0.5 Windows MSIs vanished that way (2026-10-17).
# Deleting only what was decided here cannot touch anything newer.
PRUNED_LIST="${PRUNED_LIST:-$ROOT/.prune-removed.txt}"
: > "$PRUNED_LIST"
while IFS= read -r p; do [ -n "$p" ] && rel "$p" >> "$PRUNED_LIST"; done < "$REMOVE"
# Guard the empty case: ``du -scb`` with no file args measures the CWD, which
# would report a bogus (often larger-than-repo) size and a negative projection.
if [ "$count" -gt 0 ]; then
  removed_bytes=$(du -scb $(cat "$REMOVE") 2>/dev/null | tail -1 | cut -f1)
else
  removed_bytes=0
fi
removed_bytes=${removed_bytes:-0}
projected=$(( (start_bytes - removed_bytes) / 1048576 ))

echo "Marked $count path(s) to remove."
if [ "$DRY_RUN" = "0" ]; then
  xargs -r -d '\n' rm -rf < "$REMOVE"
  # What the bucket holds is checked before it is re-indexed and re-signed
  # (ROADMAP 28.39): a .deb the last signed InRelease does not list, with
  # the same SHA-256, is left out of the new index
  # (scripts/verify_pulled_repo.py, shared from sysmanage-agent).  The key is
  # the public half of the one the previous step imported, never the bucket's.
  VERIFY_KEYRING="$(mktemp)"
  gpg --batch --export > "$VERIFY_KEYRING"
  [ -s "$VERIFY_KEYRING" ] || { echo "ERROR: no signing key imported; cannot check the pulled apt pools" >&2; exit 1; }
  # apt
  # Process substitution, NOT `find | while`.  A piped while-loop runs in a
  # SUBSHELL, so an `exit 1` inside it exits only that subshell and the script
  # carries on with status 0 -- which is how a signing failure still produced a
  # green run on 2026-08-16 even after the `&&` swallow was fixed.  With `< <(...)`
  # the loop runs in this shell and the exit is real.
  while IFS= read -r pool; do
    debroot="$(dirname "$(dirname "$pool")")"
    # This job runs LAST after a release (repository_dispatch) and mirrors
    # back with --delete, so whatever it writes is what the world sees.  It
    # used to run a bare `apt-ftparchive release . > Release`, which emits a
    # Release with NO Suite/Codename/Components/Architectures and checksums
    # its own output file -- apt then refuses the repo entirely:
    #   W: Conflicting distribution: ... (expected stable but got )
    #   E: ... Hash Sum mismatch
    # It also regenerated amd64 only, leaving arm64's index stale.  Delegated
    # to the shared generator, which does both arches and fails loudly rather
    # than publishing something apt will reject.
    # NOT `( ... ) && echo`.  A command on the left of `&&` is "tested", so
    # `set -e` does not fire and a FAILED regeneration was swallowed: on
    # 2026-08-16 signing failed for both repos ("No secret key") and the job
    # still reported success, publishing unsigned metadata with a green tick.
    # Check the status explicitly and abort.
    python3 "$(dirname "$0")/verify_pulled_repo.py" deb --root "$debroot" --keyring "$VERIFY_KEYRING"
    if "$(dirname "$0")/build-apt-repo.sh" "$debroot"; then
      echo "  regen apt: $(rel "$debroot")"
    else
      echo "ERROR: apt metadata regeneration FAILED for $(rel "$debroot")" >&2
      echo "       Refusing to continue: the mirror-back would publish a repo" >&2
      echo "       that is unsigned or has stale indices." >&2
      exit 1
    fi
  done < <(find "$REPO" -type d -path '*/pool/main')

  # Publish the public keyring beside each apt repo.  The documented install
  # line points at /usr/share/keyrings/sysmanage-archive-keyring.gpg, so the
  # file users curl has to exist somewhere stable -- and next to the repo it
  # verifies is where people look for it.  Dearmored: apt wants a binary
  # keyring, not ASCII armor.  Exported from the signing key we just used, so
  # the keyring and the signature can never describe different keys.
  #
  # Derive the apt roots from a real pool/main, exactly as the reindex loop
  # above does -- NOT by matching directories merely named "deb".  The bucket
  # holds a stray empty repo/deb, and matching on the name published a keyring
  # to the bucket ROOT, next to no repository at all.  That same stray already
  # broke the one-time signing job ("binary path pool/ not found"), so this is
  # the second bug it has caused; content-derived roots close both.
  if [ -n "${APT_SIGNING_KEY_ID:-}" ]; then
    kr_count=0
    while IFS= read -r pool; do
      krdir="$(dirname "$(dirname "$(dirname "$pool")")")"
      if gpg --batch --export "${APT_SIGNING_KEY_ID%!}" \
           > "$krdir/sysmanage-archive-keyring.gpg" 2>/dev/null \
         && [ -s "$krdir/sysmanage-archive-keyring.gpg" ]; then
        echo "  keyring:   $(rel "$krdir")/sysmanage-archive-keyring.gpg"
        kr_count=$((kr_count + 1))
      else
        echo "ERROR: failed to export the public keyring for $(rel "$krdir")" >&2
        exit 1
      fi
    done < <(find "$REPO" -type d -path '*/pool/main' | sort -u)
    # Publishing zero keyrings must be loud.  The install line users are told to
    # run curls this file; if a layout change stopped it being written, the
    # signature would still verify here and every new install would break.
    if [ "$kr_count" -eq 0 ]; then
      echo "ERROR: no apt keyring published -- found no */pool/main under $REPO" >&2
      exit 1
    fi
  fi
  # Publish the RPM public key.  dnf/zypper want ASCII armor at a gpgkey=
  # URL (unlike apt, which wants a binary keyring), so this is the same key in
  # the other encoding.  Without it `gpgcheck=1` cannot be turned on at all --
  # which is why the rpm repos were still consumed with gpgcheck=0 long after
  # apt was signed.
  # Same content-derivation as the keyring above: an "rpm" directory only earns
  # a key if it actually holds packages.  The bucket has a stray empty repo/rpm
  # for the same reason it has a stray repo/deb.
  if [ -n "${APT_SIGNING_KEY_ID:-}" ]; then
    rk_count=0
    while IFS= read -r rpmroot; do
      [ -n "$(find "$rpmroot" -type f -name '*.rpm' -print -quit)" ] || continue
      if gpg --batch --armor --export "${APT_SIGNING_KEY_ID%!}" \
           > "$rpmroot/RPM-GPG-KEY-sysmanage" 2>/dev/null \
         && [ -s "$rpmroot/RPM-GPG-KEY-sysmanage" ]; then
        echo "  rpm key:   $(rel "$rpmroot")/RPM-GPG-KEY-sysmanage"
        rk_count=$((rk_count + 1))
      else
        echo "ERROR: failed to export the RPM public key for $(rel "$rpmroot")" >&2
        exit 1
      fi
    done < <(find "$REPO" -type d -name rpm | sort -u)
    # gpgcheck=1 is unusable without this key at the documented gpgkey= URL.
    if [ "$rk_count" -eq 0 ]; then
      echo "ERROR: no RPM public key published -- found no rpm/ holding *.rpm" >&2
      exit 1
    fi
  fi

  # NOTE: this job deliberately does NOT sign packages.  It mirrors package
  # files back with --size-only, and re-signing an rpm changes its bytes while
  # often keeping the same size -- so the upload would be SKIPPED while the
  # regenerated repodata carried the new checksums, giving dnf "package does
  # not match intended download".  Packages are signed once, at build time, by
  # the release workflow.  Anything published before signing existed stays
  # unsigned and ages out through the keep-5 retention above.

  # rpm
  find "$REPO" -type d -name repodata | while IFS= read -r rd; do d="$(dirname "$rd")"
    if command -v createrepo_c >/dev/null; then ( cd "$d" && createrepo_c . >/dev/null ); echo "  regen rpm: $(rel "$d")"
    else echo "  !! createrepo_c missing -- $(rel "$d") repodata STALE"; fi
  done
  # Sign every repomd.xml just regenerated (repodata/repomd.xml.asc): this job
  # runs last, so an unsigned regeneration here would un-sign the repository
  # that dnf reads with repo_gpgcheck=1 minutes after each release.  Shared
  # with the agent's release (scripts/sync_repo_tooling.py there).
  if [ -n "$(find "$REPO" -type d -name repodata -print -quit)" ]; then
    "$(dirname "$0")/sign-rpm-repodata.sh" "$REPO" || {
      echo "ERROR: signing the rpm metadata FAILED; refusing to mirror it back" >&2
      exit 1
    }
  fi
  # alpine
  find "$REPO" -name 'APKINDEX.tar.gz' | while IFS= read -r idx; do d="$(dirname "$idx")"
    if command -v apk >/dev/null; then ( cd "$d" && apk index -o APKINDEX.tar.gz ./*.apk >/dev/null 2>&1 ); echo "  regen apk: $(rel "$d")"
    else echo "  !! apk missing -- $(rel "$d") APKINDEX STALE"; fi
  done
fi

echo ""
echo "Would remove: $((removed_bytes / 1048576)) MB"
echo "Projected repo/ size: ${projected} MB$([ "$DRY_RUN" = 1 ] && echo '  (dry run)')"
# repo/ is served from Cloudflare R2 (10 GB free tier, free egress), not GitHub
# Pages, so there's no hard 1 GB cap -- this policy just bounds how many old
# versions accumulate.  10 GB is the free-tier storage ceiling to watch.
[ "$projected" -lt 10240 ] && echo "  ✓ within the R2 free-tier storage (10 GB)" \
                           || echo "  ! over 10 GB -- R2 storage now bills (~\$0.015/GB-mo); lower KEEP"
