// Copyright (c) 2024-2026 Bryan Everly
// Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
// See the LICENSE file in the project root for the full terms.

// Print every whitepaper to PDF in all 14 languages.
//
// Each paper is an ordinary page (whitepapers/<paper>.html) whose words come
// from assets/locales/<lang>.json at runtime, like every page on the site.  So
// the PDF is printed from the rendered page, by the Chromium that Playwright
// already brings for the screenshots: one PDF per paper and language, named
// <paper>-<lang>.pdf, the name assets/js/whitepapers.js links to.
//
//   node scripts/build_whitepaper_pdfs.mjs                  # into whitepapers/pdf/
//   node scripts/build_whitepaper_pdfs.mjs --root _site --out _site/whitepapers/pdf
//   node scripts/build_whitepaper_pdfs.mjs --lang en,de     # some languages only
//
// The PDFs are built, never committed: `make whitepaper-pdfs` locally, and the
// deploy job (.github/workflows/deploy.yml) for the published site.

import { createServer } from 'node:http';
import { mkdir, open, readdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const LANGUAGES = ['en', 'es', 'fr', 'de', 'it', 'pt', 'nl', 'ja', 'zh_CN',
    'zh_TW', 'ko', 'ru', 'ar', 'hi'];
const TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
    '.svg': 'image/svg+xml',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.woff2': 'font/woff2'
};

function parseArgs(argv) {
    const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
    const args = { root: repo, out: null, langs: LANGUAGES };
    for (let i = 0; i < argv.length; i += 1) {
        const flag = argv[i];
        const value = argv[i + 1];
        if (flag === '--root' && value) {
            args.root = path.resolve(value);
            i += 1;
        } else if (flag === '--out' && value) {
            args.out = path.resolve(value);
            i += 1;
        } else if (flag === '--lang' && value) {
            args.langs = value.split(',').filter((lang) => LANGUAGES.includes(lang));
            i += 1;
        } else {
            throw new Error(`unknown argument: ${flag}`);
        }
    }
    args.out = args.out || path.join(args.root, 'whitepapers', 'pdf');
    return args;
}

// A static server for the site, on the loopback interface only: the pages
// use absolute /assets/... paths, which file:// URLs cannot resolve.
function serve(root) {
    const server = createServer(async (req, res) => {
        try {
            let rel = decodeURIComponent(new URL(req.url, 'http://x').pathname);
            if (rel.endsWith('/')) {
                rel += 'index.html';
            }
            const file = path.resolve(root, `.${rel}`);
            if (!file.startsWith(root + path.sep)) {
                throw new Error('not found');
            }
            // One open, then stat and read through that same handle, so the
            // file checked is the file served (no check-then-use race).
            const handle = await open(file, 'r');
            let body;
            try {
                if (!(await handle.stat()).isFile()) {
                    throw new Error('not found');
                }
                body = await handle.readFile();
            } finally {
                await handle.close();
            }
            res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'application/octet-stream' });
            res.end(body);
        } catch {
            res.writeHead(404);
            res.end();
        }
    });
    return new Promise((resolve) => {
        server.listen(0, '127.0.0.1', () => resolve(server));
    });
}

async function papers(root) {
    const names = await readdir(path.join(root, 'whitepapers'));
    return names.filter((name) => name.endsWith('.html') && name !== 'index.html')
        .map((name) => name.replace(/\.html$/, ''))
        .sort();
}

// The letterhead.  Chromium draws the running header and footer from these
// templates in the page margins (@page in assets/css/whitepapers.css), on
// every page; they cannot load files, so the logo is inlined as a data URI.
// Everything in them is language-neutral or comes from the rendered page
// itself (the copyright line, the paper's short title, its direction), so
// they need no words of their own.  Only the PDF gets them: the web page is
// unchanged.
const BRAND = '#1976d2';      // --primary-500, the logo's blue
const INK = '#0d3d5c';        // --primary-900
const MUTED = '#5f6b7a';
const FONTS = "'Inter', 'Noto Sans', 'Noto Sans CJK JP', 'Noto Sans CJK SC', "
    + "'Noto Sans Arabic', 'Noto Sans Devanagari', 'Segoe UI', Arial, sans-serif";

