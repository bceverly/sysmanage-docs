# Cross-platform Makefile for SysManage Documentation
# Supports Windows, macOS, Linux, OpenBSD, and FreeBSD

# Pin the shell FIRST, before any $(shell ...) below runs.  This repo's recipes
# are POSIX sh (unlike the sibling sysmanage repos, whose Windows recipes are cmd
# batch), so Windows needs Git Bash -- named explicitly so the shell is
# deterministic and independent of PATH.  Override if Git is elsewhere:
#   make SHELL=C:/path/to/bash.exe <target>
# Kept above the UNAME_S/UNAME_M probes on purpose: those are immediate ($(shell)
# inside a `:=`), so with the pin further down they ran under make's default
# Windows shell and each emitted "The system cannot find the path specified."
ifeq ($(OS),Windows_NT)
    SHELL := C:/Program Files/Git/bin/bash.exe
    .SHELLFLAGS := -c
endif

# Detect operating system
UNAME_S := $(shell uname -s 2>/dev/null || echo "Windows")
UNAME_M := $(shell uname -m 2>/dev/null || echo "unknown")

# Set platform-specific variables
ifeq ($(OS),Windows_NT)
    PLATFORM := windows
    # SHELL/.SHELLFLAGS are pinned at the top of this file, ahead of the
    # UNAME_S/UNAME_M probes that would otherwise run under the wrong shell.
    NPM := npm.cmd
    NPX := npx.cmd
    NODE := node.exe
    # On Windows, bare `python3` hits the Microsoft Store app-execution-alias stub
    # ("Python was not found") -- use the py launcher instead.
    PYTHON := py
else ifeq ($(UNAME_S),Darwin)
    PLATFORM := macos
    NPM := npm
    NPX := npx
    NODE := node
else ifeq ($(UNAME_S),Linux)
    PLATFORM := linux
    NPM := npm
    NPX := npx
    NODE := node
else ifeq ($(UNAME_S),OpenBSD)
    PLATFORM := openbsd
    NPM := npm
    NPX := npx
    NODE := node
else ifeq ($(UNAME_S),FreeBSD)
    PLATFORM := freebsd
    NPM := npm
    NPX := npx
    NODE := node
else
    PLATFORM := unknown
    NPM := npm
    NPX := npx
    NODE := node
endif

# Non-Windows default (the Windows branch sets PYTHON := py above).  Prefer a plain
# ``python3``; on systems that only ship a versioned binary (e.g. NetBSD, where the
# interpreter is ``python3.13`` with no ``python3`` symlink) fall back to the newest
# versioned one. ``?=`` leaves the Windows ``py`` untouched, and where ``python3``
# exists (Linux/macOS/*BSD) this resolves to it -- so nothing else changes.
# Prefer this repo's own ./.venv when it exists, so the interpreter is
# deterministic rather than "whatever an activated venv put on PATH" -- working
# in one repo with another repo's venv active otherwise silently changes which
# Python runs these scripts.
PYTHON ?= $(shell if [ -x ./.venv/bin/python3 ]; then echo ./.venv/bin/python3; else for p in python3 python3.14 python3.13 python3.12 python3.11; do command -v $$p >/dev/null 2>&1 && { echo $$p; exit 0; }; done; echo python3; fi)

# Colors for output.  The recipes print these with `echo`, so the values must be
# REAL escape bytes, not the two-character text "\033": not every /bin/sh expands
# that.  FreeBSD's and NetBSD's ash take octal only as \0ddd, so "\033[33m" came
# out verbatim there -- while OpenBSD ksh, Linux dash and macOS sh do expand it,
# which is why only those two BSDs showed the raw codes.  $(shell printf ...)
# settles it once, at parse time, for every shell.
#
# Windows MUST be tested first and must never reach the $(shell) -- it does not
# degrade gracefully there.  Measured on the X13s: with SHELL pinned to Git Bash
# it dies noisily once per color ("process_begin: CreateProcess(NULL, printf
# ..., ...) failed" + "pipe: Bad file descriptor"), and without the pin it
# silently mangles the value to the literal "033[32m".  Git Bash's echo wouldn't
# expand \033 anyway, so Windows takes the monochrome branch by design.
ifeq ($(OS),Windows_NT)
    RED :=
    GREEN :=
    YELLOW :=
    BLUE :=
    RESET :=
else ifdef TERM
    RED    := $(shell printf '\033[31m')
    GREEN  := $(shell printf '\033[32m')
    YELLOW := $(shell printf '\033[33m')
    BLUE   := $(shell printf '\033[34m')
    RESET  := $(shell printf '\033[0m')
else
    RED :=
    GREEN :=
    YELLOW :=
    BLUE :=
    RESET :=
endif

.PHONY: lint-license-headers lint-license-headers-fix release force-release help install-dev install-hooks install-vm-deps install-browsers screenshot clean check-deps platform-info ensure-lint-tools \
       test test-spelling test-markdown-lint test-vale test-accessibility test-links test-lucky13 \
       check-test-deps i18n-validate i18n-markup i18n-code i18n-html-sync no-phases i18n-markup-fix i18n-seed i18n-extract i18n-fix \
       translate translate-dry translate-check lint lint-file-length lint-python lint-security lint-js lint-css lint-css-fix ensure-css-lint-tools

# Default target
help:
	@echo "$(BLUE)SysManage Documentation Build Tools$(RESET)"
	@echo ""
	@echo "$(GREEN)Setup & environment:$(RESET)"
	@echo "  help                   - Show this help message"
	@echo "  install-dev            - Install all development and testing dependencies"
	@echo "  install-browsers       - Install Playwright browsers (screenshots + link/a11y tests)"
	@echo "  install-vm-deps        - Install screenshot VM prerequisites (Vagrant + libvirt)"
	@echo "  setup                  - Full dev environment (install-dev + install-browsers)"
	@echo "  locks                  - Rebuild the hash-locked requirements files and tools/ci/package-lock.json"
	@echo "  check-deps             - Check if required build tools are installed"
	@echo "  check-test-deps        - Check if testing tools are installed"
	@echo "  platform-info          - Show detected platform information"
	@echo ""
	@echo "$(GREEN)Screenshots (reproducible docs images -> assets/images/):$(RESET)"
	@echo "  screenshot             - Generate the single dashboard hero screenshot"
	@echo "  screenshots            - Refresh ALL screenshots across tiers (Community -> Pro -> Enterprise)"
	@echo "  screenshots-community  - Refresh only Community/OSS-tier screenshots"
	@echo "  screenshots-enterprise - Refresh only Enterprise-tier screenshots (resumes a failed [3/3])"
	@echo "  screenshots-vm-up      - Bring the screenshot VM up"
	@echo "  screenshots-vm-down    - Tear the screenshot VM down"
	@echo "  screenshots-pro-build  - Provision a Professional-tier VM (engines + self-signed license)"
	@echo "  screenshots-ent-build  - Provision an Enterprise-tier VM (all engines + self-signed license)"
	@echo "  screenshots-seed       - Seed base OSS demo data + host inventory into the VM"
	@echo "  screenshots-pro-seed   - Seed Professional engine demo data (in-VM ORM)"
	@echo "  screenshots-discovery-seed - Seed Network Discovery reports (in-VM ORM, Enterprise)"
	@echo "  screenshots-malware-seed   - Seed Malware Detection scan jobs + findings (in-VM ORM, Enterprise)"
	@echo "  screenshots-backups-seed   - Seed fleet backups + iCloud backup: target, policies, runs, snapshots, accounts + restore-preview helper (in-VM ORM, OSS)"
	@echo "  screenshots-backups-capture- Re-capture only the Community fleet backup shots (OSS VM, after screenshots-backups-seed)"
	@echo "  screenshots-backups-alt    - Seed the lapsed-license / iCloud-not-enabled state, capture its shots, seed the normal state back (OSS VM)"
	@echo "  screenshots-backups-proxy      - Seed restate-proxy not installed yet, capture its shots, seed the normal state back (OSS VM)"
	@echo "  screenshots-backups-proxy-pro  - Same on the Pro VM: the Bandwidth through restate-proxy dialog, then the Pro+ backup seed back"
	@echo "  screenshots-airgap-seed        - Seed an air-gap disc set: a 3-disc run, disc 1 imported, disc 2 in the import drive (in-VM, Enterprise)"
	@echo "  screenshots-backups-pro-seed   - Seed the Professional+ backup features: encryption, escrow, signing, GFS, verification, drift, tag policies, cloud copy"
	@echo "  screenshots-backups-ent-seed   - Seed the Enterprise backup operations: targets, an off-site copy, moves"
	@echo "  screenshots-backups-pro-capture- Re-capture only the Professional+ backup shots (Pro VM, after screenshots-backups-pro-seed)"
	@echo "  screenshots-ent-seed   - Seed Enterprise engine demo data (in-VM ORM)"
	@echo "  screenshots-fleet-seed - Seed fleet-engine demo data (Pro+ REST)"
	@echo "  screenshots-cfg-seed   - Seed config profiles + drift findings (in-VM ORM)"
	@echo "  screenshots-facts-seed - Seed query packs + watched files (in-VM ORM)"
	@echo "  screenshots-capture    - Capture OSS-tier shots from the shotlist"
	@echo "  screenshots-pro-capture- Capture Professional-tier shots from the shotlist"
	@echo "  screenshots-facts-capture - Re-capture only the query-pack shots (leaves the other Pro images alone)"
	@echo "  screenshots-ent-capture- Capture Enterprise-tier shots from the shotlist"
	@echo "  screenshots-ent-roles  - Capture Enterprise role-gated shots (federation/air-gap role flips)"
	@echo "  screenshots-multitenant- Multi-Tenant SaaS tier only: build, seed tenants, capture (shotlist-multitenant.json)"
	@echo "  screenshots-mt-build   - Provision the Multi-Tenant SaaS VM (OpenBAO, bootstrap, multitenancy on)"
	@echo "  screenshots-mt-seed    - Seed pools + tenants (control-plane REST), then each tenant's hosts + usage (in-VM)"
	@echo "  screenshots-mt-capture - Capture the multitenant-tier shots"
	@echo ""
	@echo "$(GREEN)Internationalization (docs i18n):$(RESET)"
	@echo "  i18n-validate          - Verify every data-i18n key in the HTML exists in every locale"
	@echo "  i18n-markup            - Verify translations keep the <code>/<strong> tags their English has"
	@echo "  i18n-markup-fix        - Re-translate values whose markup was lost (needs SERVICE=)"
	@echo "  i18n-code              - Verify translations keep their English <code> text verbatim; no en/em dashes"
	@echo "  i18n-html-sync         - Verify each page's English says what en.json says (readers see en.json)"
	@echo "  no-phases              - Verify no published page cites a ROADMAP phase number"
	@echo "  i18n-seed              - Fill missing locale keys with '[TODO] <English>' placeholders"
	@echo "  i18n-extract           - Print every data-i18n key referenced in the HTML"
	@echo "  translate              - Fill [TODO] placeholders via the GPU service (SERVICE=http://host:8765)"
	@echo "  translate-dry          - Show what translate would do (no service call, no writes)"
	@echo "  translate-check        - Offline gate: fail if any locale string is still untranslated"
	@echo "  lint                   - Run all gates (pylint + bandit + eslint + file-length + i18n)"
	@echo "  lint-supply-chain      - Hidden characters, opaque content, workflows, backdoor rules"
	@echo "  lint-workflows         - zizmor + actionlint over .github/ (pinned, verified tools)"
	@echo "  lint-semgrep-packs     - Semgrep registry packs over assets/js + scripts (gating)"
	@echo "  analyze-supply-chain   - OSV-Scanner, deptry, vulture (advisory counts)"
	@echo "  lint-python            - Run pylint over the first-party Python only"
	@echo "  lint-security          - Run bandit (Medium+High) over the first-party Python only"
	@echo "  lint-js                - Run eslint over the first-party JS/MJS only"
	@echo "  docs-version-sync      - Set the docs version (all languages) to the shipped release"
	@echo "  test-scripts           - pytest for the scripts/ tools (offline)"
	@echo ""
	@echo "$(GREEN)Testing targets (mirrors CI/CD):$(RESET)"
	@echo "  test                   - Run all tests (spelling, markdown lint, style, a11y, links, i18n)"
	@echo "  test-spelling          - Run typos spell checker"
	@echo "  test-markdown-lint     - Run markdownlint on README.md and SCREENSHOTS.md"
	@echo "  test-vale              - Run Vale documentation style checker"
	@echo "  test-accessibility     - Run pa11y accessibility tests on HTML pages"
	@echo "  test-links             - Run lychee link checker on all Markdown and HTML files"
	@echo "  test-lucky13           - MITRE \"Lucky 13\" unforgivable vulnerability checks (Christey 2007)"
	@echo ""
	@echo "$(GREEN)Packaging & maintenance:$(RESET)"
	@echo "  whitepaper-pdfs        - Print every whitepaper to PDF in all 14 languages (LANGS=en,de for some)"
	@echo "  clean                  - Clean generated files and dependencies"
	@echo "  prune-repo             - Remove stale/generated files from the working tree"
	@echo "  prune-repo-dry         - Show what prune-repo would remove (dry run)"
	@echo ""
	@echo "$(YELLOW)Platform detected: $(PLATFORM)$(RESET)"
	@echo ""
	@echo "$(YELLOW)Release & versioning:$(RESET)"
	@echo "  make release           - Cut a release: bump version markers, lint, commit, tag, push."
	@echo "                           Auto-increments the last component (3.5.1.26 -> 3.5.1.27)."
	@echo "                           New series: make release VERSION=3.6.0.0  (4 parts required)"
	@echo "                           Refuses to run on a dirty tree or with untracked source."
	@echo "                           Flags: DRY_RUN=1 YES=1 SKIP_LINT=1 MSG=... ALLOW_DIRTY=1 ALLOW_UNTRACKED=1"
	@echo "  make force-release     - make release without 'make lint' and past the pre-commit/pre-push hooks."
	@echo "                           Optional VERSION=x.x.x.x; the site then deploys untested."
	@echo ""
	@echo "$(YELLOW)i18n / translation:$(RESET)"
	@echo "  make i18n-fix          - THE fix-it command: seed, requeue, translate, re-verify."
	@echo "                           Needs the GPU service: make i18n-fix SERVICE=http://<host>:8765"
	@echo "  make i18n-strict       - Catch English-identical, stale and wrong-language values"
	@echo "  make i18n-verify       - Every translation proven (ledger + deterministic checks)"
	@echo "  make i18n-verify-run   - Verify unledgered translations (needs SERVICE=)"
	@echo ""
	@echo "$(YELLOW)Other targets:$(RESET)"
	@echo "  make install-hooks     - Point core.hooksPath at the in-repo .githooks/"
	@echo "  make lint-file-length  - No source file over 1000 lines (the pre-push gate)"
	@echo "  make lint-license-headers - Copyright + license header on every source file"
	@echo "  make lint-license-headers-fix - Add missing headers / bump a stale year"
	@echo "  make ensure-lint-tools - Create the lint venv (pylint + bandit) if absent"
	@echo "  make ensure-js-lint-tools - Install the local eslint devDependency if absent"
	@echo "  make screenshots-check-vm-config - Validate the screenshot VM configuration"

