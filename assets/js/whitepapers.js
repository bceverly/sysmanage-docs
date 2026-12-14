// Copyright (c) 2024-2026 Bryan Everly
// Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
// See the LICENSE file in the project root for the full terms.

// Whitepapers: point every "Download PDF" link at the PDF in the reader's
// language.  The PDFs are printed from these same pages, once per language,
// by scripts/build_whitepaper_pdfs.mjs (make whitepaper-pdfs, and the deploy
// job), as /whitepapers/pdf/<paper>-<language>.pdf.  The English PDF is the
// link's own href, so it still works without this script.

(function () {
    'use strict';

    const SUPPORTED = new Set(['en', 'es', 'fr', 'de', 'it', 'pt', 'nl', 'ja',
        'zh_CN', 'zh_TW', 'ko', 'ru', 'ar', 'hi']);

    function currentLanguage() {
        const lang = document.documentElement.getAttribute('lang') || 'en';
        return SUPPORTED.has(lang) ? lang : 'en';
    }

    function updateLinks() {
        const lang = currentLanguage();
        document.querySelectorAll('a[data-wp-pdf]').forEach((link) => {
            const paper = link.getAttribute('data-wp-pdf');
            if (/^[a-z0-9-]+$/.test(paper)) {
                link.setAttribute('href', `/whitepapers/pdf/${paper}-${lang}.pdf`);
            }
        });
    }

    document.addEventListener('i18n:applied', updateLinks);
    new MutationObserver(updateLinks).observe(document.documentElement, {
        attributes: true,
        attributeFilter: ['lang']
    });
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', updateLinks);
    } else {
        updateLinks();
    }
})();
