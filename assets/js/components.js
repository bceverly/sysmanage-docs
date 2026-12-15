// Copyright (c) 2024-2026 Bryan Everly
// Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
// See the LICENSE file in the project root for the full terms.

// SysManage Documentation Site - Reusable Components
// This file contains HTML components that are dynamically injected into pages

// The release these documentation pages describe (shown on every docs page).
// Checked by scripts/check_docs_version.py: must be the release that
// docs/release-notes.html marks "(current)", the same as the docs home.
const DOCS_VERSION = '3.16';

class Components {
    constructor() {
        this.siteRoot = this.detectSiteRoot();
    }

    /**
     * Detect the site root based on current path
     * Returns the path prefix needed to reach the site root (e.g., '../', '../../', or '/')
     */
    detectSiteRoot() {
        const path = window.location.pathname;

        // If we're on GitHub Pages, use absolute paths from the repo root
        if (path.includes('/sysmanage-docs/')) {
            return '/sysmanage-docs/';
        }

        // For local development or custom domain, use root
        return '/';
    }

    /**
     * Get header/navbar component with absolute paths
     */
    getHeader(activeLink = 'documentation') {
        const root = this.siteRoot;

        return `
    <header class="site-header">
        <nav class="navbar">
            <div class="container">
                <div class="nav-brand">
                    <a href="${root}">
                        <img src="${root}assets/images/sysmanage-logo.svg" alt="SysManage" class="logo">
                    </a>
                </div>
                <button class="nav-toggle" type="button" aria-label="Toggle navigation menu" aria-controls="primary-nav" aria-expanded="false">&#9776;</button>
                <div class="nav-menu" id="primary-nav">
                    <a href="${root}platform/" class="nav-link${activeLink === 'platform' ? ' active' : ''}" data-i18n="nav.platform">Platform</a>
                    <a href="${root}solutions/" class="nav-link${activeLink === 'solutions' ? ' active' : ''}" data-i18n="nav.solutions">Solutions</a>
                    <a href="${root}pricing/" class="nav-link${activeLink === 'pricing' ? ' active' : ''}" data-i18n="nav.pricing">Pricing</a>
                    <a href="${root}docs/" class="nav-link${activeLink === 'documentation' ? ' active' : ''}" data-i18n="nav.documentation">Documentation</a>
                    <a href="${root}whitepapers/" class="nav-link${activeLink === 'whitepapers' ? ' active' : ''}" data-i18n="nav.whitepapers">Whitepapers</a>
                    <a href="${root}download/" class="nav-link${activeLink === 'download' ? ' active' : ''}" data-i18n="nav.download">Download</a>
                    <a href="${root}roadmap/" class="nav-link${activeLink === 'roadmap' ? ' active' : ''}" data-i18n="nav.roadmap">Roadmap</a>
                    <a href="https://github.com/bceverly/sysmanage" class="nav-link" target="_blank" rel="noopener" data-i18n="nav.github">GitHub</a>
                    <a href="${root}evaluate/" class="nav-link nav-cta${activeLink === 'evaluate' ? ' active' : ''}" data-i18n="nav.evaluate">Evaluate</a>
                </div>
            </div>
        </nav>
    </header>`;
    }

    /**
     * Get footer component with absolute paths
     */
    getFooter() {
        const root = this.siteRoot;

        return `
    <footer class="site-footer">
        <div class="container">
            <div class="footer-content">
                <div class="footer-section">
                    <h3>SysManage</h3>
                    <p data-i18n="footer.description" data-i18n-html>Modern system management platform for comprehensive infrastructure monitoring and automation.</p>
                </div>
                <div class="footer-section">
                    <h3 data-i18n="footer.documentation" data-i18n-html>Documentation</h3>
                    <ul>
                        <li><a href="${root}docs/server/" data-i18n="footer.server_docs" data-i18n-html>Server Docs</a></li>
                        <li><a href="${root}docs/agent/" data-i18n="footer.agent_docs" data-i18n-html>Agent Docs</a></li>
                        <li><a href="${root}docs/api/" data-i18n="footer.api_reference" data-i18n-html>API Reference</a></li>
                        <li><a href="${root}docs/security/" data-i18n="footer.security" data-i18n-html>Security</a></li>
                        <li><a href="${root}docs/getting-started/supported-platforms.html" data-i18n="footer.platforms">Supported Platforms</a></li>
                        <li><a href="${root}config-builder.html" data-i18n="footer.config_builder">Configuration Builder</a></li>
                    </ul>
                </div>
                <div class="footer-section">
                    <h3 data-i18n="footer.company" data-i18n-html>Company</h3>
                    <ul>
                        <li><a href="${root}platform/" data-i18n="footer.platform">Platform</a></li>
                        <li><a href="${root}solutions/" data-i18n="footer.solutions" data-i18n-html>Solutions</a></li>
                        <li><a href="${root}whitepapers/" data-i18n="footer.whitepapers">Whitepapers</a></li>
                        <li><a href="${root}pricing/" data-i18n="footer.pricing">Editions and pricing</a></li>
                        <li><a href="${root}evaluate/" data-i18n="footer.evaluate">Evaluate</a></li>
                        <li><a href="${root}download/" data-i18n="footer.download">Download</a></li>
                        <li><a href="${root}about/" data-i18n="footer.about" data-i18n-html>About &amp; Founder</a></li>
                        <li><a href="${root}air-gapped/" data-i18n="footer.airgap" data-i18n-html>Air-Gapped</a></li>
                        <li><a href="${root}contact/" data-i18n="footer.contact" data-i18n-html>Contact</a></li>
                    </ul>
                </div>
                <div class="footer-section">
                    <h3 data-i18n="footer.community" data-i18n-html>Community</h3>
                    <ul>
                        <li><a href="https://github.com/bceverly/sysmanage" target="_blank" data-i18n="footer.server_github_repo">Server GitHub Repository</a></li>
                        <li><a href="https://github.com/bceverly/sysmanage-agent" target="_blank" data-i18n="footer.agent_github_repo">Agent GitHub Repository</a></li>
                        <li><a href="https://github.com/bceverly/sysmanage/issues" target="_blank" data-i18n="footer.issue_tracker" data-i18n-html>Issue Tracker</a></li>
                        <li><a href="https://github.com/bceverly/sysmanage/issues" target="_blank" data-i18n="footer.discussions" data-i18n-html>Discussions</a></li>
                    </ul>
                </div>
                <div class="footer-section">
                    <h3 data-i18n="footer.license" data-i18n-html>License</h3>
                    <p data-i18n="footer.licensed_under" data-i18n-html>Licensed under AGPLv3</p>
                    <p><a href="https://github.com/bceverly/sysmanage/blob/main/LICENSE" target="_blank" data-i18n="footer.view_license" data-i18n-html>View License</a></p>
                </div>
            </div>
            <div class="footer-bottom">
                <p data-i18n="footer.copyright">&copy; 2024-2026 SysManage. All rights reserved.</p>
                <p class="footer-translation-note" data-i18n="footer.translation_disclosure" data-i18n-html>Translations into languages other than English are machine-generated and have not been reviewed by a native speaker. Corrections are welcome &mdash; see <a href="https://github.com/bceverly/sysmanage/blob/main/CONTRIBUTING.md" target="_blank">CONTRIBUTING.md</a>.</p>
            </div>
        </div>
    </footer>`;
    }