# Show platform information
platform-info:
	@echo "$(BLUE)Platform Information:$(RESET)"
	@echo "Operating System: $(UNAME_S)"
	@echo "Architecture: $(UNAME_M)"
	@echo "Platform: $(PLATFORM)"
	@echo "NPM command: $(NPM)"
	@echo "NPX command: $(NPX)"
	@echo "Node command: $(NODE)"

# Check if required tools are available
check-deps:
	@echo "$(BLUE)Checking dependencies...$(RESET)"
	@command -v $(NODE) >/dev/null 2>&1 || { echo "$(RED)Error: Node.js is not installed$(RESET)"; exit 1; }
	@echo "$(GREEN)✓ Node.js found: $$($(NODE) --version)$(RESET)"
	@# Probe by running it: on Windows NPM is npm.cmd and Git Bash's `command -v`
	@# does not treat .cmd files as executable, so it would falsely report missing.
	@$(NPM) --version >/dev/null 2>&1 || { echo "$(RED)Error: npm is not installed$(RESET)"; exit 1; }
	@echo "$(GREEN)✓ npm found: $$($(NPM) --version)$(RESET)"
	@echo "$(GREEN)All required tools are available$(RESET)"

# The CI tools' own manifest (tools/ci/package.json + its tracked lockfile):
# the exact pa11y, http-server and Playwright the workflows install with
# `npm ci --ignore-scripts --prefix tools/ci`.  Run from here, never npx or a
# global install, so local runs use CI's versions.
CI_TOOLS_BIN := tools/ci/node_modules/.bin

# Install development dependencies (screenshots + all testing tools)
install-dev: check-deps
	@echo "$(BLUE)Installing development dependencies...$(RESET)"
	@echo ""
	@# --- Playwright (for screenshots) ---
	@if [ ! -f package.json ]; then \
		echo "$(YELLOW)Initializing package.json...$(RESET)"; \
		$(NPM) init -y; \
	fi
	@# package.json's dependencies (Playwright for the screenshot scripts) and
	@# devDependencies (eslint, stylelint) as package.json names them.
	@# --ignore-scripts: no package's install script runs (browsers come from
	@# install-browsers).
	@echo "$(YELLOW)Installing Playwright, eslint and stylelint (package.json)...$(RESET)"
	@$(NPM) install --ignore-scripts
	@echo "$(GREEN)✓ Playwright, eslint and stylelint installed$(RESET)"
	@echo ""
	@# --- CI tools (tools/ci: pa11y, http-server, Playwright for the PDFs) ---
	@# The exact versions and lockfile the accessibility and deploy workflows
	@# install, so a local run uses what CI uses.  Never global, never sudo.
	@echo "$(YELLOW)Installing the CI tools (tools/ci: pa11y, http-server)...$(RESET)"
	@$(NPM) ci --ignore-scripts --no-audit --no-fund --prefix tools/ci
	@echo "$(GREEN)✓ CI tools installed in tools/ci/node_modules$(RESET)"
	@echo ""
	@# --- npm global tools ---
	@# `npm install -g` writes under the system-managed prefix
	@# (/usr/local/lib/node_modules on Linux), which requires elevated
	@# privileges.  Wrap with sudo when the prefix isn't writable.
	@echo "$(YELLOW)Installing npm global tools (markdownlint-cli2)...$(RESET)"
	@NPM_PREFIX=$$($(NPM) prefix -g 2>/dev/null); \
	if [ -w "$$NPM_PREFIX/lib" ] || [ -w "$$NPM_PREFIX" ]; then \
		SUDO=""; \
	else \
		SUDO="sudo"; \
		echo "$(YELLOW)(npm prefix $$NPM_PREFIX is not user-writable; using sudo)$(RESET)"; \
	fi; \
	command -v markdownlint-cli2 >/dev/null 2>&1 && echo "$(GREEN)✓ markdownlint-cli2 already installed$(RESET)" || $$SUDO $(NPM) install -g markdownlint-cli2
	@echo "$(GREEN)✓ npm global tools installed$(RESET)"
	@echo ""
	@# pa11y bundles puppeteer-core, which needs a Chrome binary downloaded
	@# separately into ~/.cache/puppeteer.  Without this, `make test-accessibility`
	@# fails with "Could not find Chrome (ver. ...)" -- the Playwright chromium
	@# from `make install-browsers` lives in a different cache dir and isn't
	@# discoverable by puppeteer-core.
	@echo "$(YELLOW)Installing puppeteer Chrome for pa11y...$(RESET)"
	@if [ ! -x $(CI_TOOLS_BIN)/pa11y ]; then \
		echo "$(YELLOW)⊘ pa11y not installed -- skipping puppeteer Chrome$(RESET)"; \
	elif [ -d "$$HOME/.cache/puppeteer/chrome" ] && [ -n "$$(ls -A $$HOME/.cache/puppeteer/chrome 2>/dev/null)" ]; then \
		echo "$(GREEN)✓ puppeteer Chrome already installed in ~/.cache/puppeteer$(RESET)"; \
	else \
		$(CI_TOOLS_BIN)/puppeteer browsers install chrome || echo "$(YELLOW)⊘ puppeteer Chrome install failed (no Chrome build for this OS, e.g. OpenBSD) -- accessibility tests will skip$(RESET)"; \
	fi
	@echo ""
	@# --- Cargo tools (typos, lychee) ---
	@echo "$(YELLOW)Installing cargo tools (typos-cli, lychee)...$(RESET)"
	@if ! command -v cargo >/dev/null 2>&1; then \
		echo "$(YELLOW)⊘ cargo not installed -- skipping typos/lychee (Rust tools; unavailable on OpenBSD). Their checks will be skipped by 'make test'.$(RESET)"; \
	else \
		command -v typos >/dev/null 2>&1 && echo "$(GREEN)✓ typos already installed$(RESET)" || cargo install typos-cli@1.42.3 --locked; \
		command -v lychee >/dev/null 2>&1 && echo "$(GREEN)✓ lychee already installed$(RESET)" || cargo install lychee; \
		echo "$(GREEN)✓ Cargo tools installed$(RESET)"; \
	fi
	@echo ""
	@# --- Vale (platform-specific) ---
	@echo "$(YELLOW)Installing Vale...$(RESET)"
	@command -v vale >/dev/null 2>&1 && echo "$(GREEN)✓ vale already installed$(RESET)" || { \
		if [ "$(PLATFORM)" = "macos" ]; then \
			echo "Installing vale via Homebrew..."; \
			brew install vale; \
		elif [ "$(PLATFORM)" = "linux" ] && command -v snap >/dev/null 2>&1; then \
			echo "Installing vale via snap..."; \
			sudo snap install vale; \
		else \
			echo "$(YELLOW)⊘ vale not auto-installable on this platform (no OpenBSD build) -- skipping. Manual: https://vale.sh/docs/install$(RESET)"; \
		fi; \
	}
	@echo "$(GREEN)✓ Vale step complete$(RESET)"
	@echo ""
	@# --- Python lint tooling (pylint + bandit) for ``make lint`` ---
	@echo "$(YELLOW)Installing Python lint tools (pylint, bandit) into $(LINT_VENV)...$(RESET)"
	@$(MAKE) --no-print-directory ensure-lint-tools \
		|| echo "$(YELLOW)⊘ lint venv bootstrap failed -- see requirements-dev.lock.txt for 'make lint'$(RESET)"
	@echo "$(GREEN)✓ Python lint tools step complete$(RESET)"
	@echo ""
	@# --- Screenshot VM prerequisites (Vagrant + libvirt) ---
	@$(MAKE) install-vm-deps
	@echo ""
	@# --- Git hooks (pre-push runs `make lint`, matching the other repos) ---
	@$(MAKE) --no-print-directory install-hooks || true
	@echo ""
	@echo "$(GREEN)✓ All development dependencies installed$(RESET)"
	@echo ""
	@echo "$(BLUE)Next steps:$(RESET)"
	@echo "1. Run 'make install-browsers' to install Playwright browser binaries (for screenshots)"
	@echo "2. Run 'make test' to run the full local test suite"
	@echo "3. If you were just added to the 'libvirt' group, log out/in (or 'newgrp libvirt') before 'make screenshots'"

