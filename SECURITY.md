# Security Policy

This repository is the SysManage documentation and marketing website,
<https://sysmanage.org>, and the tooling that builds and publishes it.

## Supported Versions

Only the live site is supported: it is built from the `main` branch, and a fix
reaches readers when it is merged there and the site redeploys.  There are no
older versions of the site to patch.

Security problems in the SysManage server or agent themselves are covered by
their own policies:
[sysmanage](https://github.com/bceverly/sysmanage/security/policy) and
[sysmanage-agent](https://github.com/bceverly/sysmanage-agent/security/policy).

## What to Report Here

- a problem in the published site, such as cross-site scripting in its
  JavaScript (`assets/js/`), a page or translation that injects markup, or a
  link or download that could lead readers to something other than the real
  SysManage packages
- wrong security guidance in the documentation that would leave a reader's
  installation less safe than they were told
- a problem in this repository's build and deploy tooling (`scripts/`,
  `.github/workflows/`) or the package repository it publishes to
  <https://repo.sysmanage.org>

## Reporting a Vulnerability

Please do not report security problems in public issues, discussions or pull
requests.  Use either private channel:

1. **GitHub private vulnerability reporting** (preferred):
   <https://github.com/bceverly/sysmanage-docs/security/advisories/new>
2. **Email**: security@sysmanage.org

<!-- PGP KEY SPOT: when the security team's public key is published, replace
     this paragraph with its fingerprint and the link
     https://sysmanage.org/security-public-key.asc
     (see sysmanage's docs/planning/security-pgp-key.md for every file to
     update). -->
A PGP key for encrypted reports has not been published yet.  Until it is,
use GitHub private vulnerability reporting for anything sensitive, or send a
short email first and we will arrange a secure channel for the details.

Please include:

- a description of the vulnerability and its potential impact
- the page, file or workflow it affects, and the steps to reproduce it
- a suggested fix, if you have one

We acknowledge a report within 48 hours and give an initial assessment
within 7 days, then keep you updated until it is resolved.

For problems that are not security problems (a typo, a broken link, an
unclear page), use
[GitHub Issues](https://github.com/bceverly/sysmanage-docs/issues).

## Disclosure Process

1. You report the issue privately.
2. We confirm receipt and investigate; we may ask you for details.
3. We develop and test a fix on `main`.
4. We publish the fixed site, with a security advisory where readers need to
   act, crediting you if you wish.
5. Details are published once the fix is live.

There is no paid bug bounty program.

## More Information

- Security documentation: <https://sysmanage.org/docs/security/>
- How reports are handled and fixes reach you:
  <https://sysmanage.org/whitepapers/secure-development-lifecycle.html>
- Scanning that runs in CI: `.github/workflows/codeql.yml`,
  `.github/workflows/supply-chain.yml`, `.github/workflows/lucky13.yml` and
  `.github/workflows/scorecard.yml`; run the local equivalents with
  `make lint` and `make test-lucky13`.