function escapeHtml(text) {
    return String(text).replace(/[&<>"']/g, (c) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[c]);
}

async function logoUri(root) {
    const svg = await readFile(path.join(root, 'assets', 'images', 'sysmanage-icon.svg'));
    return `data:image/svg+xml;base64,${svg.toString('base64')}`;
}

// The templates are separate documents: each sets its own font size (the
// default is zero), colors (no background printing otherwise) and direction.
function templateStyle() {
    return `<style>
  .lh { box-sizing: border-box; width: 100%; padding: 0 16mm; font-family: ${FONTS};
        -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .lh-row { display: flex; align-items: center; justify-content: space-between; gap: 6mm; }
  .lh-head { padding-top: 8mm; }
  .lh-head .lh-row { padding-bottom: 2.2mm; border-bottom: 0.6pt solid ${BRAND}; }
  .lh-brand { display: flex; align-items: center; gap: 2.2mm; }
  .lh-brand img { width: 6.5mm; height: 6.5mm; display: block; }
  .lh-name { font-size: 11px; font-weight: 700; letter-spacing: 0.02em; color: ${INK}; }
  .lh-title { font-size: 8.5px; color: ${MUTED}; white-space: nowrap; overflow: hidden;
              text-overflow: ellipsis; max-width: 60%; }
  .lh-foot { padding-bottom: 7mm; }
  .lh-foot .lh-row { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr); padding-top: 2mm; border-top: 0.4pt solid #c9d3de; font-size: 7.5px; color: ${MUTED}; }
  /* One line, whatever the language: a copyright line may never wrap (the
     Japanese one broke before its last syllable, "...禁じま / す。"). */
  .lh-foot .lh-copy { white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
                      word-break: keep-all; line-break: strict; padding-inline-end: 3mm; }
  .lh-foot .lh-row > :last-child { justify-self: end; }
  .lh-foot .lh-site { color: ${BRAND}; font-weight: 600; }
  .lh-foot .lh-page { direction: ltr; unicode-bidi: isolate; font-variant-numeric: tabular-nums; }
</style>`;
}

function headerTemplate(logo, info) {
    return `${templateStyle()}
<div class="lh lh-head" dir="${info.dir}" lang="${escapeHtml(info.lang)}">
  <div class="lh-row">
    <span class="lh-brand"><img src="${logo}" alt=""><span class="lh-name">SysManage</span></span>
    <span class="lh-title">${escapeHtml(info.title)}</span>
  </div>
</div>`;
}

function footerTemplate(info) {
    return `${templateStyle()}
<div class="lh lh-foot" dir="${info.dir}" lang="${escapeHtml(info.lang)}">
  <div class="lh-row">
    <span class="lh-copy">${escapeHtml(info.copyright)}</span>
    <span class="lh-site">sysmanage.org</span>
    <span class="lh-page"><span class="pageNumber"></span> / <span class="totalPages"></span></span>
  </div>
</div>`;
}

// What the letterhead takes from the rendered page.  The paper's date is
// already in its title block (.wp-meta); the papers carry no release number
// of their own, so none is added.
function pageInfo() {
    const text = (sel) => (document.querySelector(sel)?.textContent || '').replace(/\s+/g, ' ').trim();
    return {
        dir: document.documentElement.getAttribute('dir') === 'rtl' ? 'rtl' : 'ltr',
        lang: document.documentElement.getAttribute('lang') || 'en',
        title: text('.docs-breadcrumb [data-i18n$=".crumb"]:not([data-i18n="wp.common.crumb"])') || text('.wp-header h1'),
        copyright: text('[data-i18n="footer.copyright"]')
    };
}

async function printOne(browser, base, paper, lang, out, logo) {
    const context = await browser.newContext();
    await context.addInitScript((code) => {
        localStorage.setItem('sysmanage-docs-language', code);
        document.addEventListener('i18n:applied', () => {
            window.__wpApplied = true;
        });
    }, lang);
    const page = await context.newPage();
    await page.goto(`${base}/whitepapers/${paper}.html`, { waitUntil: 'networkidle' });
    await page.waitForFunction((code) => window.__wpApplied === true
        && document.documentElement.getAttribute('lang') === code, lang, { timeout: 30000 });
    await page.emulateMedia({ media: 'print' });
    const info = await page.evaluate(pageInfo);
    const file = path.join(out, `${paper}-${lang}.pdf`);
    await page.pdf({
        path: file,
        preferCSSPageSize: true,
        printBackground: true,
        displayHeaderFooter: true,
        headerTemplate: headerTemplate(logo, info),
        footerTemplate: footerTemplate(info)
    });
    await context.close();
    return file;
}

async function main() {
    const args = parseArgs(process.argv.slice(2));
    const list = await papers(args.root);
    if (list.length === 0) {
        throw new Error(`no whitepapers under ${args.root}/whitepapers`);
    }
    await mkdir(args.out, { recursive: true });
    const server = await serve(args.root);
    const base = `http://127.0.0.1:${server.address().port}`;
    const logo = await logoUri(args.root);
    const browser = await chromium.launch();
    let count = 0;
    try {
        for (const lang of args.langs) {
            for (const paper of list) {
                await printOne(browser, base, paper, lang, args.out, logo);
                count += 1;
            }
            console.log(`${lang}: ${list.length} PDF(s)`);
        }
    } finally {
        await browser.close();
        server.close();
    }
    console.log(`[OK] ${count} whitepaper PDF(s) in ${args.out}`);
}

main().catch((err) => {
    console.error(`whitepaper PDFs failed: ${err.message}`);
    process.exit(1);
});