# Activate the in-repo .githooks/ directory by pointing core.hooksPath at it,
# matching sysmanage / sysmanage-agent / sysmanage-professional-plus.  The
# pre-push hook runs `make lint` (file-length + pylint + bandit + eslint +
# i18n) before every push.  Idempotent; no-ops outside a git working tree.
install-hooks:
	@if git rev-parse --git-dir >/dev/null 2>&1; then \
		git config core.hooksPath .githooks; \
		chmod +x .githooks/* 2>/dev/null || true; \
		echo "$(GREEN)[OK] Git hooks installed (core.hooksPath = .githooks)$(RESET)"; \
		echo "Active hooks:"; \
		ls -1 .githooks/ 2>/dev/null | grep -v '^README' | sed 's/^/  /' || true; \
	else \
		echo "$(YELLOW)[INFO] Not in a git working tree -- skipping hook install.$(RESET)"; \
	fi

# Screenshot-pipeline VM prerequisites: Vagrant + libvirt/KVM + the vagrant-libvirt
# plugin. Idempotent (skips what's already present). apt/Linux only -- on other
# platforms it prints manual guidance (see screenshots/README.md) without failing.
# Called by install-dev; also runnable standalone.
install-vm-deps:
	@echo "$(YELLOW)Installing screenshot VM prerequisites (Vagrant + libvirt)...$(RESET)"
	@if ! command -v apt-get >/dev/null 2>&1; then \
		echo "$(YELLOW)Not an apt-based system -- install Vagrant + a VM provider manually:$(RESET)"; \
		echo "  see screenshots/README.md -> Prerequisites"; \
	else \
		if command -v vagrant >/dev/null 2>&1; then \
			echo "$(GREEN)✓ vagrant already installed$(RESET)"; \
		else \
			echo "Adding HashiCorp apt repo + installing Vagrant..."; \
			wget -qO- https://apt.releases.hashicorp.com/gpg | sudo gpg --dearmor -o /usr/share/keyrings/hashicorp-archive-keyring.gpg; \
			echo "deb [signed-by=/usr/share/keyrings/hashicorp-archive-keyring.gpg] https://apt.releases.hashicorp.com $$(lsb_release -cs) main" | sudo tee /etc/apt/sources.list.d/hashicorp.list >/dev/null; \
			sudo apt-get update; \
			sudo apt-get install -y vagrant; \
		fi; \
		echo "Installing libvirt/KVM provider packages..."; \
		sudo apt-get install -y qemu-system-x86 libvirt-daemon-system libvirt-clients libvirt-dev ebtables dnsmasq-base build-essential; \
		if id -nG "$$USER" | tr ' ' '\n' | grep -qx libvirt; then \
			echo "$(GREEN)✓ already in libvirt group$(RESET)"; \
		else \
			sudo usermod -aG libvirt "$$USER"; \
			echo "$(YELLOW)Added $$USER to 'libvirt' -- log out/in (or 'newgrp libvirt') before 'make screenshots'.$(RESET)"; \
		fi; \
		if vagrant plugin list 2>/dev/null | grep -q vagrant-libvirt; then \
			echo "$(GREEN)✓ vagrant-libvirt plugin already installed$(RESET)"; \
		else \
			echo "Installing vagrant-libvirt plugin..."; \
			vagrant plugin install vagrant-libvirt; \
		fi; \
	fi
	@echo "$(GREEN)✓ Screenshot VM prerequisites done$(RESET)"

# Install Playwright browsers
install-browsers:
	@echo "$(BLUE)Installing Playwright browsers...$(RESET)"
	@if [ ! -d node_modules/playwright ]; then \
		echo "$(RED)Error: Playwright not installed. Run 'make install-dev' first.$(RESET)"; \
		exit 1; \
	fi
	@if [ "$$(uname -s)" = "OpenBSD" ] || [ "$$(uname -s)" = "NetBSD" ] || [ "$$(uname -s)" = "FreeBSD" ]; then \
		echo "$(YELLOW)⊘ Playwright has no $$(uname -s) browser build -- skipping Chromium install. Screenshots run on Linux/macOS/Windows.$(RESET)"; \
	else \
		echo "$(YELLOW)Installing Chromium browser...$(RESET)"; \
		$(NPX) playwright install chromium; \
		echo "$(GREEN)✓ Browsers installed successfully$(RESET)"; \
	fi

# Generate screenshot
screenshot:
	@echo "$(BLUE)Generating dashboard screenshot...$(RESET)"
	@if [ ! -f screenshot-generator.js ]; then \
		echo "$(RED)Error: screenshot-generator.js not found$(RESET)"; \
		exit 1; \
	fi
	@if [ ! -d node_modules/playwright ]; then \
		echo "$(RED)Error: Playwright not installed. Run 'make install-dev' first.$(RESET)"; \
		exit 1; \
	fi
	@echo "$(YELLOW)Running screenshot generator...$(RESET)"
	@$(NODE) screenshot-generator.js
	@echo "$(GREEN)✓ Screenshot generated successfully$(RESET)"

# ---- Automated documentation screenshots (screenshots/ pipeline) ------------
# Reproducible screenshots: provision a VM, seed demo data (REST + WS), drive the
# UI with Playwright, write PNGs into assets/images/. See screenshots/README.md.
.PHONY: screenshots screenshots-community screenshots-assettag-seed screenshots-timesync-seed screenshots-hardware-seed screenshots-enterprise screenshots-seed screenshots-capture screenshots-vm-up screenshots-vm-down screenshots-pro-build screenshots-pro-seed screenshots-pro-capture screenshots-ent-build screenshots-ent-seed screenshots-ent-capture screenshots-ent-roles screenshots-fleet-seed screenshots-cfg-seed screenshots-facts-seed screenshots-facts-capture screenshots-advisor-seed screenshots-advisor-capture screenshots-discovery-seed screenshots-discovery-capture screenshots-autoupdates-seed screenshots-cleanup-seed screenshots-security-seed screenshots-autoupdates-capture screenshots-malware-seed screenshots-malware-capture screenshots-hardware-capture screenshots-backups-seed screenshots-backups-capture screenshots-backups-alt screenshots-backups-pro-seed screenshots-backups-ent-seed screenshots-backups-pro-capture screenshots-backups-proxy screenshots-backups-proxy-pro screenshots-airgap-seed screenshots-multitenant screenshots-mt-build screenshots-mt-seed screenshots-mt-capture

SHOTS_DIR := screenshots
# Run a seed inside the screenshot VM and STOP the run if it fails (see
# screenshots/vm_seed.sh: the old `| sed || echo` never noticed a crash).
VM_PY := cd /opt/sysmanage && sudo env PYTHONPATH=/opt/sysmanage /opt/sysmanage/.venv/bin/python - 2>&1
VM_SEED := RED='$(RED)' YELLOW='$(YELLOW)' RESET='$(RESET)' sh vm_seed.sh
# Load screenshots/config.env (targets, admin + demo creds) if present.
-include $(SHOTS_DIR)/config.env
# Targets default to EMPTY: the seed/capture recipes then auto-resolve the VM's
# private (libvirt) IP and hit it directly. We can't use localhost: the VM forwards
# 8080/3000 to the host, but if you also run sysmanage on the host those ports
# collide and localhost answers from the wrong instance. Hitting the VM by IP is
# unambiguous. Set these in config.env to point seed/capture at any other instance.
SCREENSHOT_TARGET_API ?=
SCREENSHOT_TARGET_WEB ?=
SCREENSHOT_ADMIN ?= admin@sysmanage.org
# Capture as the built-in admin: it holds all security roles, so RBAC-gated UI
# (the host-detail "eye" icon, the audit-log viewer, etc.) actually renders. A
# role-less demo user would have those controls hidden. The demo users still appear
# on the Users page; we just don't log in as one.
SCREENSHOT_USER ?= admin@sysmanage.org
# Throwaway-VM dev defaults (not secrets): the admin password matches provision.sh's
# SYSMANAGE_ADMIN_PW fallback. Override in screenshots/config.env for a non-default instance.
SCREENSHOT_ADMIN_PW ?= ChangeMe-Dev-Only!
SCREENSHOT_PW ?= ChangeMe-Dev-Only!

# Lifecycle toggle:
#   FRESH=0 (default, while we get it working) -- reuse/keep the VM. Idempotent:
#       re-running just re-seeds + re-captures against the running VM, and leaves
#       it up so you can inspect it. `vagrant up` won't re-provision a live VM.
#   FRESH=1 (once a full end-to-end run works) -- destroy any existing VM first for
#       a clean slate, then tear it down again at the end. This is the intended
#       steady state (run at the end of a feature phase); flip the default below
#       to 1 when you're ready, or run `make screenshots FRESH=1`.
FRESH ?= 0

# Full pass: (optional clean) -> VM up -> seed -> capture into assets/images/.
# Capture EVERY tier in sequence -- Community Edition (OSS) -> Professional ->
# Enterprise -- re-provisioning + re-licensing the VM between each, then DESTROY the
# VM at the end on success. Long run: each tier re-provisions the box and
# Cython-builds the engines. A failure stops the chain and LEAVES the VM up for
# debugging (teardown only runs on full success). For quick single-tier iteration
# use screenshots-community / screenshots-pro-* / screenshots-ent-*.
#
# [4/4] is the Multi-Tenant SaaS tier (screenshots-multitenant): the same VM
# re-provisioned with OpenBAO and multi-tenancy on, three tenants made through
# the control plane, and the shots in screenshots/shotlist-multitenant.json.
screenshots:
	@echo "$(BLUE)=== All-tier screenshots: Community Edition -> Professional -> Enterprise -> Multi-Tenant SaaS ===$(RESET)"
	@echo "$(YELLOW)Destroying any existing VM for a clean start...$(RESET)"
	@$(MAKE) screenshots-vm-down 2>/dev/null || true
	@echo "$(BLUE)--- [1/4] Community Edition ---$(RESET)"
	@$(MAKE) screenshots-vm-up
	@$(MAKE) screenshots-seed
	@$(MAKE) screenshots-assettag-seed
	@$(MAKE) screenshots-timesync-seed
	@$(MAKE) screenshots-hardware-seed
	@$(MAKE) screenshots-backups-seed
	@$(MAKE) screenshots-cleanup-seed
	@$(MAKE) screenshots-security-seed
	@$(MAKE) screenshots-capture
	@$(MAKE) screenshots-backups-alt
	@$(MAKE) screenshots-backups-proxy
	@echo "$(BLUE)--- [2/4] Professional ---$(RESET)"
	@$(MAKE) screenshots-pro-build
	@$(MAKE) screenshots-seed
	@$(MAKE) screenshots-assettag-seed
	@$(MAKE) screenshots-timesync-seed
	@$(MAKE) screenshots-hardware-seed
	@$(MAKE) screenshots-backups-seed
	@$(MAKE) screenshots-pro-seed
	@$(MAKE) screenshots-backups-pro-seed
	@$(MAKE) screenshots-facts-seed
	@$(MAKE) screenshots-pro-capture
	@$(MAKE) screenshots-backups-proxy-pro
	@echo "$(BLUE)--- [3/4] Enterprise ---$(RESET)"
	@$(MAKE) screenshots-ent-build
	@$(MAKE) screenshots-seed
	@$(MAKE) screenshots-assettag-seed
	@$(MAKE) screenshots-timesync-seed
	@$(MAKE) screenshots-hardware-seed
	@$(MAKE) screenshots-backups-seed
	@$(MAKE) screenshots-pro-seed
	@$(MAKE) screenshots-backups-pro-seed
	@$(MAKE) screenshots-ent-seed
	@$(MAKE) screenshots-backups-ent-seed
	@$(MAKE) screenshots-cfg-seed
	@$(MAKE) screenshots-facts-seed
	@$(MAKE) screenshots-fleet-seed
	@$(MAKE) screenshots-advisor-seed
	@$(MAKE) screenshots-discovery-seed
	@$(MAKE) screenshots-autoupdates-seed
	@$(MAKE) screenshots-cleanup-seed
	@$(MAKE) screenshots-malware-seed
	@$(MAKE) screenshots-airgap-seed
	@$(MAKE) screenshots-ent-capture
	@$(MAKE) screenshots-ent-roles
	@echo "$(BLUE)--- [4/4] Multi-Tenant SaaS ---$(RESET)"
	@$(MAKE) screenshots-mt-build
	@$(MAKE) screenshots-mt-seed
	@$(MAKE) screenshots-mt-capture
	@echo "$(BLUE)All tiers captured -- destroying the VM...$(RESET)"
	@$(MAKE) screenshots-vm-down
	@echo "$(GREEN)✓ All-tier screenshots refreshed in assets/images/; VM destroyed.$(RESET)"

# Community Edition (OSS) tier only -- quick single-tier iteration. The VM is left
# running for fast re-runs; FRESH=1 destroys + reprovisions first and tears down
# after. (This was the old behavior of `make screenshots`.)
# Enterprise tier only -- the same chain `screenshots` runs for [3/3], as a
# single resumable target.  `screenshots` builds all three tiers in sequence, so
# a failure in the Enterprise stage (e.g. the first-boot apt-lock race) otherwise
# means re-running the OSS and Professional VMs from scratch to get back to it.
# The VM is left running for fast re-runs; FRESH=1 destroys + reprovisions first
# and tears down after.
screenshots-enterprise:
	@if [ "$(FRESH)" = "1" ]; then \
		echo "$(YELLOW)FRESH=1: destroying any existing VM for a clean run...$(RESET)"; \
		$(MAKE) screenshots-vm-down; \
	fi
	@$(MAKE) screenshots-ent-build
	@$(MAKE) screenshots-seed
	@$(MAKE) screenshots-assettag-seed
	@$(MAKE) screenshots-timesync-seed
	@$(MAKE) screenshots-hardware-seed
	@$(MAKE) screenshots-backups-seed
	@$(MAKE) screenshots-pro-seed
	@$(MAKE) screenshots-backups-pro-seed
	@$(MAKE) screenshots-ent-seed
	@$(MAKE) screenshots-backups-ent-seed
	@$(MAKE) screenshots-cfg-seed
	@$(MAKE) screenshots-fleet-seed
	@$(MAKE) screenshots-advisor-seed
	@$(MAKE) screenshots-discovery-seed
	@$(MAKE) screenshots-autoupdates-seed
	@$(MAKE) screenshots-cleanup-seed
	@$(MAKE) screenshots-malware-seed
	@$(MAKE) screenshots-airgap-seed
	@$(MAKE) screenshots-ent-capture
	@$(MAKE) screenshots-ent-roles
	@echo "$(GREEN)✓ Enterprise screenshots refreshed in assets/images/$(RESET)"
	@if [ "$(FRESH)" = "1" ]; then \
		echo "$(YELLOW)FRESH=1: tearing down the VM...$(RESET)"; \
		$(MAKE) screenshots-vm-down; \
	else \
		echo "$(BLUE)VM left running (FRESH=0). Re-run for quick iteration, or 'make screenshots-vm-down' to remove it.$(RESET)"; \
	fi

# Multi-Tenant SaaS tier only -- the [4/4] stage of `screenshots` as one
# resumable target.  Provisions the VM with SYSMANAGE_TIER=multitenant_saas (the
# Enterprise engines + multitenancy_engine and a matching self-signed license),
# then provision.sh's multi-tenant block installs OpenBAO with persistent
# storage, runs the product's provisioning bootstrap and turns multi-tenancy
# on.  Tenants are made by screenshots-mt-seed.  FRESH works as elsewhere.
screenshots-multitenant:
	@if [ "$(FRESH)" = "1" ]; then \
		echo "$(YELLOW)FRESH=1: destroying any existing VM for a clean run...$(RESET)"; \
		$(MAKE) screenshots-vm-down; \
	fi
	@$(MAKE) screenshots-mt-build
	@$(MAKE) screenshots-mt-seed
	@$(MAKE) screenshots-mt-capture
	@echo "$(GREEN)✓ Multi-Tenant SaaS screenshots refreshed in assets/images/$(RESET)"
	@if [ "$(FRESH)" = "1" ]; then \
		echo "$(YELLOW)FRESH=1: tearing down the VM...$(RESET)"; \
		$(MAKE) screenshots-vm-down; \
	else \
		echo "$(BLUE)VM left running (FRESH=0). Re-run for quick iteration, or 'make screenshots-vm-down' to remove it.$(RESET)"; \
	fi

screenshots-mt-build: screenshots-check-vm-config
	@command -v vagrant >/dev/null 2>&1 || { echo "$(RED)Vagrant not installed (see screenshots/README.md).$(RESET)"; exit 1; }
	@[ -d ../sysmanage-professional-plus ] || { echo "$(RED)../sysmanage-professional-plus not found.$(RESET)"; exit 1; }
	@echo "$(BLUE)Provisioning a Multi-Tenant SaaS VM (Enterprise engines + multitenancy_engine, OpenBAO, multi-tenancy on)...$(RESET)"
	@cd $(SHOTS_DIR) && vagrant rsync 2>/dev/null || true
	@cd $(SHOTS_DIR) && SYSMANAGE_PRO=1 SYSMANAGE_TIER=multitenant_saas SCREENSHOT_ADMIN_PW="$(SCREENSHOT_ADMIN_PW)" vagrant up --provision

# Two steps: seed_mt.py makes the pools and tenants through the control-plane
# API (each tenant auto-provisioned: its own database, OpenBAO role, backup
# pool and key vault), then seed_mt_tenant.py runs inside the VM and writes
# each tenant's demo hosts and metered backup usage into that tenant's own
# database.  Both are idempotent; either failing stops the run.
screenshots-mt-seed:
	@cd $(SHOTS_DIR) && API="$(SCREENSHOT_TARGET_API)"; \
		if [ -z "$$API" ]; then \
			VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
			[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-mt-build' first.$(RESET)"; exit 1; }; \
			API="http://$$VMIP:8080"; \
		fi; \
		echo "$(BLUE)Seeding tenants -> $$API$(RESET)"; \
		SCREENSHOT_TARGET="$$API" SCREENSHOT_ADMIN="$(SCREENSHOT_ADMIN)" SCREENSHOT_ADMIN_PW="$(SCREENSHOT_ADMIN_PW)" \
			$(PYTHON) seed_mt.py || exit 1; \
		echo "$(BLUE)Seeding each tenant's own database (in-VM)...$(RESET)"; \
		$(VM_SEED) "tenant databases (seed_mt_tenant.py)" $@ "$(VM_PY)" seed_mt_tenant.py

screenshots-mt-capture: install-browsers
	@echo "$(BLUE)Capturing Multi-Tenant SaaS screenshots -> assets/images/$(RESET)"
	@cd $(SHOTS_DIR) && WEB="$(SCREENSHOT_TARGET_WEB)"; \
		if [ -z "$$WEB" ]; then \
			VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
			[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-mt-build' first.$(RESET)"; exit 1; }; \
			WEB="http://$$VMIP:3000"; \
		fi; \
		echo "  web target: $$WEB"; \
		SCREENSHOT_TIER=multitenant SCREENSHOT_TARGET="$$WEB" SCREENSHOT_USER="$(SCREENSHOT_USER)" SCREENSHOT_PW="$(SCREENSHOT_PW)" \
		SCREENSHOT_TRACE="$(SCREENSHOT_TRACE)" \
			$(NODE) capture.mjs

screenshots-community:
	@if [ "$(FRESH)" = "1" ]; then \
		echo "$(YELLOW)FRESH=1: destroying any existing VM for a clean run...$(RESET)"; \
		$(MAKE) screenshots-vm-down; \
	fi
	@$(MAKE) screenshots-vm-up
	@$(MAKE) screenshots-seed
	@$(MAKE) screenshots-assettag-seed
	@$(MAKE) screenshots-timesync-seed
	@$(MAKE) screenshots-hardware-seed
	@$(MAKE) screenshots-backups-seed
	@$(MAKE) screenshots-cleanup-seed
	@$(MAKE) screenshots-security-seed
	@$(MAKE) screenshots-capture
	@$(MAKE) screenshots-backups-alt
	@$(MAKE) screenshots-backups-proxy
	@echo "$(GREEN)✓ Community Edition screenshots refreshed in assets/images/$(RESET)"
	@if [ "$(FRESH)" = "1" ]; then \
		echo "$(YELLOW)FRESH=1: tearing down the VM...$(RESET)"; \
		$(MAKE) screenshots-vm-down; \
	else \
		echo "$(BLUE)VM left running (FRESH=0). Re-run for quick iteration, or 'make screenshots-vm-down' to remove it.$(RESET)"; \
	fi

screenshots-vm-up:
	@command -v vagrant >/dev/null 2>&1 || { \
		echo "$(RED)Vagrant is not installed.$(RESET)"; \
		echo "Install Vagrant + a VM provider (libvirt recommended on Linux) --"; \
		echo "see screenshots/README.md → Prerequisites. Quick version:"; \
		echo "  wget -O- https://apt.releases.hashicorp.com/gpg | sudo gpg --dearmor -o /usr/share/keyrings/hashicorp-archive-keyring.gpg"; \
		echo "  echo \"deb [signed-by=/usr/share/keyrings/hashicorp-archive-keyring.gpg] https://apt.releases.hashicorp.com $$(lsb_release -cs) main\" | sudo tee /etc/apt/sources.list.d/hashicorp.list"; \
		echo "  sudo apt update && sudo apt install -y vagrant qemu-system-x86 libvirt-daemon-system libvirt-clients libvirt-dev ebtables dnsmasq-base build-essential"; \
		echo "  sudo usermod -aG libvirt $$USER   # then re-login (or: newgrp libvirt)"; \
		echo "  vagrant plugin install vagrant-libvirt"; \
		exit 1; \
	}
	@echo "$(BLUE)Bringing up the screenshot VM...$(RESET)"
	@cd $(SHOTS_DIR) && SCREENSHOT_ADMIN_PW="$(SCREENSHOT_ADMIN_PW)" vagrant up
	@echo "$(YELLOW)Waiting for backend...$(RESET)"
	@cd $(SHOTS_DIR) && API="$(SCREENSHOT_TARGET_API)"; \
		[ -n "$$API" ] || API="http://$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'):8080"; \
		echo "  backend target: $$API"; \
		for i in $$(seq 1 30); do curl -fsS $$API/api/health >/dev/null 2>&1 && { echo "  backend up"; break; }; sleep 5; done

screenshots-vm-down:
	@cd $(SHOTS_DIR) && vagrant destroy -f

# Professional tier (checkpoint): (re)provision the VM with SYSMANAGE_PRO=1 so the
# provisioner syncs sysmanage-professional-plus, Cython-builds + installs the engines,
# self-signs a Professional license, and verifies the engines load (then reverts the
# box to OSS state). Needs the sysmanage-professional-plus sibling repo present.
# For a clean build, run 'make screenshots-vm-down' first.
screenshots-pro-build:
	@command -v vagrant >/dev/null 2>&1 || { echo "$(RED)Vagrant not installed (see screenshots/README.md).$(RESET)"; exit 1; }
	@[ -d ../sysmanage-professional-plus ] || { echo "$(RED)../sysmanage-professional-plus not found.$(RESET)"; exit 1; }
	@echo "$(BLUE)Provisioning a Professional-tier VM (engine build + self-signed license)...$(RESET)"
	@# rsync only runs at boot, NOT on a later `vagrant up --provision` against a
	@# live VM. Force it so a rebuilt storage/modules (e.g. a freshly-rebuilt
	@# *-plugin.iife.js) reaches /srv/src before provision copies it into place.
	@cd $(SHOTS_DIR) && vagrant rsync 2>/dev/null || true
	@cd $(SHOTS_DIR) && SYSMANAGE_PRO=1 SYSMANAGE_TIER=professional SCREENSHOT_ADMIN_PW="$(SCREENSHOT_ADMIN_PW)" vagrant up --provision

# Provision an ENTERPRISE-tier VM: same prebuilt-bundle mechanism, but installs the
# full Enterprise engine set (federation, air-gap, virtualization, observability,
# fleet, automation, IdP, mirroring, AV, firewall) and signs a tier=enterprise
# self-signed license. Engine/feature lists are derived from the tier, so this and
# screenshots-pro-build share one provision path.
# Vagrant snapshots each synced folder's config into
# .vagrant/machines/<name>/<provider>/synced_folders at `vagrant up` and REUSES
# that snapshot on every later `vagrant rsync` / `vagrant up --provision`.
# Editing the Vagrantfile therefore does nothing to a VM that already exists --
# which is how an excluded 12 GB agent.db kept being copied into the guest long
# after it was excluded, filling the disk with an error that named the file and
# not the reason.  Detect the drift and say exactly what to do about it.
# Compares the excludes Vagrant PERSISTED for the running machine against the
# ones the Vagrantfile declares now.  Exits non-zero with the remedy when they
# differ; silent when there is no VM (nothing to be stale).
define SYNCED_FOLDER_DRIFT_CHECK
import glob, json, re, sys
persisted = glob.glob(".vagrant/machines/*/*/synced_folders")
if not persisted:
    sys.exit(0)                      # no VM yet: `vagrant up` will read the file