    /**
     * Inject header into the page
     * Should be called before <main> or at the start of <body>
     */
    injectHeader(activeLink = 'documentation') {
        const body = document.body;
        const headerHTML = this.getHeader(activeLink);

        // Insert header as first child of body
        const tempDiv = document.createElement('div');
        tempDiv.innerHTML = headerHTML;
        const header = tempDiv.firstElementChild;

        body.insertBefore(header, body.firstChild);
    }

    /**
     * Inject footer into the page
     * Should be called at the end of <body>
     */
    injectFooter() {
        const body = document.body;
        const footerHTML = this.getFooter();

        // Insert footer at the end of body
        const tempDiv = document.createElement('div');
        tempDiv.innerHTML = footerHTML;
        const footer = tempDiv.firstElementChild;

        body.appendChild(footer);
    }

    /**
     * Auto-inject components based on page markers
     *
     * Usage in HTML:
     * Add data-auto-header="active-link-name" to <body> tag to auto-inject header
     * Add data-auto-footer to <body> tag to auto-inject footer
     */
    autoInject() {
        const body = document.body;

        // Auto-inject header if requested
        if (body.hasAttribute('data-auto-header')) {
            const activeLink = body.getAttribute('data-auto-header') || 'documentation';
            this.injectHeader(activeLink);
        }

        // Auto-inject footer if requested
        if (body.hasAttribute('data-auto-footer')) {
            this.injectFooter();
        }

        // Every documentation page says which release it describes, so a
        // reader cannot apply instructions to the wrong version.
        if (body.getAttribute('data-auto-header') === 'documentation') {
            this.injectVersionTag();
        }
    }

    /**
     * Insert "These pages describe SysManage X.Y" under the breadcrumb (or at
     * the top of the docs header).  The version lives in DOCS_VERSION below;
     * change it with each feature release.
     */
    injectVersionTag() {
        const anchor = document.querySelector('.docs-breadcrumb') || document.querySelector('.docs-header');
        // The docs home says it in a sentence of its own (.docs-version), so
        // the tag would show the version twice there.
        if (!anchor || document.querySelector('.docs-version-tag') || document.querySelector('.docs-version')) {
            return;
        }
        const tag = document.createElement('p');
        tag.className = 'docs-version-tag';
        // Built from elements, not an HTML string: nothing here is parsed.
        const label = document.createElement('span');
        label.setAttribute('data-i18n', 'docs.version_tag');
        label.textContent = 'Describes SysManage';
        const version = document.createElement('strong');
        version.textContent = DOCS_VERSION;
        const notes = document.createElement('a');
        notes.href = `${this.siteRoot}docs/release-notes.html`;
        notes.setAttribute('data-i18n', 'docs.version_tag_notes');
        notes.textContent = 'Release notes';
        tag.append(label, ' ', version, ' \u00b7 ', notes);
        anchor.insertAdjacentElement(anchor.classList.contains('docs-breadcrumb') ? 'afterend' : 'afterbegin', tag);
    }
}

// Initialize components system when DOM is ready
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
        window.components = new Components();
        window.components.autoInject();
    });
} else {
    window.components = new Components();
    window.components.autoInject();
}

// Export for use in other scripts
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Components;
}
