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
import { mkdir, readdir, readFile, stat } from 'node:fs/promises';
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
            if (!file.startsWith(root + path.sep) || !(await stat(file)).isFile()) {
                throw new Error('not found');
            }
            res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'application/octet-stream' });
            res.end(await readFile(file));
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

const FOOTER = `
<div style="width:100%; font-size:8px; color:#555; padding:0 16mm; display:flex; justify-content:space-between;">
  <span>sysmanage.org</span>
  <span><span class="pageNumber"></span> / <span class="totalPages"></span></span>
</div>`;

async function printOne(browser, base, paper, lang, out) {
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
    const file = path.join(out, `${paper}-${lang}.pdf`);
    await page.pdf({
        path: file,
        preferCSSPageSize: true,
        printBackground: true,
        displayHeaderFooter: true,
        headerTemplate: '<span></span>',
        footerTemplate: FOOTER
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
    const browser = await chromium.launch();
    let count = 0;
    try {
        for (const lang of args.langs) {
            for (const paper of list) {
                await printOne(browser, base, paper, lang, args.out);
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