declared = set(re.findall(r'"([^"]+)",', re.search(r"RSYNC_EXCLUDE = \[(.*?)\]", open("Vagrantfile").read(), re.S).group(1)))
stale = []
for path in persisted:
    for kind, folders in json.load(open(path)).items():
        for name, cfg in folders.items():
            got = cfg.get("exclude")
            if got is None:
                continue
            if not declared.issubset(set(got)):
                stale.append((name, sorted(set(declared) - set(got))))
if stale:
    print("The running screenshot VM was created with a DIFFERENT rsync exclude list.")
    print("Vagrant reuses the config it snapshotted at `vagrant up`, so Vagrantfile")
    print("edits do not reach an existing VM -- and files already copied in stay put.")
    for name, missing in stale:
        print("  %s is missing: %s" % (name, ", ".join(missing)))
    print("")
    print("Recreate it so the current config applies:")
    print("    make screenshots-vm-down && make screenshots-enterprise")
    sys.exit(1)
endef
export SYNCED_FOLDER_DRIFT_CHECK

screenshots-check-vm-config:
	@cd $(SHOTS_DIR) && $(PYTHON) -c "$$SYNCED_FOLDER_DRIFT_CHECK"

screenshots-ent-build: screenshots-check-vm-config
	@command -v vagrant >/dev/null 2>&1 || { echo "$(RED)Vagrant not installed (see screenshots/README.md).$(RESET)"; exit 1; }
	@[ -d ../sysmanage-professional-plus ] || { echo "$(RED)../sysmanage-professional-plus not found.$(RESET)"; exit 1; }
	@echo "$(BLUE)Provisioning an Enterprise-tier VM (all engines + self-signed enterprise license)...$(RESET)"
	@# rsync only runs at boot, NOT on a later `vagrant up --provision` against a
	@# live VM. Force it so a rebuilt storage/modules (e.g. a freshly-rebuilt
	@# *-plugin.iife.js) reaches /srv/src before provision copies it into place.
	@cd $(SHOTS_DIR) && vagrant rsync 2>/dev/null || true
	@cd $(SHOTS_DIR) && SYSMANAGE_PRO=1 SYSMANAGE_TIER=enterprise SCREENSHOT_ADMIN_PW="$(SCREENSHOT_ADMIN_PW)" vagrant up --provision

