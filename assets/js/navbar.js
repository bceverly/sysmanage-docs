// Copyright (c) 2024-2026 Bryan Everly
// Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
// See the LICENSE file in the project root for the full terms.

// SysManage Documentation Site - Shared Navigation Component
// This script dynamically loads a common navigation bar across all documentation pages

(function() {
    'use strict';

    // Configuration for navigation structure
    const navConfig = {
        brand: {
            logoSrc: '/assets/images/sysmanage-logo.svg',
            logoAlt: 'SysManage',
            homeLink: '/'
        },
        links: [
            {
                href: '/platform/',
                text: 'Platform',
                i18n: 'nav.platform',
                activePattern: /\/(platform|cross-platform-management|bsd-management|air-gapped)\//
            },
            {
                href: '/solutions/',
                text: 'Solutions',
                i18n: 'nav.solutions',
                activePattern: /\/solutions\//
            },
            {
                href: '/pricing/',
                text: 'Pricing',
                i18n: 'nav.pricing',
                activePattern: /\/pricing\//
            },
            {
                href: '/docs/',
                text: 'Documentation',
                i18n: 'nav.documentation',
                activePattern: /\/docs\//
            },
            {
                href: '/whitepapers/',
                text: 'Whitepapers',
                i18n: 'nav.whitepapers',
                activePattern: /\/whitepapers\//
            },
            {
                href: '/download/',
                text: 'Download',
                i18n: 'nav.download',
                activePattern: /\/download\//
            },
            {
                href: '/roadmap/',
                text: 'Roadmap',
                i18n: 'nav.roadmap',
                activePattern: /\/roadmap\//
            },
            {
                href: 'https://github.com/bceverly/sysmanage',
                text: 'GitHub',
                i18n: 'nav.github',
                external: true
            },
            {
                href: '/evaluate/',
                text: 'Evaluate',
                i18n: 'nav.evaluate',
                cta: true,
                activePattern: /\/evaluate\//
            }
        ]
    };

    // Calculate the relative path based on current document location
    function getRelativePath() {
        const path = window.location.pathname;
        const depth = (path.match(/\//g) || []).length - 1;

        // Root level
        if (depth <= 1) return '';

        // Build relative path (../ for each level deep)
        return '../'.repeat(depth - 1);
    }

    // Adjust paths based on current page depth
    function adjustPath(originalPath) {
        // Don't adjust absolute URLs
        if (originalPath.startsWith('http')) {
            return originalPath;
        }

        const relativePath = getRelativePath();

        // Handle anchor links - if we're in docs, point back to homepage for anchors
        if (originalPath.startsWith('#')) {
            if (window.location.pathname.includes('/docs/')) {
                return relativePath + originalPath;
            }
            return originalPath;
        }

        // If we're in docs, adjust paths accordingly
        if (window.location.pathname.includes('/docs/')) {
            // For root-relative paths starting with /, only adjust if they're anchor links
            // Leave absolute file paths like /config-builder.html unchanged
            if (originalPath.startsWith('/') && !originalPath.startsWith('/#')) {
                // Don't adjust absolute file paths - they should work from any depth
                return originalPath;
            }
        }

        return originalPath;
    }

    // Check if current page matches the link pattern
    function isActive(link) {
        const currentPath = window.location.pathname;

        if (link.activePattern) {
            return link.activePattern.test(currentPath);
        }

        // Exact match for non-pattern links
        return currentPath === link.href || currentPath === link.href.replace(/\/$/, '');
    }

    // Build the navigation HTML
    function buildNavigation() {

        // Build nav links
        const navLinks = navConfig.links.map(link => {
            const href = adjustPath(link.href);
            const isExternal = link.external;
            const active = isActive(link) ? ' active' : '';
            const externalAttrs = isExternal ? ' target="_blank" rel="noopener"' : '';
            const cta = link.cta ? ' nav-cta' : '';

            return `<a href="${href}" class="nav-link${cta}${active}" data-i18n="${link.i18n}"${externalAttrs}>${link.text}</a>`;
        }).join('\n                    ');

        // Build complete navigation HTML
        const navHTML = `
    <header class="site-header">
        <nav class="navbar">
            <div class="container">
                <div class="nav-brand">
                    <a href="/">
                        <img src="${navConfig.brand.logoSrc}" alt="${navConfig.brand.logoAlt}" class="logo">
                    </a>
                </div>
                <button class="nav-toggle" type="button" aria-label="Toggle navigation menu" aria-controls="primary-nav" aria-expanded="false">&#9776;</button>
                <div class="nav-menu" id="primary-nav">
                    ${navLinks}
                    <div class="language-switcher">
                        <button class="language-button">
                            <span class="language-icon">🌐</span><span>English</span>
                        </button>
                        <div class="language-dropdown">
                            <div class="language-option active">
                                <span class="language-name">English</span>
                                <span class="language-code">en</span>
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        </nav>
    </header>`;

        return navHTML;
    }

    // Insert navigation into the page
    function insertNavigation() {
        // Check if navigation already exists
        const existingHeader = document.querySelector('.site-header');
        if (existingHeader) {
            // Replace existing navigation
            existingHeader.outerHTML = buildNavigation();
        } else {
            // Insert at the beginning of body
            document.body.insertAdjacentHTML('afterbegin', buildNavigation());
        }
    }

    // Initialize navigation when DOM is ready
    function initNavigation() {
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', insertNavigation);
        } else {
            insertNavigation();
        }
    }

    // Export for use by other scripts if needed
    window.SysManageNav = {
        init: initNavigation,
        config: navConfig,
        adjustPath: adjustPath
    };

    // Auto-initialize
    initNavigation();

})();