# Seed demo data. REST (seed.py, stdlib-only) creates hosts/tags/users/
# scripts; the inventory (OS, hardware, storage, network, software, pending updates) is
# written straight into the DB by gen_seed_sql.py -> seed_inventory.sql, applied
# inside the VM. Targets SCREENSHOT_TARGET_API if set, else the running VM's IP.
# Seed fleet_engine demo data (groups / bulk / rolling) via the licensed Pro+ fleet
# REST API so the host-detail Fleet tab isn't empty. fleet_engine owns its tables
# internally (no ORM model / no migration in source), so unlike the other seeders this
# MUST go through the engine's own endpoints. seed_fleet.py is defensive -- it skips on
# 402/errors and never fails -- so this is safe to call in the Enterprise pass only.
screenshots-fleet-seed:
	@cd $(SHOTS_DIR) && API="$(SCREENSHOT_TARGET_API)"; \
		if [ -z "$$API" ]; then \
			VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
			[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running.$(RESET)"; exit 1; }; \
			API="http://$$VMIP:8080"; \
		fi; \
		echo "$(BLUE)Seeding fleet data -> $$API$(RESET)"; \
		SCREENSHOT_TARGET="$$API" SCREENSHOT_ADMIN="$(SCREENSHOT_ADMIN)" SCREENSHOT_ADMIN_PW="$(SCREENSHOT_ADMIN_PW)" \
			$(PYTHON) seed_fleet.py || true

screenshots-seed:
	@cd $(SHOTS_DIR) && API="$(SCREENSHOT_TARGET_API)"; \
		if [ -z "$$API" ]; then \
			VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
			[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots' (creates+provisions it), or 'cd screenshots && vagrant up'.$(RESET)"; exit 1; }; \
			API="http://$$VMIP:8080"; \
		fi; \
		echo "$(BLUE)Seeding demo data -> $$API$(RESET)"; \
		SCREENSHOT_TARGET="$$API" SCREENSHOT_ADMIN="$(SCREENSHOT_ADMIN)" SCREENSHOT_ADMIN_PW="$(SCREENSHOT_ADMIN_PW)" \
			$(PYTHON) seed.py; \
		$(PYTHON) gen_seed_sql.py; \
		if [ -z "$(SCREENSHOT_TARGET_API)" ]; then \
			echo "$(BLUE)Applying inventory + map coordinates directly (seed_inventory.sql, seed_geo.sql)...$(RESET)"; \
			$(VM_SEED) --soft "direct inventory seed (seed_inventory.sql, seed_geo.sql)" $@ "sudo -u postgres psql -d sysmanage -v ON_ERROR_STOP=1 -q" seed_inventory.sql seed_geo.sql; \
		else \
			echo "$(YELLOW)External target set -- skipping direct SQL seed (VM-only).$(RESET)"; \
		fi

# Seed Professional-tier engine demo data (vulnerabilities, compliance, health,
# alerts, containers, secrets) straight into the engine result tables via the
# ORM, run INSIDE the Pro VM. Requires a Pro-licensed VM (make screenshots-pro-build)
# AND the OSS hosts seeded first (make screenshots-seed) -- engine data attaches to
# those demo hosts. VM-only (needs the in-VM DB + models).
screenshots-pro-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-pro-build' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding Professional engine demo data (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "pro seed" $@ "$(VM_PY)" seed_pro.py

# Seed Enterprise-tier engine demo data (antivirus, firewall, fleet, automation,
# mirroring, access-groups, virtualization, observability, IdP, federation,
# air-gap) into their tables via the ORM, run INSIDE the Enterprise VM. Requires
# an Enterprise-licensed VM (make screenshots-ent-build) + the OSS hosts seeded
# first (make screenshots-seed); run after screenshots-pro-seed for the shared
# Pro engine data. VM-only.
screenshots-ent-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-ent-build' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding Enterprise engine demo data (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "ent seed" $@ "$(VM_PY)" seed_ent.py

# Configuration profiles + drift findings (Phase 20.1/20.2). Separate from
# screenshots-ent-seed because seed_ent.py is at the 1000-line ceiling and the
# seeders are piped over stdin, so it cannot import a sibling module.
# Run after screenshots-seed (needs the demo hosts).
screenshots-cfg-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-ent-build' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding configuration-management + drift demo data (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "config-management seed" $@ "$(VM_PY)" seed_ent_config.py

# Asset tags (Phase 23.2): machine identities through the real linking code, a
# naming scheme, and tags applied through the real CSV import -- including a
# multi-boot workstation, a VM, a legacy tag the scheme flags and a pending tag.
# OSS data, so it runs in every pass.  Run after screenshots-seed.
screenshots-assettag-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding machines + asset tags (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "asset tag seed" $@ "$(VM_PY)" seed_assettags.py

# Time sync (Phase 23.3): clocks, time services, a week of offset history,
# tag bounds, resyncs, a fleet NTP policy and clock alerts.  OSS data (the
# policy and alerts only render where their engines are licensed), so it runs
# in every pass.  Run after screenshots-seed.
screenshots-timesync-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding clocks + time sync (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "time sync seed" $@ "$(VM_PY)" seed_timesync.py

# Hardware health (Phase 23.1): agent-shaped reports through the REAL
# ingestion code -- a failed drive and a degraded md array with the kernel's
# own evidence, an NVMe with media errors, a drive smartctl could not read
# (the smartmontools recommendation), healthy hosts and one never reported --
# plus open hardware alerts.  OSS data (the alerts only render where their
# engine is licensed), so it runs in every pass.  Run after screenshots-seed.
screenshots-hardware-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding hardware health (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "hardware health seed" $@ "$(VM_PY)" seed_hardware.py

# Fleet backups (Phase 24): one target served by a FreeBSD storage host on
# UFS (the "cannot seal" caution), a backed-up host with path rules, one
# backing up now, one whose last attempt failed, and hosts that cannot run
# restate -- plus a helper that answers the demo host's restore previews
# through the real result ingestion -- and iCloud backup enabled with an
# account in each state (seed_cloud_backup.py).  OSS data, so it runs in
# every pass.  Run after screenshots-seed.  SEED_BACKUPS_ALT=1 seeds the
# alternate state instead (see screenshots-backups-alt).
SEED_BACKUPS_ALT ?=
SEED_BACKUPS_PROXY ?=
screenshots-backups-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding fleet backups + iCloud backup (in-VM ORM)$(if $(SEED_BACKUPS_ALT), -- ALTERNATE state,)...$(RESET)"; \
		for seeder in seed_backups.py seed_cloud_backup.py; do \
			$(VM_SEED) "$$seeder" $@ "cd /opt/sysmanage && sudo env PYTHONPATH=/opt/sysmanage SEED_BACKUPS_ALT=$(SEED_BACKUPS_ALT) SEED_BACKUPS_PROXY=$(SEED_BACKUPS_PROXY) /opt/sysmanage/.venv/bin/python - 2>&1" $$seeder || exit $$?; \
		done

# The Community Backups page in a state the main seed cannot show alongside
# everything else: a Professional+ license that lapsed while rhel-db-01 and
# debian-app-01 were encrypted (the break-glass key export card), and iCloud
# backup not enabled yet (the Enable iCloud backup button).  Seeds it,
# captures the shots marked "alt" in shotlist.json, and seeds the normal
# state back.  OSS VM, after screenshots-seed.
screenshots-backups-alt:
	@$(MAKE) screenshots-backups-seed SEED_BACKUPS_ALT=1
	@$(MAKE) screenshots-capture SCREENSHOT_ALT=1
	@$(MAKE) screenshots-backups-seed SEED_BACKUPS_ALT=

# The backup target's restate-proxy before it is installed: the How hosts
# reach the storage dialog, and the target card with the proxy's address, its
# certificate from the SysManage CA and the restate-proxy is not installed
# warning.  Seeds that state (SEED_BACKUPS_PROXY=1), captures the shots marked
# "alt": "proxy", and seeds the normal state back.  OSS VM, after
# screenshots-seed.
screenshots-backups-proxy:
	@$(MAKE) screenshots-backups-seed SEED_BACKUPS_PROXY=1
	@$(MAKE) screenshots-capture SCREENSHOT_ALT=proxy
	@$(MAKE) screenshots-backups-seed SEED_BACKUPS_PROXY=

# The same on the Professional VM, with one bandwidth rule
# (SEED_BACKUPS_PROXY=pro): the Bandwidth through restate-proxy dialog.  The
# backups seed clears the Pro+ backup rows, so they are seeded back after.
screenshots-backups-proxy-pro:
	@$(MAKE) screenshots-backups-seed SEED_BACKUPS_PROXY=pro
	@$(MAKE) screenshots-pro-capture SCREENSHOT_ALT=proxy
	@$(MAKE) screenshots-backups-seed SEED_BACKUPS_PROXY=
	@$(MAKE) screenshots-backups-pro-seed

# The Professional+ backup features (24.6 / 24.7): encryption with a rotated
# key, the break-glass escrow (a saved key, an export that is now stale),
# snapshot signing, grandfather-father-son retention, scheduled verification,
# the drift timeline and tag policies; then the off-site cloud copy to S3
# (seed_cloud_copy.py).  Pro and Enterprise passes, after
# screenshots-backups-seed (it builds on that seed's policies and snapshots).
screenshots-backups-pro-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-pro-build' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding Professional+ backups (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "Pro+ backups seed" $@ "$(VM_PY)" seed_backups_pro.py && \
		$(VM_SEED) "cloud copy seed" $@ "$(VM_PY)" seed_cloud_copy.py

# The Enterprise backup operations (27.3): three targets, nas copying
# off-site to Offsite, ubuntu-web-01's readable off-site copy, rhel-db-01
# moving to nas-2 and debian-app-01 moved with its old repository kept; then
# the recoveries (seed_backups_recovery.py): fleet restores, a clone and
# restore drills of ubuntu-ws-07 with debian-app-01 as the KVM host; and
# the federation controller's backup status per site and its backup tag
# policies (seed_federation_backups.py, shot in screenshots-ent-roles).
# Enterprise pass, after screenshots-ent-seed and screenshots-backups-pro-seed.
screenshots-backups-ent-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-ent-build' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding Enterprise backup operations (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "Enterprise backups seed" $@ "$(VM_PY)" seed_backups_ent.py && \
		$(VM_SEED) "Enterprise recoveries seed" $@ "$(VM_PY)" seed_backups_recovery.py && \
		$(VM_SEED) "federation backups seed" $@ "$(VM_PY)" seed_federation_backups.py

screenshots-facts-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-ent-build' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding query packs + watched files (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "fact-substrate seed" $@ "$(VM_PY)" seed_facts.py

# An air-gap disc set (seed_airgap.py): a run split into three discs (the
# Download disc picker reads their files, written sparse), disc 1 imported
# and disc 2 in the import drive -- a real small ISO on a loop device, which
# is what the drive probe calls ready.  Run after screenshots-ent-seed (its
# mirrors); captured by screenshots-ent-roles.
screenshots-airgap-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-ent-build' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding the air-gap disc set (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "air-gap seed" $@ "$(VM_PY)" seed_airgap.py

# Advisor demo data (Phase 21.2 S8). Evaluates with the REAL advisor over
# seeded evidence, so every outcome in the shots is one the product computed --
# including the hosts it could NOT assess, which is what the feature is for.
# Run after screenshots-seed, screenshots-pro-seed and screenshots-ent-seed.
screenshots-advisor-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-ent-build' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding advisor evidence + evaluating (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "advisor seed" $@ "$(VM_PY)" seed_advisor.py

# Network Discovery (21.6): neighbor reports from three demo hosts through the
# real service + asset_discovery_engine, a real sweep, and two exclusions.
# Automatic Updates (26.1): policies fired by the licensed automation_engine's
# planner and answered through the real update-result handler -- a run that
# rebooted and came back, one that partly failed, an opted-out host, a policy
# on hold -- plus a "New device on the network" alert rule.
screenshots-autoupdates-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-ent-build' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding automatic updates (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "automatic updates seed" $@ "$(VM_PY)" seed_autoupdates.py

# Old kernels and unneeded packages (package & kernel hygiene): ubuntu-web-01
# running 7.0.0-44 with three older kernels and a plan that keeps the running
# and last proven ones, plans on rhel-db-01 and debian-app-01 for the fleet's
# reclaimable space, and two cleanup policies (shown on Enterprise).  Every
# pass, after screenshots-seed.
screenshots-cleanup-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding old kernels and cleanup plans (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "cleanup seed" $@ "$(VM_PY)" seed_cleanup.py

# Commands a host refused by its own command policy (the security pages):
# rhel-db-01 accepts only inventory and security scans, and refused a
# reboot, a package install and a script, recorded through the server's own
# refusal handling so the audit entries are chained like real ones.  OSS
# data, captured in the Community pass.  Run after screenshots-seed.
screenshots-security-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding commands refused by a host's command policy (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "security seed" $@ "$(VM_PY)" seed_security.py

screenshots-discovery-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-ent-build' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding network discovery reports (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "discovery seed" $@ "$(VM_PY)" seed_discovery.py

# Malware Detection (21.3): real scan jobs through the real job + result path
# and the licensed malware_engine, a quarantine and a false-positive decision.
screenshots-malware-seed:
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-ent-build' first.$(RESET)"; exit 1; }; \
		echo "$(BLUE)Seeding malware scan jobs + findings (in-VM ORM)...$(RESET)"; \
		$(VM_SEED) "malware seed" $@ "$(VM_PY)" seed_malware.py

# Capture into assets/images/. Targets SCREENSHOT_TARGET_WEB if set, else the
# running VM's private IP (resolved via vagrant ssh).
screenshots-capture: install-browsers
	@echo "$(BLUE)Capturing screenshots -> assets/images/$(RESET)"
	@cd $(SHOTS_DIR) && WEB="$(SCREENSHOT_TARGET_WEB)"; \
		if [ -z "$$WEB" ]; then \
			VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
			[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots' (creates+provisions it), or 'cd screenshots && vagrant up'.$(RESET)"; exit 1; }; \
			WEB="http://$$VMIP:3000"; \
		fi; \
		echo "  web target: $$WEB"; \
		SCREENSHOT_TARGET="$$WEB" SCREENSHOT_USER="$(SCREENSHOT_USER)" SCREENSHOT_PW="$(SCREENSHOT_PW)" \
		SCREENSHOT_TRACE="$(SCREENSHOT_TRACE)" \
			$(NODE) capture.mjs

# Capture the Professional-tier shots (tier=pro in shotlist.json) against the
# Pro-licensed VM. Run AFTER: screenshots-pro-build, screenshots-seed,
# screenshots-pro-seed. Identical to screenshots-capture but with SCREENSHOT_TIER=pro,
# so it only captures the Pro pages and leaves the OSS shots untouched.
screenshots-pro-capture: install-browsers
	@echo "$(BLUE)Capturing Professional-tier screenshots -> assets/images/$(RESET)"
	@cd $(SHOTS_DIR) && WEB="$(SCREENSHOT_TARGET_WEB)"; \
		if [ -z "$$WEB" ]; then \
			VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
			[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-pro-build' first.$(RESET)"; exit 1; }; \
			WEB="http://$$VMIP:3000"; \
		fi; \
		echo "  web target: $$WEB"; \
		SCREENSHOT_TIER=pro SCREENSHOT_TARGET="$$WEB" SCREENSHOT_USER="$(SCREENSHOT_USER)" SCREENSHOT_PW="$(SCREENSHOT_PW)" \
		SCREENSHOT_TRACE="$(SCREENSHOT_TRACE)" \
			$(NODE) capture.mjs

# Re-capture ONLY the fact-substrate shots (query packs), against a Pro VM that
# is already built and seeded. A full screenshots-pro-capture would also re-shoot
# the other 21 Pro images and churn them in git for no reason, so this exists to
# keep a two-image fix to two images. Needs: screenshots-pro-build,
# screenshots-seed, screenshots-pro-seed, screenshots-facts-seed.
screenshots-facts-capture:
	@$(MAKE) screenshots-pro-capture \
		SCREENSHOT_ONLY=pro-query-packs,pro-query-pack-runs

# Re-capture ONLY the advisor shots, against an Enterprise VM that is built and
# seeded (screenshots-ent-build, -seed, -pro-seed, -ent-seed, -advisor-seed), so
# an advisor-only change stays advisor-only (the four 21.2 shots and the
# four 21.4 posture shots).
screenshots-advisor-capture:
	@$(MAKE) screenshots-ent-capture \
		SCREENSHOT_ONLY=ent-advisor,ent-advisor-proposals,ent-advisor-packs,ent-host-advisor,ent-advisor-posture,ent-advisor-threat-model,ent-advisor-threat-model-diff,ent-advisor-posture-remedy

# Re-capture ONLY the Network Discovery shots (21.6), against an Enterprise VM
# that is built and seeded (through screenshots-discovery-seed).
screenshots-discovery-capture:
	@$(MAKE) screenshots-ent-capture \
		SCREENSHOT_ONLY=ent-asset-discovery,ent-asset-discovery-known,ent-asset-discovery-static,ent-asset-discovery-sweeps

# Re-capture ONLY the Automatic Updates and new-device rule shots (26.1, 26.9),
# against an Enterprise VM that is up and seeded (screenshots-autoupdates-seed).
screenshots-autoupdates-capture:
	@$(MAKE) screenshots-ent-capture \
		SCREENSHOT_ONLY=ent-auto-updates,ent-auto-updates-host,ent-auto-updates-fleets,ent-auto-updates-rollouts,ent-new-device-rule

# Re-capture ONLY the Hardware Health shots (23.1), against an OSS VM that is
# up and seeded (screenshots-vm-up, screenshots-seed, screenshots-hardware-seed).
screenshots-hardware-capture:
	@$(MAKE) screenshots-capture \
		SCREENSHOT_ONLY=hardware-health-fleet,hardware-health-host

# Re-capture ONLY the fleet backup shots (Phase 24), against an OSS VM that is
# up and seeded (screenshots-vm-up, screenshots-seed, screenshots-backups-seed).
# The restore-preview shots need the seed's helper, which runs for two hours.
# The lapsed-license and Enable iCloud backup shots: screenshots-backups-alt.
screenshots-backups-capture:
	@$(MAKE) screenshots-capture \
		SCREENSHOT_ONLY=backups-hosts,backups-target,backups-policy,backups-restore,backups-restore-in-place,backups-cloud,backups-cloud-code,backups-cloud-services,backups-cloud-kind-dialog

# Re-capture ONLY the Professional+ backup shots, against a Pro VM seeded
# through screenshots-backups-pro-seed.
screenshots-backups-pro-capture:
	@$(MAKE) screenshots-pro-capture \
		SCREENSHOT_ONLY=pro-backups-escrow-banner,pro-backups-encryption,pro-backups-signing,pro-backups-card,pro-backups-card-tag,pro-backups-use-tag,pro-backups-tag-policies,pro-backups-retention,pro-backups-drift,pro-backups-package-restore,pro-backups-cloud-copy,pro-backups-cloud-copy-settings

# Re-capture ONLY the Malware Detection shots (21.3), against an Enterprise VM
# that is built and seeded (through screenshots-malware-seed).
screenshots-malware-capture:
	@$(MAKE) screenshots-ent-capture \
		SCREENSHOT_ONLY=ent-malware,ent-malware-decided,ent-malware-scans,ent-malware-scan-dialog,ent-malware-rulesets

# Capture the Enterprise-tier shots (tier=enterprise in shotlist.json) against the
# Enterprise-licensed VM. Run AFTER: screenshots-ent-build, screenshots-seed,
# screenshots-pro-seed, screenshots-ent-seed.
screenshots-ent-capture: install-browsers
	@echo "$(BLUE)Capturing Enterprise-tier screenshots -> assets/images/$(RESET)"
	@cd $(SHOTS_DIR) && WEB="$(SCREENSHOT_TARGET_WEB)"; \
		if [ -z "$$WEB" ]; then \
			VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
			[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running. Run 'make screenshots-ent-build' first.$(RESET)"; exit 1; }; \
			WEB="http://$$VMIP:3000"; \
		fi; \
		echo "  web target: $$WEB"; \
		SCREENSHOT_TIER=enterprise SCREENSHOT_TARGET="$$WEB" SCREENSHOT_USER="$(SCREENSHOT_USER)" SCREENSHOT_PW="$(SCREENSHOT_PW)" \
		SCREENSHOT_TRACE="$(SCREENSHOT_TRACE)" \
			$(NODE) capture.mjs

# Re-capture the role-gated Enterprise shots (federation Sites + air-gap), which
# render real content only when the server's federation_role/air_gap_role match
# (route mounting happens at backend startup, so each role change needs a
# restart). Two passes: (A) coordinator+collector -> Sites x3 + Air-Gap
# Collections, its New Collection Run dialog and disc picker; (B) repository
# -> Air-Gap Repositories and its Import from Media panel. Run after
# screenshots-ent-seed and screenshots-airgap-seed.
screenshots-ent-roles: install-browsers
	@cd $(SHOTS_DIR) && VMIP=$$(vagrant ssh -c 'hostname -I' 2>/dev/null | awk '{print $$1}' | tr -d '\r'); \
		[ -n "$$VMIP" ] || { echo "$(RED)Screenshot VM not running.$(RESET)"; exit 1; }; \
		WEB="http://$$VMIP:3000"; \
		echo "$(BLUE)Pass A: federation_role=coordinator, air_gap_role=collector$(RESET)"; \
		cat set_roles.py | vagrant ssh -c "cd /opt/sysmanage && sudo env PYTHONPATH=/opt/sysmanage FEDERATION_ROLE=coordinator AIR_GAP_ROLE=collector /opt/sysmanage/.venv/bin/python - 2>&1" 2>/dev/null | sed 's/^/  /'; \
		echo "$(BLUE)  restarting backend to re-mount role routes...$(RESET)"; \
		vagrant ssh -c "cd /opt/sysmanage && sudo make stop >/dev/null 2>&1; sudo bash -c 'cd /opt/sysmanage && setsid make start >/var/log/sysmanage-start.log 2>&1 </dev/null &'" 2>/dev/null; \
		sleep 45; \
		SCREENSHOT_TIER=enterprise SCREENSHOT_ONLY=ent-sites,ent-sites-map,ent-sites-tiles,ent-airgap-collections,ent-airgap-new-run,ent-airgap-disc-picker,ent-federation-hosts,ent-federation-site-backups,ent-federation-backup-policies \
			SCREENSHOT_TARGET="$$WEB" SCREENSHOT_USER="$(SCREENSHOT_USER)" SCREENSHOT_PW="$(SCREENSHOT_PW)" $(NODE) capture.mjs || true; \
		echo "$(BLUE)Pass B: air_gap_role=repository, federation_role=none$(RESET)"; \
		cat set_roles.py | vagrant ssh -c "cd /opt/sysmanage && sudo env PYTHONPATH=/opt/sysmanage AIR_GAP_ROLE=repository FEDERATION_ROLE=none /opt/sysmanage/.venv/bin/python - 2>&1" 2>/dev/null | sed 's/^/  /'; \
		echo "$(BLUE)  restarting backend...$(RESET)"; \
		vagrant ssh -c "cd /opt/sysmanage && sudo make stop >/dev/null 2>&1; sudo bash -c 'cd /opt/sysmanage && setsid make start >/var/log/sysmanage-start.log 2>&1 </dev/null &'" 2>/dev/null; \
		sleep 45; \
		SCREENSHOT_TIER=enterprise SCREENSHOT_ONLY=ent-airgap-repositories,ent-airgap-import \
			SCREENSHOT_TARGET="$$WEB" SCREENSHOT_USER="$(SCREENSHOT_USER)" SCREENSHOT_PW="$(SCREENSHOT_PW)" $(NODE) capture.mjs || true; \
		echo "$(BLUE)Back to air_gap_role=standard, federation_role=none$(RESET)"; \
		cat set_roles.py | vagrant ssh -c "cd /opt/sysmanage && sudo env PYTHONPATH=/opt/sysmanage AIR_GAP_ROLE=standard FEDERATION_ROLE=none /opt/sysmanage/.venv/bin/python - 2>&1" 2>/dev/null | sed 's/^/  /'; \
		echo "$(GREEN)Role-gated re-capture done. (Box back to air_gap_role=standard: the Multi-Tenant stage reuses this VM's database, and a repository server refuses multi-tenancy at startup.)$(RESET)"

# Clean generated files and dependencies
clean:
	@echo "$(BLUE)Cleaning up...$(RESET)"
	@echo "$(YELLOW)Removing node_modules...$(RESET)"
	@rm -rf node_modules
	@echo "$(YELLOW)Removing package-lock.json...$(RESET)"
	@rm -f package-lock.json
	@echo "$(YELLOW)Removing generated screenshots...$(RESET)"
	@rm -f assets/images/dashboard-screenshot.png
	@rm -f assets/images/dashboard-preview.png
	@rm -f assets/images/error-screenshot.png
	@echo "$(GREEN)✓ Cleanup completed$(RESET)"

# Package-repo retention (R2 is the source of truth; repo/ is not in git).
# Pulls the current repo/ down from R2, keeps only the latest 5 versions of each
# package (across apt/rpm/alpine/win/mac/bsd, regenerating the apt/rpm/alpine
# indexes), then deletes exactly the pruned versions from R2 (never a blanket
# --delete, and nothing at all if a release published meanwhile).  Run occasionally (it's independent of releases, which publish
# additively).  Needs AWS creds + R2_ACCOUNT_ID in your env (same as the seed),
# and local dpkg-dev/apt-utils, createrepo_c, apk for index regen.
R2_BUCKET ?= sysmanage-repo
R2_ENDPOINT ?= https://$(R2_ACCOUNT_ID).r2.cloudflarestorage.com
_R2_ARGS = --endpoint-url $(R2_ENDPOINT) --region auto --only-show-errors
# Every key in the bucket, one per line (the listing's date/time/size columns
# stripped; keys may contain spaces).
_R2_LS = aws s3 ls --recursive s3://$(R2_BUCKET)/ --endpoint-url $(R2_ENDPOINT) --region auto | sed -E 's/^[^ ]+ +[^ ]+ +[0-9]+ //'
.PHONY: prune-repo prune-repo-dry
prune-repo-dry:
	@aws s3 sync s3://$(R2_BUCKET)/ repo/ $(_R2_ARGS)
	@KEEP=5 DRY_RUN=1 ./scripts/prune-package-repo.sh

prune-repo:
	@aws s3 sync s3://$(R2_BUCKET)/ repo/ $(_R2_ARGS)
	@test "$$(find repo -type f 2>/dev/null | wc -l)" -gt 50 || { echo "ERROR: R2 pull returned <50 files -- refusing to prune (a bad/empty pull)"; exit 1; }
	@# Snapshot of the bucket as pulled.  A release can publish WHILE this job
	@# runs (both repos trigger it, and the concurrency group only orders
	@# prunes against each other); the old `sync --delete` push then deleted
	@# whatever that release had just uploaded -- the server's 3.11.0.5
	@# Windows MSIs, 2026-10-17 -- and the regenerated indexes would have
	@# dropped its packages too.  So: compare before writing anything back.
	@$(_R2_LS) | sort > .prune-before.txt
	@KEEP=5 DRY_RUN=0 ./scripts/prune-package-repo.sh
	@set -e; \
	$(_R2_LS) | sort > .prune-after.txt; \
	if comm -13 .prune-before.txt .prune-after.txt | grep -q .; then \
		echo "R2 changed during the prune (a release published):"; \
		comm -13 .prune-before.txt .prune-after.txt | head -20; \
		echo "Writing nothing back; the next run prunes."; exit 0; \
	fi; \
	aws s3 sync repo/ s3://$(R2_BUCKET)/ $(_R2_ARGS) --size-only; \
	while IFS= read -r p; do \
		[ -n "$$p" ] || continue; \
		if [ -d "repo/$$p" ] || ! grep -qxF "$$p" .prune-before.txt; then \
			aws s3 rm --recursive "s3://$(R2_BUCKET)/$$p/" $(_R2_ARGS); \
		else \
			aws s3 rm "s3://$(R2_BUCKET)/$$p" $(_R2_ARGS); \
		fi; \
	done < .prune-removed.txt; \
	echo "Removed $$(grep -c . .prune-removed.txt || true) pruned path(s) from R2"
	@# --size-only above is right for package FILES (large, immutable, and a
	@# re-upload of every .deb/.rpm each run would be wasteful) but WRONG for
	@# index files: a regenerated Packages.gz / Release / repodata can be
	@# byte-different at the SAME SIZE, so --size-only silently skips it and
	@# leaves R2 serving a stale index under a fresh Release -> apt reports
	@# "Hash Sum mismatch" and the repo is unusable.  Re-sync just the metadata
	@# without --size-only so content changes always land.
	@# Prefix-scoped, NOT a whole-bucket sync with --exclude: `aws s3 sync`
	@# LISTs both sides in full before filtering client-side, and ListObjects
	@# is a billable R2 Class A operation.  Syncing only the index prefixes
	@# lists only those prefixes.
	@test ! -f .prune-after.txt || ! comm -13 .prune-before.txt .prune-after.txt | grep -q . || exit 0; \
	for d in $$(find repo -type d \( -name dists -o -name repodata \) 2>/dev/null); do \
		aws s3 sync "$$d/" "s3://$(R2_BUCKET)/$${d#repo/}/" $(_R2_ARGS); \
	done

# Install everything needed for development
setup: install-dev install-browsers
	@echo "$(GREEN)✓ Development environment setup completed$(RESET)"
	@echo "$(BLUE)You can now run 'make screenshot' to generate screenshots$(RESET)"

# ============================================================================
# Testing targets - mirrors CI/CD workflows for local pre-push validation
# ============================================================================

# Check if testing tools are installed
check-test-deps:
	@echo "$(BLUE)Checking testing dependencies...$(RESET)"
	@MISSING=0; \
	command -v markdownlint-cli2 >/dev/null 2>&1 && echo "$(GREEN)✓ markdownlint-cli2 found$(RESET)" || { echo "$(RED)✗ markdownlint-cli2 not found (install: npm install -g markdownlint-cli2)$(RESET)"; MISSING=1; }; \
	for t in pa11y http-server; do \
		if [ -x $(CI_TOOLS_BIN)/$$t ]; then echo "$(GREEN)✓ $$t found (tools/ci)$(RESET)"; \
		else echo "$(YELLOW)○ $$t not installed yet -- test-accessibility installs it into tools/ci$(RESET)"; fi; \
	done; \
	for t in typos vale lychee; do \
		if command -v $$t >/dev/null 2>&1; then echo "$(GREEN)✓ $$t found$(RESET)"; \
		else echo "$(YELLOW)○ $$t not found -- its checks will be skipped (no build for this platform, e.g. OpenBSD)$(RESET)"; fi; \
	done; \
	if [ $$MISSING -ne 0 ]; then echo ""; echo "$(YELLOW)Required tool markdownlint-cli2 missing -- install it before 'make test'.$(RESET)"; exit 1; fi
	@echo "$(GREEN)Testing dependency check complete (browser/Rust tools optional)$(RESET)"

# Spell checking (mirrors a step of .github/workflows/checks.yml)
test-spelling:
	@echo "$(BLUE)=== Spell Check ===$(RESET)"
	@command -v typos >/dev/null 2>&1 || { echo "$(YELLOW)⊘ typos not installed -- skipping (no OpenBSD/BSD build)$(RESET)"; exit 0; }; \
	typos && echo "$(GREEN)✓ Spell check passed$(RESET)"

# Markdown linting (mirrors a step of .github/workflows/checks.yml)
test-markdown-lint:
	@echo "$(BLUE)=== Markdown Lint ===$(RESET)"
	markdownlint-cli2 README.md SCREENSHOTS.md
	@echo "$(GREEN)✓ Markdown lint passed$(RESET)"

# Vale documentation style (mirrors a step of .github/workflows/checks.yml)
test-vale:
	@echo "$(BLUE)=== Vale Documentation Style ===$(RESET)"
	@# Vale's exit code only reflects ERRORS; warnings (MinAlertLevel=warning in
	@# .vale.ini) are displayed but don't fail the build, so they can scroll past
	@# unnoticed. Capture the run and fail if the summary reports any warnings or
	@# errors -- no warning hides.
	@command -v vale >/dev/null 2>&1 || { echo "$(YELLOW)⊘ vale not installed -- skipping (no OpenBSD build)$(RESET)"; exit 0; }; \
	out=$$(vale docs 2>&1); echo "$$out"; \
		if echo "$$out" | grep -qE '[1-9][0-9]* (error|warning)'; then \
			echo "$(RED)✗ Vale reported warnings/errors (failing -- warnings are not allowed to hide)$(RESET)"; \
			exit 1; \
		fi; \
	echo "$(GREEN)✓ Vale style check passed$(RESET)"

# Accessibility testing (mirrors a step of .github/workflows/checks.yml)
#
# Self-healing on two fronts:
#   1. pa11y bundles puppeteer-core which needs a Chrome binary in
#      ~/.cache/puppeteer.  If absent, fetch it on the fly so a fresh
#      checkout works without a separate `make install-dev`.
#   2. A previous run that crashed mid-test can leave the http-server
#      backgrounded on port 8087.  Kill any squatter before starting,
#      and trap cleanup so this run never leaves a zombie either.
test-accessibility:
	@echo "$(BLUE)=== Accessibility Check ===$(RESET)"
	@if [ ! -x $(CI_TOOLS_BIN)/pa11y ] || [ ! -x $(CI_TOOLS_BIN)/http-server ]; then \
		echo "$(YELLOW)pa11y/http-server missing -- installing tools/ci (the versions CI uses)...$(RESET)"; \
		$(NPM) ci --ignore-scripts --no-audit --no-fund --prefix tools/ci; \
	fi; \
	if [ ! -d "$$HOME/.cache/puppeteer/chrome" ] || [ -z "$$(ls -A $$HOME/.cache/puppeteer/chrome 2>/dev/null)" ]; then \
		echo "$(YELLOW)puppeteer Chrome missing -- installing...$(RESET)"; \
		$(CI_TOOLS_BIN)/puppeteer browsers install chrome || { \
			case "$(PLATFORM)" in \
				linux|macos|windows) echo "$(RED)puppeteer could not install Chrome for pa11y$(RESET)"; exit 1 ;; \
				*) echo "$(YELLOW)⊘ no Chrome for pa11y on $(PLATFORM) -- skipping accessibility$(RESET)"; exit 0 ;; \
			esac; }; \
	fi; \
	PORT_HOLDER=$$(lsof -ti :8087 2>/dev/null); \
	if [ -n "$$PORT_HOLDER" ]; then \
		echo "$(YELLOW)Killing stale process on :8087 (pid $$PORT_HOLDER)$(RESET)"; \
		kill $$PORT_HOLDER 2>/dev/null; \
		sleep 1; \
	fi; \
	$(CI_TOOLS_BIN)/http-server . -p 8087 -s >/dev/null 2>&1 & \
	SERVER_PID=$$!; \
	trap "kill $$SERVER_PID 2>/dev/null || true" EXIT INT TERM; \
	sleep 2; \
	FAIL=0; \
	echo "$(YELLOW)Testing index.html...$(RESET)"; \
	$(CI_TOOLS_BIN)/pa11y --config .pa11yrc.json http://localhost:8087/index.html || FAIL=1; \
	echo "$(YELLOW)Testing docs/index.html...$(RESET)"; \
	$(CI_TOOLS_BIN)/pa11y --config .pa11yrc.json http://localhost:8087/docs/index.html || FAIL=1; \
	if [ -f "docs/api/index.html" ]; then \
		echo "$(YELLOW)Testing docs/api/index.html...$(RESET)"; \
		$(CI_TOOLS_BIN)/pa11y --config .pa11yrc.json http://localhost:8087/docs/api/index.html || FAIL=1; \
	fi; \
	if [ -f "docs/agent/index.html" ]; then \
		echo "$(YELLOW)Testing docs/agent/index.html...$(RESET)"; \
		$(CI_TOOLS_BIN)/pa11y --config .pa11yrc.json http://localhost:8087/docs/agent/index.html || FAIL=1; \
	fi; \
	if [ -f "docs/server/index.html" ]; then \
		echo "$(YELLOW)Testing docs/server/index.html...$(RESET)"; \
		$(CI_TOOLS_BIN)/pa11y --config .pa11yrc.json http://localhost:8087/docs/server/index.html || FAIL=1; \
	fi; \
	if [ $$FAIL -ne 0 ]; then echo "$(RED)Accessibility tests failed$(RESET)"; exit 1; fi; \
	echo "$(GREEN)✓ Accessibility tests passed$(RESET)"

# Link checking (mirrors .github/workflows/link-check.yml)
test-links:
	@echo "$(BLUE)=== Link Check ===$(RESET)"
	@command -v lychee >/dev/null 2>&1 || { echo "$(YELLOW)⊘ lychee not installed -- skipping (no OpenBSD/BSD build)$(RESET)"; exit 0; }; \
	ACCEPT=""; \
	if [ -z "$$GITHUB_TOKEN" ]; then \
		echo "$(YELLOW)⚠ GITHUB_TOKEN not set: GitHub throttles anonymous checks (429/503), so those two codes are tolerated here. CI uses a token and stays strict. For a strict local run: export GITHUB_TOKEN=<a token>$(RESET)"; \
		ACCEPT="--accept 100..=103,200..=299,429,503"; \
	fi; \
	lychee --verbose --no-progress --root-dir . --max-retries 3 --retry-wait-time 2 $$ACCEPT --exclude-path node_modules --exclude-path .git --exclude-path SignPath --exclude 'http://localhost:*' '**/*.md' '**/*.html' && echo "$(GREEN)✓ Link check passed$(RESET)"

# MITRE "Lucky 13" unforgivable vulnerabilities (Steve Christey, Black Hat
# 2007) -- this repository's share: XSS sinks and translation markup, remote
# script inclusion, world-writable files, weak crypto, predictable /tmp paths
# and credentials in the tree.  Mirrors a step of .github/workflows/checks.yml.
test-lucky13:
	@echo "$(BLUE)=== MITRE \"Lucky 13\" unforgivable vulnerabilities ===$(RESET)"
	@$(PYTHON) scripts/lucky13_check.py && echo "$(GREEN)✓ Lucky 13 checks passed$(RESET)"

# Run all tests (mirrors full CI/CD test suite).
# Front-loads check-test-deps so a missing tool fails with a clear install
# hint instead of an opaque "make: <tool>: No such file or directory".
test: check-test-deps test-spelling test-markdown-lint test-vale test-accessibility test-links test-lucky13 i18n-validate
	@echo ""
	@echo "$(GREEN)========================================$(RESET)"
	@echo "$(GREEN)  All tests passed$(RESET)"
	@echo "$(GREEN)========================================$(RESET)"

# Lightweight gate the shared pre-push hook runs (it invokes ``make lint`` in
# every repo with a ``lint:`` target).  Keeps the i18n checks -- key existence
# AND offline translation completeness -- out of the heavy ``test`` target so an
# untranslated string is caught before a push, with no translation service.
# File-length gate: no source file may exceed 1000 lines (scripts/ exempt).
# Keyed on code extensions only, so docs content (.html/.md/.json/.css) is
# inherently exempt -- only actual code (.py/.ts/.js) is subject to the limit.
# License-header gate: every source file carries our copyright notice and
# THIS repository's license (AGPL here; proprietary in Pro+, never crossed).
# The fix target adds missing headers and bumps a stale end year; a header
# naming the wrong license is reported for a person to correct.
lint-license-headers:
	@$(PYTHON) scripts/check_license_headers.py

lint-license-headers-fix:
	@$(PYTHON) scripts/check_license_headers.py --fix

lint-file-length:
	@echo "Checking file lengths (max 1000 lines; scripts/ + generated i18n exempt)..."
	@bad=$$(git ls-files '*.py' '*.pyx' '*.pxi' '*.ts' '*.tsx' '*.js' '*.jsx' \
		| grep -vE '(^|/)scripts/|-i18n\.ts$$' \
		| while read f; do \
			n=$$(wc -l < "$$f"); \
			if [ "$$n" -gt 1000 ]; then printf '  %6d  %s\n' "$$n" "$$f"; fi; \
		done); \
	if [ -n "$$bad" ]; then \
		echo "ERROR: source files exceed the 1000-line limit:"; \
		echo "$$bad"; \
		exit 1; \
	fi; \
	echo "[OK] all source files within 1000 lines"

# First-party Python subject to pylint/bandit: the i18n helper scripts, the
# screenshot seeders/keygen, the locale mirror scripts, and the standalone
# test-user helper.  The screenshots/.venv (third-party) is never linted; the
# .js seeders (real-screenshot.js etc.) are covered by eslint below, not here.
LINT_PY := add_test_user.py scripts/ screenshots/seed.py screenshots/seed_pro.py \
	screenshots/seed_ent.py screenshots/seed_ent_config.py \
	screenshots/seed_fleet.py screenshots/seed_assettags.py screenshots/seed_timesync.py screenshots/seed_hardware.py screenshots/seed_backups.py screenshots/seed_cloud_backup.py screenshots/seed_cloud_copy.py screenshots/seed_federation_backups.py screenshots/seed_backups_pro.py screenshots/seed_backups_ent.py screenshots/seed_advisor.py screenshots/seed_discovery.py screenshots/seed_malware.py screenshots/seed_airgap.py screenshots/seed_mt.py screenshots/seed_mt_tenant.py screenshots/seed_security.py screenshots/set_roles.py \
	screenshots/pro_keygen.py screenshots/fixture_agent.py screenshots/gen_seed_sql.py \
	assets/locales/

# The lint toolchain (pylint + bandit, pinned in requirements-dev.txt) lives in
# a dedicated .venv rather than the system Python: Debian/PEP-668 Pythons refuse
# ``pip install`` outright, so the sibling repos all run their linters from a
# venv and docs now does too.  bandit already excludes */.venv/* from scanning.
LINT_VENV := .venv
# Windows venvs put the interpreter in Scripts\, not bin/ -- with the POSIX path
# hardcoded, every $(LINT_PY_BIN)/python here missed a perfectly good venv, so
# the bootstrap re-ran `venv` over it (noisily failing to overwrite python.exe)
# and then died on "No such file or directory".
ifeq ($(OS),Windows_NT)
    LINT_PY_BIN := $(LINT_VENV)/Scripts
else
    LINT_PY_BIN := $(LINT_VENV)/bin
endif

# Ensure the lint venv exists and has pylint+bandit before the gating targets
# run, so ``make lint`` just works on a fresh checkout without a separate
# ``make install-dev`` -- matching the sibling repos' on-demand bootstrap.
# Installs from the hash-locked requirements-dev.lock.txt (compiled from
# requirements-dev.txt by `make locks`), exactly as the supply-chain workflow
# does, so a local venv and CI's hold the same files.
DEV_LOCK := requirements-dev.lock.txt
ensure-lint-tools:
	@$(LINT_PY_BIN)/python -c "import pylint, bandit" 2>/dev/null || { \
		echo "Bootstrapping lint venv (pylint, bandit) from $(DEV_LOCK)..."; \
		test -x $(LINT_PY_BIN)/python || $(PYTHON) -m venv $(LINT_VENV); \
		$(LINT_PY_BIN)/python -m pip install --quiet --require-hashes -r $(DEV_LOCK) \
			|| { echo "$(RED)lint venv bootstrap failed -- see $(DEV_LOCK) (make locks rebuilds it from requirements-dev.txt)$(RESET)"; exit 1; }; \
	}

# Recompiles every hash-locked requirements file and the CI tools' npm
# lockfile from their human-edited inputs.  Run it after editing an input, or
# when sysmanage / sysmanage-agent change their requirements.txt (the
# screenshot VM refuses a stale lock and names this target).  Every pin moves
# to the newest version the input allows, so review the diff.
#   requirements-dev.txt                 -> requirements-dev.lock.txt
#   scripts/requirements-deploy.in       -> scripts/requirements-deploy.txt
#   requirements-locktools.in            -> requirements-locktools.txt (uv itself)
#   $(SYSMANAGE_SRC)/requirements.txt    -> screenshots/provision/requirements-server.lock.txt
#   $(SYSMANAGE_AGENT_SRC)/requirements.txt (+ constraints-test.txt)
#                                        -> screenshots/provision/requirements-agent.lock.txt
#   tools/ci/package.json                -> tools/ci/package-lock.json
# Universal locks (every platform, Python 3.11+), so one file serves CI,
# every developer OS and the screenshot VM.  Linux/macOS/BSD only.
SYSMANAGE_SRC ?= ../sysmanage
SYSMANAGE_AGENT_SRC ?= ../sysmanage-agent
LOCKS_VENV := .venv-locks
LOCKS_UV := $(LOCKS_VENV)/bin/uv pip compile --quiet --universal --generate-hashes \
	--python-version 3.11 --custom-compile-command "make locks"
SERVER_LOCK := screenshots/provision/requirements-server.lock.txt
AGENT_LOCK := screenshots/provision/requirements-agent.lock.txt
# "# input-sha256: <SHA-256 of the named files, concatenated>" -- the same
# digest provision.sh computes with sha256sum (Python here: no sha256sum on
# OpenBSD).
LOCKS_INPUT_SHA := $(LOCKS_VENV)/bin/python -c "import hashlib, sys; print('\# input-sha256: ' + hashlib.sha256(b''.join(open(f, 'rb').read() for f in sys.argv[1:])).hexdigest())"

$(LOCKS_VENV)/.installed: requirements-locktools.txt
	@test -x $(LOCKS_VENV)/bin/python || $(PYTHON) -m venv $(LOCKS_VENV)
	@$(LOCKS_VENV)/bin/python -m pip install --quiet --require-hashes -r requirements-locktools.txt
	@touch $@

locks: $(LOCKS_VENV)/.installed
	@test -f $(SYSMANAGE_SRC)/requirements.txt || { echo "$(RED)No $(SYSMANAGE_SRC)/requirements.txt. Check out sysmanage beside this repository, or run: make locks SYSMANAGE_SRC=<path>$(RESET)"; exit 1; }
	@test -f $(SYSMANAGE_AGENT_SRC)/requirements.txt || { echo "$(RED)No $(SYSMANAGE_AGENT_SRC)/requirements.txt. Check out sysmanage-agent beside this repository, or run: make locks SYSMANAGE_AGENT_SRC=<path>$(RESET)"; exit 1; }
	$(LOCKS_UV) requirements-locktools.in -o requirements-locktools.txt
	$(LOCKS_UV) requirements-dev.txt -o $(DEV_LOCK)
	$(LOCKS_UV) scripts/requirements-deploy.in -o scripts/requirements-deploy.txt
	$(LOCKS_UV) $(SYSMANAGE_SRC)/requirements.txt -o $(SERVER_LOCK)
	@# The VM compares this line with the requirements.txt it was given.
	@$(LOCKS_INPUT_SHA) $(SYSMANAGE_SRC)/requirements.txt >> $(SERVER_LOCK)
	$(LOCKS_UV) $(SYSMANAGE_AGENT_SRC)/requirements.txt -c $(SYSMANAGE_AGENT_SRC)/constraints-test.txt -o $(AGENT_LOCK)
	@$(LOCKS_INPUT_SHA) $(SYSMANAGE_AGENT_SRC)/requirements.txt $(SYSMANAGE_AGENT_SRC)/constraints-test.txt >> $(AGENT_LOCK)
	$(NPM) install --package-lock-only --ignore-scripts --no-audit --no-fund --prefix tools/ci
	@echo "$(GREEN)Locks rebuilt.  Review the diff before committing.$(RESET)"
.PHONY: locks

# Python lint -- pylint against the first-party utility code, using .pylintrc
# (baseline consistent with the sibling sysmanage repos: cosmetic/complexity
# rules off, real-bug rules like used-before-assignment kept on).  Gates.
lint-python: ensure-lint-tools
	@echo "=== pylint (first-party Python) ==="
	@$(LINT_PY_BIN)/python -m pylint --rcfile=.pylintrc $(LINT_PY)
	@echo "[OK] pylint passed"

# Python security -- bandit over the same first-party Python, gating on
# Medium+High (Low findings, e.g. the trusted-LAN urllib seeder calls, are
# informational).  Skips B101/B404/B608 to match the sibling sysmanage-agent
# baseline (assert / import-subprocess / generated-SQL-from-trusted-fixtures
# false positives); the .venv is excluded.  Gates.  The skips and their reasons
# live in .bandit, read here (ROADMAP 28.31: the file was never passed).
lint-security: ensure-lint-tools
	@echo "=== bandit (first-party Python, Medium+High) ==="
	@$(LINT_PY_BIN)/python -m bandit --ini .bandit -r $(LINT_PY) -x '*/.venv/*,*/node_modules/*' \
		--severity-level medium -f screen
	@echo "[OK] bandit passed"

# Ensure the local eslint devDependency exists before lint-js, mirroring what
# ensure-lint-tools does for pylint/bandit -- lint-js used to have no such
# prerequisite, and the consequences on a box that never ran `install-dev` were
# ugly: `npx eslint` silently DOWNLOADS the newest eslint (10.x), which cannot
# read this repo's eslint@9 flat config, so the real error surfaced as the
# baffling "Cannot find module '@eslint/js'".  Worse, npx prompts "Ok to
# proceed? (y)" for that download, which would hang the pre-push hook or CI.
# Plain `npm install` (not `--save-dev <pkg>@range`) so package.json/lock are
# honored rather than rewritten.
# --ignore-scripts keeps this safe on the BSDs: a plain `npm install` would also
# fire playwright's postinstall browser download, which has no BSD support and
# would fail the lint gate for a reason that has nothing to do with linting.
# eslint itself has no install scripts.
ensure-js-lint-tools:
	@test -x node_modules/.bin/eslint || { \
		echo "$(YELLOW)eslint devDependency missing -- installing...$(RESET)"; \
		$(NPM) install --ignore-scripts || true; \
	}
	@test -x node_modules/.bin/eslint || { \
		echo "$(RED)eslint is not installed -- run 'make install-dev' (gmake on the BSDs).$(RESET)"; \
		exit 1; \
	}

# JS lint -- eslint (flat config, recommended rules + max-lines: 1000) over the
# first-party browser bundle and the Node screenshot scripts.  Gates.
# Invokes the pinned local binary directly, never npx: npx would fall back to
# downloading a different major version instead of failing loudly.
lint-js: ensure-js-lint-tools
	@echo "=== eslint (first-party JS/MJS) ==="
	@./node_modules/.bin/eslint assets/js/*.js real-screenshot.js screenshot-generator.js screenshots/capture.mjs screenshots/capture-diagnose.mjs scripts/*.mjs
	@echo "[OK] eslint passed"

ensure-css-lint-tools:
	@test -x node_modules/.bin/stylelint || { \
		echo "$(YELLOW)stylelint devDependency missing -- installing...$(RESET)"; \
		$(NPM) install --ignore-scripts || true; \
	}
	@test -x node_modules/.bin/stylelint || { \
		echo "$(RED)stylelint is not installed -- run 'make install-dev' (gmake on the BSDs).$(RESET)"; \
		exit 1; \
	}

lint-css: ensure-css-lint-tools
	@echo "=== CSS Linting (stylelint) ==="
	@./node_modules/.bin/stylelint "assets/css/**/*.css"
	@echo "[OK] CSS linting completed"

lint-css-fix: ensure-css-lint-tools
	@echo "=== CSS Auto-fix (stylelint --fix) ==="
	@./node_modules/.bin/stylelint "assets/css/**/*.css" --fix
	@echo "[OK] CSS auto-fix completed"

lint: lint-file-length lint-license-headers lint-python lint-security lint-js lint-css matrix-check downloads-check check-install-docs i18n-validate i18n-strict i18n-verify i18n-markup i18n-code i18n-html-sync translate-check no-phases docs-version lint-hidden-chars lint-opaque-content lint-malware-self-match lint-harden-runner lint-backdoor lint-semgrep-packs lint-security-matrix
	@echo "[OK] docs lint (python + security + js + i18n) passed"

# The docs home names the release it describes; it said 3.12 long after 3.15
# shipped (2026-11-23).  Fails unless it (and every locale's copy) is the
# release release-notes.html marks "(current)".
# With the network it also checks they name the X.Y that actually shipped
# (scripts/current_release.py); a service that does not answer only warns.
docs-version:
	@python3 scripts/check_docs_version.py
.PHONY: docs-version

# Brings the source up to the shipped release, as the deploy does to the
# published copy: DOCS_VERSION, the docs home sentence in every language and
# the release-notes (current) marker, then records the moved translations.
# VERSION=X.Y sets another release.
docs-version-sync: $(VENV_ACTIVATE)
	@$(PYTHON) scripts/docs_version_sync.py --stamp $(if $(VERSION),--version $(VERSION),)
.PHONY: docs-version-sync

# Unit tests for the scripts/ tools (tests/): the release resolver, the
# Download page's walk-back, state and lag alerts, the issue sync and the
# docs version sync.  Offline: every service is faked.
test-scripts: ensure-lint-tools
	@$(LINT_PY_BIN)/python -c "import pytest" 2>/dev/null || \
		$(LINT_PY_BIN)/python -m pip install --quiet --require-hashes -r $(DEV_LOCK)
	@$(LINT_PY_BIN)/python -m pytest -q tests
.PHONY: test-scripts

# Structure gate. i18n-validate asks "is the key there?", translate-check asks
# "is it non-[TODO]?", i18n-strict asks "is it English or stale?" -- none of them
# looks at the MARKUP, so a translation that dropped its <code>/<strong> tags
# passes all three and renders wrongly only for readers of that language.
# Ships with a baseline of the 660 pre-existing cases (2026-08-14) and fails on
# new ones; the baseline is a ratchet that may only shrink.
i18n-markup:
	@echo "=== i18n markup (tags preserved from English) ==="
	@python3 scripts/i18n_check_markup.py
	@echo "[OK] i18n markup gate passed"

# i18n-markup counts tags; this one reads inside them. A translated <code>
# (a command, route or permission name) renders fine and is wrong -- 1,765
# values across 13 locales on 2026-09-24. Also fails on en/em dashes.
i18n-code:
	@echo "=== i18n code (English <code> text kept verbatim) ==="
	@$(PYTHON) scripts/i18n_check_code.py
	@echo "[OK] i18n code gate passed"

# Phases are an internal planning term (Bryan, 2026-11-05): no published page,
# and no locale value a page shows, may cite "Phase 34" or "ROADMAP 27.3".
# 67 strings on 22 pages did when this landed (2026-11-09).
no-phases:
	@echo "=== no ROADMAP phase numbers in the published pages ==="
	@$(PYTHON) scripts/check_no_phases.py
	@echo "[OK] no-phases gate passed"

# Source gate. The runtime renders every data-i18n element from en.json, for
# English readers too, so English edited only in the HTML never reaches anyone
# -- and i18n-validate / i18n-strict never read the page to notice. 281 values
# on 40 pages had drifted when this landed (2026-09-23), the roadmap among
# them. Fails on any page whose English words differ from its en.json value.
i18n-html-sync:
	@echo "=== i18n html sync (page English == en.json) ==="
	@$(PYTHON) scripts/i18n_check_html_sync.py
	@echo "[OK] i18n html sync gate passed"

# Editions and platform tables: one source, data/capabilities.yaml, written
# into every page that shows them (between <!-- matrix:NAME:start/end -->).
# matrix-check (in lint) fails when a page no longer matches the data.
matrix: $(VENV_ACTIVATE)
	@$(PYTHON) scripts/build_matrix.py

matrix-check: $(VENV_ACTIVATE)
	@$(PYTHON) scripts/build_matrix.py --check

# The command tables of docs/security/agent-capabilities.html come from the
# code: copy the agent's command policy classes and sysmanage's command
# inventory into data/command-policy.yaml (needs both repositories beside this
# one), then `make matrix`.  matrix-check fails when the copy is stale.
agentcap-sync: $(VENV_ACTIVATE)
	@$(PYTHON) scripts/build_agentcap.py --sync --check-source
.PHONY: matrix matrix-check agentcap-sync

# The Download page (download/index.html) from data/downloads.yaml: every link
# checked against the current server and agent releases before it goes on the
# page, falling back to the newest earlier release that answers.  It reads
# the live site's download/state.json so a silent service keeps its rows.  The
# deploy job runs it on every push to main, on each release's dispatch and
# hourly; `downloads-check` is the offline half that make lint runs.
downloads: $(VENV_ACTIVATE)
	@$(PYTHON) scripts/build_downloads.py

downloads-check: $(VENV_ACTIVATE)
	@$(PYTHON) scripts/build_downloads.py --check
.PHONY: downloads downloads-check

# Installation instructions that cannot work or are unsafe (curl | bash,
# trusted=yes, gpgcheck=0, images that do not exist, wrong ports) fail lint.
# ONLINE=1 also fetches every repo.sysmanage.org file the pages name.
check-install-docs: $(VENV_ACTIVATE)
	@$(PYTHON) scripts/check_install_docs.py $(if $(ONLINE),--online,)
.PHONY: check-install-docs

# Documentation search index (assets/search/<lang>.json).  Built at deploy
# time by deploy.yml and never committed; run this to try search locally.
search-index: $(VENV_ACTIVATE)
	@$(PYTHON) scripts/build_search_index.py
.PHONY: search-index

# Whitepapers as PDF (whitepapers/pdf/<paper>-<lang>.pdf), printed from the
# rendered pages in all 14 languages by Playwright's Chromium -- the same
# browser the screenshots use (make install-browsers).  Built at deploy time
# by deploy.yml and never committed; run this to check the PDFs locally.
# LANGS=en,de limits it to some languages.
whitepaper-pdfs:
	@node scripts/build_whitepaper_pdfs.mjs $(if $(LANGS),--lang $(LANGS),)
.PHONY: whitepaper-pdfs

# The fix for an html-sync failure after rewording a page: carries the page's
# English into en.json and marks the 13 translations [TODO] for `make
# translate` (keys whose words did not change keep their translations).
# PAGES="docs/x.html ..." limits it to those pages; default is every page.
i18n-resync:
	@$(PYTHON) scripts/i18n_resync.py $(PAGES)
.PHONY: i18n-resync

# i18n: collect data-i18n="..." attributes from every .html and verify
# every key exists in every locale .json within budget.  Run
# ``make i18n-seed`` to populate gaps with [TODO]-prefixed placeholders.
# Strict gate: a translation byte-identical to its English source, or stale
# because the English was edited after it was translated.  Neither is visible
# to i18n-validate (key present) or translate-check (not [TODO]).  Staleness is
# tracked by a sha256 sidecar of the English, since a docs key is stable while
# its prose is edited constantly.  Escape hatch: i18n-allow.txt -- the SAME
# file the translation pipeline reads (merged 2026-08-05), so one list, one
# meaning: whole-value match.
# Translation verifier (scripts/i18n_verify.py).  i18n-strict and its siblings
# each catch one KIND of bad translation found in the past; this one asks the
# opposite question -- has every translated value been PROVEN good?  It fails
# on any value that is not in the ledger (.i18n-verified) for its exact
# English + translation, or that fails the deterministic checks
# (scripts/i18n_quality.py: English left in, list literals, pipeline markers,
# broken placeholders).  i18n-verify-run fills the ledger and needs the GPU
# translation service; `make translate` runs it on what it writes.
i18n-verify:
	@echo "=== i18n verify (every translation proven, not merely defect-free) ==="
	@python3 scripts/i18n_verify.py

i18n-verify-run:
	@python3 scripts/i18n_verify.py --service "$(SERVICE)"

i18n-strict:
	@echo "=== i18n strict (English-identical + stale) ==="
	@python3 scripts/i18n_strict.py
	@echo "[OK] i18n strict gate passed"

i18n-validate:
	@echo "=== i18n validation ==="
	@$(PYTHON) scripts/i18n_validate.py --validate
	@echo "[OK] i18n validation completed"

i18n-seed:
	@echo "=== i18n seeding ==="
	@$(PYTHON) scripts/i18n_validate.py --seed
	@echo "[OK] i18n seed completed"

i18n-extract:
	@$(PYTHON) scripts/i18n_validate.py --extract

# i18n translation backfill via the GPU translation service (lives in the
# sysmanage repo at scripts/translation-service/).  Idempotent: only the
# untranslated [TODO] strings are sent, so re-run any time to fill new gaps.
# Point at your running service with either:
#   export TRANSLATION_SERVICE_URL=http://beast:8765
#   or:  make translate SERVICE=http://beast:8765
SERVICE ?= $(or $(TRANSLATION_SERVICE_URL),http://localhost:8765)

# CLIENT_BATCH caps how many strings go in ONE HTTP request (script default
# 100).  A whole language in a single request means one long silent POST while
# the GPU works; anything that drops an idle TCP flow -- or a genuinely slow
# target like zh_CN over long paragraphs -- loses the entire language's work.
# Lower it (CLIENT_BATCH=8) when a language keeps stalling.
CLIENT_BATCH ?=

translate:
	@$(PYTHON) scripts/translate_i18n.py --service "$(SERVICE)" --fail-on-gaps \
		$(if $(CLIENT_BATCH),--client-batch $(CLIENT_BATCH),)
	@$(MAKE) --no-print-directory i18n-verify-run SERVICE="$(SERVICE)"

translate-dry:
	@$(PYTHON) scripts/translate_i18n.py --dry-run

# Offline completeness GATE -- no service, no writes, no network.  Fails loudly
# (non-zero) if any locale string is still untranslated.  Safe for CI / release.
translate-check:
	@$(PYTHON) scripts/translate_i18n.py --check

# ============================================================================
# Packaging target - build .deb for self-hosted sysmanage.org
# ============================================================================

# One command to FIX a failing i18n gate, in the order that actually works.
# The check side is already composed by `make lint`; this is the other half,
# and the ordering used to live only in someone's head.  --requeue is the step
# that was missing from every written instruction: `make translate` only acts
# on "[TODO] " values, so a STALE or English-identical value has to be re-marked
# BEFORE translating or the run has nothing to do and the gate stays red.
# Source hashes are recorded by the translate run itself, so there is no
# separate baseline step (see scripts/i18n_hashes.py).
i18n-fix:
	@echo "=== i18n fix: seed -> requeue -> translate -> verify ==="
	@$(MAKE) --no-print-directory i18n-seed
	@$(PYTHON) scripts/i18n_strict.py --requeue
	@$(MAKE) --no-print-directory translate SERVICE=$(SERVICE)
	@$(MAKE) --no-print-directory i18n-strict
	@echo "[OK] i18n gate green"

# Burn down the markup baseline: requeue the broken values, refill them from
# the translation service, drop what is now clean, then re-verify.  NOT part of
# `make lint` on purpose -- it needs the GPU service (so it cannot run in CI),
# it REWRITES translations, and model output varies run to run.  Detection is
# automatic; fixing is a deliberate act.
i18n-markup-fix:
	@echo "=== i18n markup fix: requeue -> translate -> prune -> verify ==="
	@$(PYTHON) scripts/i18n_check_markup.py --requeue
	@$(MAKE) --no-print-directory translate SERVICE=$(SERVICE)
	@$(PYTHON) scripts/i18n_check_markup.py --prune
	@$(MAKE) --no-print-directory i18n-markup
	@echo "[OK] i18n markup gate green"

# One command to cut a release, in the ONLY order that works: bump any version
# markers, COMMIT, then TAG that commit, then push.  Cutting the tag first
# leaves it on the commit BEFORE the work, and CI faithfully rebuilds that
# older tree -- which is exactly how three installer jobs shipped broken.
# This repo has no version markers, so it is effectively "tag and push", but it
# is the same command and the same guards as the other repos.
#
#   make release VERSION=3.5.1.26
#   make release VERSION=3.5.1.26 MSG='...'
#   make release VERSION=3.5.1.26 DRY_RUN=1     # run every guard, change nothing
#
# Lives in scripts/release.py so it behaves identically on Windows, where make
# drives cmd.exe and test/grep/sed do not exist.
release:
	@$(PYTHON) scripts/release.py $(if $(VERSION),--version "$(VERSION)") $(if $(MSG),--message "$(MSG)") $(if $(DRY_RUN),--dry-run) $(if $(ALLOW_UNTRACKED),--allow-untracked) $(if $(ALLOW_DIRTY),--allow-dirty) $(if $(YES),--yes) $(if $(SKIP_LINT),--skip-lint)

# make release without `make lint`, and past git's pre-commit and pre-push
# hooks (as restate's force-release).  The same guards and confirmation, but
# here nothing else checks the site: deploy.yml publishes main as pushed.
#   make force-release                      next version (last part + 1)
#   make force-release VERSION=3.5.1.26     an explicit version
force-release:
	@$(PYTHON) scripts/release.py --force $(if $(VERSION),--version "$(VERSION)") $(if $(MSG),--message "$(MSG)") $(if $(DRY_RUN),--dry-run) $(if $(ALLOW_UNTRACKED),--allow-untracked) $(if $(ALLOW_DIRTY),--allow-dirty) $(if $(YES),--yes)

# ---------------------------------------------------------------------------
# Supply-chain and backdoor defenses (ROADMAP 28.28).  The targets live in
# supply-chain.mk, which is identical in all four repositories (synced from
# sysmanage); these are the per-repository settings it reads.  This repo had
# no semgrep run before; the backdoor rules bring one, in its own venv.
# ---------------------------------------------------------------------------
SUPPLY_PY := $(PYTHON)
SUPPLY_SEMGREP_VENV := .venv-semgrep
ifeq ($(OS),Windows_NT)
SUPPLY_SEMGREP := semgrep
SUPPLY_SEMGREP_DEP :=
else
SUPPLY_SEMGREP := $(SUPPLY_SEMGREP_VENV)/bin/semgrep
SUPPLY_SEMGREP_DEP := $(SUPPLY_SEMGREP_VENV)/.installed
$(SUPPLY_SEMGREP_VENV)/.installed: requirements-semgrep.txt requirements-lock-pip.txt
	@echo "Creating the semgrep tool venv ($(SUPPLY_SEMGREP_VENV))..."
	@$(PYTHON) -m venv $(SUPPLY_SEMGREP_VENV)
	@$(SUPPLY_SEMGREP_VENV)/bin/pip install --quiet --require-hashes -r requirements-lock-pip.txt
	@$(SUPPLY_SEMGREP_VENV)/bin/pip install --quiet -r requirements-semgrep.txt \
		|| echo "Note: semgrep is not available on this platform; lint-backdoor will skip"
	@touch $@
endif
# The Semgrep registry packs (ROADMAP 28.31 fix wave 2), gating, over the
# paths in .semgrep/scan-paths.txt (assets/js and scripts): the same script,
# pack list and pin as the other three repositories; CI runs it in
# supply-chain.yml.  A false positive gets `# nosemgrep: <rule> -- <why>` (or
# `// nosemgrep: ...` in JavaScript) on the finding line or the line above.
.PHONY: lint-semgrep-packs
lint-semgrep-packs: $(SUPPLY_SEMGREP_DEP)
	@$(SUPPLY_PY) scripts/run_semgrep_packs.py --semgrep $(SUPPLY_SEMGREP)

SUPPLY_DEPTRY_ARGS := scripts --config deptry.toml --requirements-files requirements-dev.txt
SUPPLY_VULTURE_ARGS := scripts screenshots --min-confidence 80 --exclude "*/.venv/*,*/node_modules/*"
SUPPLY_MYPY_ARGS :=
# Already at zero (2026-12-14; osv and deptry 2026-12-25, deptry's exceptions in
# deptry.toml): a new finding fails.
SUPPLY_GATING := vulture osv deptry
include supply-chain.mk
