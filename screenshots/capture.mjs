// Copyright (c) 2024-2026 Bryan Everly
// Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
// See the LICENSE file in the project root for the full terms.

// Playwright capture driver for the SysManage documentation screenshots.
//
// Logs into a running instance, walks shotlist.json, and writes PNGs straight to
// ../assets/images/ (the exact paths the docs already <img>), so pass-one just
// refreshes the existing manually-made screenshots. Environment-agnostic: point it
// at the VM or any dev instance via SCREENSHOT_TARGET.
//
// Reuses the proven login flow from the repo's existing screenshot-generator.js
// (input[name="userid"] / input[name="password"] / button[type="submit"]).
//
//   SCREENSHOT_TARGET=http://localhost:3000 \
//   SCREENSHOT_USER=alice.admin@demo.sysmanage.org SCREENSHOT_PW=Demo-Pass-1! \
//   node capture.mjs
//
// Notes:
//  - SCREENSHOT_TARGET should point at the WEB UI (frontend) origin.
//  - Report shots drive the Reports page by visible name; if the UI labels differ,
//    tune `reportName` in shotlist.json (no code change needed).

import { chromium } from 'playwright';
import { readFileSync, readdirSync, existsSync, mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const __dir = dirname(fileURLToPath(import.meta.url));
const TARGET = (process.env.SCREENSHOT_TARGET || 'http://localhost:3000').replace(/\/$/, '');
const USER = process.env.SCREENSHOT_USER || process.env.SCREENSHOT_ADMIN || 'admin@sysmanage.org';
const PW = process.env.SCREENSHOT_PW || process.env.SCREENSHOT_ADMIN_PW || '';
const OUT_DIR = join(__dir, '..', 'assets', 'images');
// Which tier to capture. OSS shots come from the unlicensed box, Pro shots from
// the Professional-licensed box -- one shotlist, two runs, never mixed. A shot
// with no `tier` counts as oss (back-compat with the original OSS-only list).
const TIER = (process.env.SCREENSHOT_TIER || 'oss').toLowerCase();
// Where a failing shot leaves its evidence.  Off the images tree so a failure
// never lands something in assets/images/ that could be mistaken for a real
// screenshot and committed.
const DIAG_DIR = join(__dir, 'diagnostics');
// SCREENSHOT_TRACE=1 turns on the Playwright trace (see below).
const TRACE = /^(1|true|yes)$/i.test(process.env.SCREENSHOT_TRACE || '');
// SCREENSHOT_ONLY=<name[,name...]> re-captures just those shots (handy for fixing
// a few failed shots, or the role-gated federation/air-gap pages that need a
// server-role flip + restart between passes). Matches by the shot's `name`,
// still within the selected tier.
const ONLY = (process.env.SCREENSHOT_ONLY || '').split(',').map(s => s.trim()).filter(Boolean);
// SCREENSHOT_ALT=1 captures ONLY the shots marked `"alt": true`, and a normal
// run skips them.  They document a state the main seed cannot show at the same
// time as everything else -- the Backups page after a lapsed Professional+
// license (encrypted backups, no engine) and before iCloud backup is enabled --
// so `make screenshots-backups-alt` re-seeds that state, captures them, and
// seeds the normal state back.
//
// A named state works the same way: SCREENSHOT_ALT=proxy captures ONLY the
// shots marked `"alt": "proxy"` (the backup target on restate-proxy, make
// screenshots-backups-proxy), so `alt` is either true or a state's name.
const ALT_RAW = (process.env.SCREENSHOT_ALT || '').trim().toLowerCase();
const ALT = /^(1|true|yes)$/.test(ALT_RAW) ? true : ALT_RAW || false;
const altOf = (s) => (s.alt === true ? true : (typeof s.alt === 'string' && s.alt.toLowerCase()) || false);
// A shot with a `role` (the server's air-gap or federation role it needs)
// renders real content only after make screenshots-ent-roles flips the role
// and restarts the server, so it is captured only when SCREENSHOT_ONLY names
// it.  A click on a button that only that role shows would otherwise FAIL
// the plain tier pass (and stop the whole make chain).
const inTier = (s) =>
  (s.tier || 'oss').toLowerCase() === TIER && altOf(s) === ALT
  && (ONLY.length === 0 ? !s.role : ONLY.includes(s.name));

const shotlist = JSON.parse(readFileSync(join(__dir, 'shotlist.json'), 'utf8'));
// A tier whose shots are kept in their own file (shotlist-<tier>.json, same
// shape) is appended here, so one tier's list can change without touching the
// shared one.  Today: shotlist-multitenant.json.
for (const extra of readdirSync(__dir).filter((f) => /^shotlist-[a-z0-9-]+\.json$/.test(f)).sort()) {
  const more = JSON.parse(readFileSync(join(__dir, extra), 'utf8'));
  shotlist.shots.push(...(more.shots || []));
}

// Every tier a run can select. A shot tagged with anything else is captured by
// NO run -- and because it is filtered out before anything is attempted, the run
// reports "N/N captured, 0 failed" while silently omitting it. That happened:
// two shots were added as "professional" when the tier is spelled "pro", and
// the only symptom was a screenshot that never appeared. So an unknown tier is
// a hard error at startup rather than a quiet omission.
const VALID_TIERS = new Set(['oss', 'pro', 'enterprise', 'multitenant']);
{
  const bad = (shotlist.shots || [])
    .filter((s) => !VALID_TIERS.has((s.tier || 'oss').toLowerCase()))
    .map((s) => `${s.name || s.out}: tier=${JSON.stringify(s.tier)}`);
  if (bad.length) {
    console.error(
      `ERROR: ${bad.length} shot(s) have a tier no run selects ` +
        `(valid: ${[...VALID_TIERS].join(', ')}):`,
    );
    bad.forEach((b) => console.error(`  - ${b}`));
    process.exit(1);
  }
}

// Highlight freshly-added screenshots -- a shot whose PNG did NOT exist before
// this run is printed in green with a `[new]` tag so new images (e.g. ones added
// for new docs) are easy to spot among the re-generated ones.
const GREEN = '\x1b[32m';
const YELLOW = '\x1b[33m';
const RESET = '\x1b[0m';
let newCount = 0;
function logShot(shot, isNew, detail) {
  if (isNew) {
    newCount++;
    console.log(`  ${GREEN}✓ ${shot.out} [new]  (${detail})${RESET}`);
  } else {
    console.log(`  ✓ ${shot.out}  (${detail})`);
  }
}

// fqdn -> host id, written by seed.py, used to deep-link host-detail shots.
let hostIds = {};
try { hostIds = JSON.parse(readFileSync(join(__dir, 'host_ids.json'), 'utf8')); } catch { /* optional */ }

// The seed targets that load engines restart the server, and the capture can
// start before it answers: the login's "Next" then finds no account and the
// password step never appears (2026-11-03, a Professional re-capture straight
// after screenshots-backups-pro-seed).  Wait for the API first.
const SERVER_READY_MS = 180000;

async function waitForServer(page) {
  const deadline = Date.now() + SERVER_READY_MS;
  while (Date.now() < deadline) {
    try {
      const reply = await page.request.get(`${TARGET}/api/health`, { timeout: 5000 });
      if (reply.ok()) return;
    } catch { /* not up yet */ }
    await page.waitForTimeout(2000);
  }
  throw new Error(`the server at ${TARGET} did not answer /api/health within ${SERVER_READY_MS / 1000} s`);
}

async function login(page) {
  await waitForServer(page);
  await page.goto(`${TARGET}/login`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(1500);
  const userField = await page.$('input[name="userid"]');
  if (userField) {
    // Two steps since 2026-10-07: the email (Next), then the password.
    await page.fill('input[name="userid"]', USER);
    await page.click('button[type="submit"]');
    await page.waitForSelector('input[name="password"]', { timeout: 20000 });
    await page.fill('input[name="password"]', PW);
    await page.click('button[type="submit"]');
    await page.waitForTimeout(5000); // let the SPA route to the dashboard
  } else {
    console.warn('  [login] no login form found -- assuming already authenticated');
  }
  if (await page.$('input[name="password"]')) {
    throw new Error('login appears to have failed (still on login page) -- check SCREENSHOT_USER/PW');
  }
}

// Settings and Host Detail switched from MUI <Tabs> to a left-rail of
// ListItemButtons (the nav redesign), so their sub-navigation is now
// role="button", not role="tab". Try the rail item first and fall back to a
// real MUI tab (Reports still uses tabs), so a shot's `tab` name works across
// both patterns. The rail is rendered before page content, so .first() lands on
// the nav item rather than a same-named button inside the panel.
// Click something a live-updating view may yank out from under us.
//
// The failure this exists for: a MUI DataGrid re-mounts its rows every time
// data lands (initial fetch, a poll, a websocket push).  A re-mount mid-click
// DETACHES the button, so Playwright restarts the action, meets the next
// re-mount, and finally times out with a log that ends at "performing click
// action" -- reading as though the click landed when it never did.  A plain
// `click({timeout})` cannot win that race: it re-tries inside one deadline
// against a target that keeps being replaced.
//
// So: wait for the resolved element to stop CHANGING IDENTITY (same node across
// two samples) before clicking at all, and treat any transient error as one
// cheap tick rather than a failed shot.  `factory` must yield a locator that
// resolves to exactly one element -- call .first() yourself.
async function clickWithRetry(page, factory, what, opts = {}) {
  const deadlineMs = opts.deadlineMs || 30000;
  const stableMs = opts.stableMs || 600;
  const deadline = Date.now() + deadlineMs;
  let lastErr;
  while (Date.now() < deadline) {
    let a = null;
    let b = null;
    try {
      const loc = factory();
      if (await loc.count()) {
        a = await loc.elementHandle({ timeout: 5000 });
        await page.waitForTimeout(stableMs);
        b = await loc.elementHandle({ timeout: 5000 });
        const same = a && b && (await page.evaluate(([x, y]) => x === y, [a, b]));
        if (same) {
          // Short per-attempt timeout on purpose: if this one loses the race
          // anyway, the outer loop re-checks stability instead of burning the
          // whole budget inside a single doomed action.
          await loc.click({ timeout: 5000 });
          return;
        }
      }
    } catch (err) {
      lastErr = err; // detached node / navigation mid-click -- try again
    } finally {
      await a?.dispose().catch(() => {});
      await b?.dispose().catch(() => {});
    }
    await page.waitForTimeout(500);
  }
  throw new Error(
    `${what}: never became stably clickable within ${Math.round(deadlineMs / 1000)}s` +
      (lastErr ? ` (last error: ${String(lastErr.message || lastErr).slice(0, 200)})` : ''),
  );
}

// ``exact``: a substring match is the default (tab labels carry counts, e.g.
// "Proposed fixes (1)"), but a label that is a PREFIX of another needs an
// exact one -- "Advisor" also matches "Advisories" on the host-detail rail,
// and which one first() picks would depend on rail order (shotlist:
// ``"tabExact": true``).
async function selectTab(page, name, exact = false) {
  const rail = () => page.getByRole('button', { name, exact });
  const tab = () => page.getByRole('tab', { name, exact });
  // POLL rather than wait-then-choose.  Two traps live here, both hit in real
  // runs:
  //   1. `count()` does not wait.  The host-detail rail is a plugin-fed subtree
  //      that renders SECONDS after domcontentloaded, so asking once at the 4s
  //      settle saw two buttons and fell through to the tab role this UI no
  //      longer uses -- failing 15s later claiming it awaited a tab.
  //   2. `waitFor` REJECTS EARLY when a late client-side redirect destroys the
  //      execution context (see gotoWithRetry).  Racing waitFor therefore ends
  //      the wait on a *failure* as readily as on success, which is why two
  //      shots could fail while byte-identical neighbors passed.
  // Polling count() is immune to both: it never waits on a context that may
  // vanish, and a transient error just costs one 500ms tick.
  const deadline = Date.now() + 30000;
  let lastErr;
  while (Date.now() < deadline) {
    try {
      if (await rail().count()) {
        await clickWithRetry(page, () => rail().first(), `selectTab rail "${name}"`);
        return;
      }
      if (await tab().count()) {
        await clickWithRetry(page, () => tab().first(), `selectTab tab "${name}"`);
        return;
      }
    } catch (err) {
      lastErr = err; // detached node / navigation mid-click -- try again
    }
    await page.waitForTimeout(500);
  }
  throw new Error(
    `selectTab: no rail button or tab named "${name}" became clickable within 30s` +
      (lastErr ? ` (last error: ${String(lastErr.message || lastErr).slice(0, 200)})` : ''),
  );
}


// ---------------------------------------------------------------------------
// Failure diagnostics.
//
// The error text alone cannot distinguish the two things that actually go wrong
// here, and they need opposite fixes:
//
//   * the element NEVER APPEARED  -- a gating, seeding or naming problem; or
//   * it appeared but kept MOVING -- a rendering/animation problem.
//
// The wording is a weak hint (a "never became stably clickable" with no
// "(last error: ...)" suffix means the count stayed zero, so nothing was ever
// clicked), but that is easy to misread, and misreading it cost three wrong
// theories on 2026-08-29.  So on failure we record what was actually on the
// page: a screenshot, the URL, and every accessible name a click could have
// matched.  If the name we wanted is in that list, it was an instability
// problem; if it is absent, it was never rendered.
async function diagnose(page, shot, err) {
  try {
    mkdirSync(DIAG_DIR, { recursive: true });
    const stem = join(DIAG_DIR, shot.out.replace(/\.png$/, ''));

    await page.screenshot({ path: `${stem}.at-failure.png`, fullPage: true }).catch(() => {});

    // Accessible names are what the click helpers match on, so this is the
    // list the failing lookup was searching -- not a generic DOM dump.
    const names = await page.evaluate(() => {
      const seen = { button: [], tab: [], link: [], heading: [], option: [] };
      const label = el =>
        (el.getAttribute('aria-label') || el.textContent || '').replace(/\s+/g, ' ').trim();
      for (const el of document.querySelectorAll('button,[role="button"]')) {
        const t = label(el); if (t) seen.button.push(t);
      }
      for (const el of document.querySelectorAll('[role="tab"]')) {
        const t = label(el); if (t) seen.tab.push(t);
      }
      for (const el of document.querySelectorAll('a')) {
        const t = label(el); if (t) seen.link.push(t);
      }
      for (const el of document.querySelectorAll('h1,h2,h3,[role="heading"]')) {
        const t = label(el); if (t) seen.heading.push(t);
      }
      // Dropdowns: the closed combobox and any open listbox. Without these a
      // select step that found an EMPTY dropdown looks identical to one whose
      // option was merely slow -- and the picker being empty is a real bug
      // class (a host list filtered down to nothing), not a flake.
      for (const el of document.querySelectorAll('[role="option"],[role="combobox"]')) {
        const t = label(el); if (t) seen.option.push(t);
      }
      const uniq = a => [...new Set(a)].slice(0, 120);
      return {
        button: uniq(seen.button),
        tab: uniq(seen.tab),
        link: uniq(seen.link),
        heading: uniq(seen.heading),
        option: uniq(seen.option),
        bodyChars: document.body ? document.body.innerText.length : 0,
      };
    }).catch(() => null);

    // What the shot was looking for, so the report is self-contained.
    const wanted = [
      shot.tab,
      shot.clickButton,
      shot.thenClickButton,
      shot.scrollTo,
      // Both halves of a select step: the dropdown's label AND the option.
      // Reporting only the button once said "Compare IS present -> instability"
      // for a failure that was actually an EMPTY dropdown, which points the
      // reader at the wrong half of the interaction.
      shot.selectOption?.label,
      shot.selectOption?.option,
    ].filter(Boolean);
    const present = names
      ? wanted.filter(w =>
          [...names.button, ...names.tab, ...names.option].some(n =>
            n.toLowerCase().includes(String(w).toLowerCase()),
          ),
        )
      : [];

    const report = [
      `shot:        ${shot.out}`,
      `route:       ${shot.route || '(detail/report)'}`,
      `url:         ${page.url()}`,
      `error:       ${err.message}`,
      `looking for: ${wanted.length ? wanted.join(', ') : '(nothing name-based)'}`,
      wanted.length
        ? `VERDICT:     ${
            present.length
              ? `name IS present (${present.join(', ')}) -> it rendered but never became clickable`
              : 'name is ABSENT from every button/tab/option -> it never rendered (gating, seed, or renamed)'
          }`
        : 'VERDICT:     not a name-based lookup; see the screenshot',
      '',
      `body text length: ${names ? names.bodyChars : 'unknown'}`,
      '',
      `buttons (${names ? names.button.length : 0}):`,
      ...(names ? names.button.map(n => `  - ${n}`) : []),
      '',
      `tabs (${names ? names.tab.length : 0}):`,
      ...(names ? names.tab.map(n => `  - ${n}`) : []),
      '',
      `dropdown options / comboboxes (${names ? names.option.length : 0}):`,
      ...(names ? names.option.map(n => `  - ${n}`) : []),
      '',
      `headings (${names ? names.heading.length : 0}):`,
      ...(names ? names.heading.map(n => `  - ${n}`) : []),
      '',
      `links (${names ? names.link.length : 0}):`,
      ...(names ? names.link.map(n => `  - ${n}`) : []),
      '',
    ].join('\n');

    writeFileSync(`${stem}.txt`, report, 'utf8');
    console.error(`      ↳ diagnostics: screenshots/diagnostics/${shot.out.replace(/\.png$/, '')}.{png,txt}`);
    if (wanted.length) {
      console.error(
        `      ↳ ${present.length ? 'name WAS present (instability)' : 'name was ABSENT (never rendered)'}`,
      );
    }
  } catch (diagErr) {
    // Diagnostics must never turn a reported failure into a crash.
    console.error(`      ↳ (diagnostics unavailable: ${diagErr.message})`);
  }
}

// A freshly-rendered SPA page can fire a late client-side redirect that aborts
// the NEXT shot's navigation ("net::ERR_ABORTED" / "interrupted by another
// navigation to <prev route>"). That's a timing flake, not a broken page -- the
// stray redirect has settled by the next attempt. Retry the goto a couple of
// times on exactly those transient errors so one abort doesn't fail the whole
// (expensive, multi-tier, VM-rebuilding) screenshot run.
async function gotoWithRetry(page, url, opts, attempts = 3) {
  // Same page but a different "#": the SPA does not reload, so a dialog left
  // open by the last shot blocks every click.  Leave first (2026-12-14).
  const strip = (u) => String(u).split('#')[0];
  if (strip(page.url()) === strip(url)) await page.goto('about:blank').catch(() => {});
  for (let i = 1; i <= attempts; i++) {
    try {
      await page.goto(url, opts);
      return;
    } catch (err) {
      const msg = String((err && err.message) || err);
      const transient =
        msg.includes('ERR_ABORTED') ||
        msg.includes('interrupted by another navigation');
      if (!transient || i === attempts) throw err;
      await page.waitForTimeout(1500 * i); // let the stray redirect settle
    }
  }
}

// Bring an element into view before shooting.  Several cards worth documenting
// (the host-detail Capabilities card, for one) sit well below the fold on a
// long page, and every shot here is a viewport screenshot rather than a
// full-page one -- so without this they simply are not in the image.  Scrolling
// rather than element-clipping keeps the surrounding page context, which is
// what makes a documentation screenshot legible.
//
// `scrollTo` is a visible-text string; the element containing it is centered.
// With `scrollAlign: "start"` it goes to the top instead, just below the app
// bar -- for a section heading that is already visible at the bottom of the
// viewport, where "if needed" would not scroll at all (backups-cloud).
// A miss is a SKIP with a clear reason, never a silently wrong image: a shot
// that captures the top of the page while claiming to show a card further down
// is worse than no shot at all.
// The fixed app bar's height plus a margin, so a top-aligned target is not
// hidden underneath it.
const APP_BAR_PX = 140;

async function scrollIntoView(page, shot) {
  if (!shot.scrollTo) return true;
  // `scrollToHeading`: the heading with exactly that name -- a card's title
  // ("Legal holds") whose words also occur, lower-case, in other text on the
  // page, which a plain text match (case-insensitive) would find first.
  const target = shot.scrollToHeading
    ? page.getByRole('heading', { name: shot.scrollTo, exact: true }).first()
    : page.getByText(shot.scrollTo, { exact: false }).first();
  try {
    await target.scrollIntoViewIfNeeded({ timeout: 8000 });
    if (shot.scrollAlign === 'start') {
      await target.evaluate((el, offset) => {
        el.scrollIntoView({ block: 'start' });
        // Whatever stays pinned to the top of the window (the app bar, and
        // a sticky banner under it such as the post-quantum one) would hide
        // the target: scroll back by the lowest such edge, never less than
        // the app bar's height.
        const win = el.ownerDocument.defaultView;
        let pinned = 0;
        for (const node of el.ownerDocument.body.querySelectorAll('*')) {
          const position = win.getComputedStyle(node).position;
          if (position !== 'fixed' && position !== 'sticky') continue;
          const rect = node.getBoundingClientRect();
          if (rect.top <= 1 || (rect.top < pinned + 1 && rect.height > 0)) {
            if (rect.height > 0 && rect.height < win.innerHeight / 2) {
              pinned = Math.max(pinned, rect.bottom);
            }
          }
        }
        win.scrollBy(0, -Math.max(offset, pinned + 20));
      }, APP_BAR_PX);
    }
    await page.waitForTimeout(600);
    return true;
  } catch {
    console.log(
      `  ${YELLOW}⊘ ${shot.out}: could not find "${shot.scrollTo}" to scroll to` +
      ` -- the section may be gated, or the seed did not populate it. Skipping.${RESET}`
    );
    return false;
  }
}

// How long to let a page settle before shooting. Per-shot override for the
// handful of pages that fan out several requests on mount; the global default
// otherwise, so raising one page's wait does not slow all 113 shots.
function settleFor(shot) {
  return (shot && shot.settleMs) || shotlist.settleMs || 2500;
}

// Refuse to save a screenshot of a page that is still loading.
//
// THE DEFECT THIS EXISTS FOR: `query-packs.png` was captured mid-spinner and
// the run reported it as a success -- a green tick on an image that documents
// nothing but a loading indicator. A shot that is wrong in this way looks
// captured, gets committed, and is only caught by a human opening the PNG.
//
// The test is deliberately a CONJUNCTION: a visible spinner alone is normal
// (a button shows one while a scan runs), and sparse text alone is normal (an
// empty state). Both together mean the page never finished.
async function assertNotStillLoading(page, shot) {
  const stillLoading = async () =>
    page.evaluate(() => {
      const spinner = [...document.querySelectorAll('.MuiCircularProgress-root')].some(
        (el) => el.getClientRects().length > 0,
      );
      const text = (document.body.innerText || '').replace(/\s+/g, ' ').trim();
      return { spinner, textLength: text.length };
    });

  // Give a slow fetch a few more seconds before calling it stuck, rather than
  // failing a page that was merely a little late.
  let state = await stillLoading();
  for (let i = 0; i < 10 && state.spinner && state.textLength < 400; i++) {
    await page.waitForTimeout(1000);
    state = await stillLoading();
  }
  if (state.spinner && state.textLength < 400) {
    // The caller already prints the shot name, so what this adds is the knob
    // and its current value -- the operator should not have to go and look up
    // what settleMs this shot was already given.
    throw new Error(
      `page still loading after ${settleFor(shot)}ms settle (spinner visible, ` +
        `only ${state.textLength} chars of text) -- raise this shot's settleMs, ` +
        `or its data never arrived`,
    );
  }
}

// The Backups page's cards fold their healthy detail behind "Show details" and
// remember, in localStorage, whether each was left open
// (sysmanage.backups.card.<id>).  So every /backups shot starts from the same
// state: all folded, then the cards named in the shot's `openCards` open (by
// card id: readiness, approvals, fleet-restores, recoveries, legal-holds,
// cloud-copy, tag-policies, cloud-backup, recent-jobs).  A change reloads the
// page so the cards read it.  Without this a shot's image would depend on
// which shots ran before it.
const CARD_PREFIX = 'sysmanage.backups.card.';

async function prepareCards(page, shot) {
  if (!String(shot.route || '').startsWith('/backups')) return;
  const changed = await page.evaluate(
    ([prefix, open]) => {
      const store = globalThis.localStorage;
      let diff = false;
      for (const key of Object.keys(store)) {
        if (key.startsWith(prefix) && !open.includes(key.slice(prefix.length))) {
          store.removeItem(key);
          diff = true;
        }
      }
      for (const id of open) {
        if (store.getItem(prefix + id) !== '1') {
          store.setItem(prefix + id, '1');
          diff = true;
        }
      }
      return diff;
    },
    [CARD_PREFIX, shot.openCards || []],
  );
  if (changed) {
    await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForTimeout(settleFor(shot));
  }
}

async function captureRoute(page, shot, vp) {
  await page.setViewportSize(shot.viewport || vp);
  await gotoWithRetry(page, `${TARGET}${shot.route}`, {
    waitUntil: 'domcontentloaded',
    timeout: 60000,
  });
  await page.waitForTimeout(settleFor(shot));
  await prepareCards(page, shot);
  // Settings groups content into a left-rail (formerly MUI tabs); switch first.
  if (shot.tab) {
    await selectTab(page, shot.tab, Boolean(shot.tabExact));
    await page.waitForTimeout(1200);
  }
  // Optional: expand an inline panel by clicking a toggle button by its
  // accessible name / title (e.g. a mirror row's "Tracked snaps" / "Tracked
  // images" IconButton) before shooting. Uses the first match (first mirror
  // row). Those toggles are useModuleLicensed-gated, so they only render when
  // snap_proxy_engine / oci_proxy_engine is loaded + licensed on this VM; if
  // the toggle isn't present we SKIP the shot (rather than save a misleading
  // un-expanded image or fail the whole run) with a clear, actionable note.
  if (shot.expandButton) {
    const btn = page
      .getByRole('button', { name: shot.expandButton, exact: false })
      .or(page.getByTitle(shot.expandButton, { exact: false }))
      .first();
    try {
      await btn.click({ timeout: 8000 });
      await page.waitForTimeout(1200);
    } catch {
      console.log(
        `  ${YELLOW}⊘ ${shot.out}: "${shot.expandButton}" toggle not found` +
        ` -- the mirror snap/image panels need snap_proxy_engine /` +
        ` oci_proxy_engine loaded + licensed on this VM. Skipping.${RESET}`
      );
      return 'skipped';
    }
  }
  if (!(await scrollIntoView(page, shot))) return 'skipped';
  const out = join(OUT_DIR, shot.out);
  const isNew = !existsSync(out);
  await assertNotStillLoading(page, shot);
  await page.screenshot({ path: out, fullPage: false });
  logShot(shot, isNew, `${shot.route}${shot.tab ? ' #' + shot.tab : ''}`);
}

// Open a host detail view by deep-linking to /hosts/<id> (id resolved from the
// seed-written host_ids.json by the row's FQDN). The detail page reads its active
// tab from the URL hash, so `#<tabHash>` lands directly on a tab -- far more robust
// than clicking a role-gated row icon or a scrollable MUI tab. Requires logging in
// as a user that can view host details (the admin has the VIEW_HOST_DETAILS role).
// The steps after a dialog is open, shared by click and detail shots: type
// into fields by label, tick checkboxes (or radios) by label, press one more
// button, and wait for what it produces.  Returns the steps for the log, or
// null when the awaited text never arrived (the shot is skipped).
async function interact(page, shot) {
  let steps = '';
  // Type into fields of the dialog just opened, by their label.
  // `inDialog: true` looks only inside the open dialog, for a label the page
  // behind it also carries (the air-gap runs grid's "ISO Label" column).
  for (const field of shot.fill || []) {
    const scope = field.inDialog ? page.getByRole('dialog') : page;
    await scope.getByLabel(field.label, { exact: false }).first().fill(field.value, { timeout: 15000 });
    steps += ` » ${field.label}="${field.value}"`;
  }
  // Tick checkboxes by their label (an acknowledgment, say).
  for (const label of shot.check || []) {
    await clickWithRetry(
      page,
      () => page.getByLabel(label, { exact: false }).first(),
      `check "${label}"`,
    );
    steps += ` » [x] ${label}`;
  }
  if (shot.thenClickButton) {
    await clickWithRetry(
      page,
      () =>
        page.getByRole('button', { name: shot.thenClickButton, exact: false }).first(),
      `thenClickButton "${shot.thenClickButton}"`,
    );
    steps += ` » "${shot.thenClickButton}"`;
  }
  // Wait for what the last click produces (a restore preview's plan, which
  // arrives by polling) before shooting; skip the shot rather than save one
  // that shows a spinner.
  if (shot.waitForText) {
    try {
      await page.getByText(shot.waitForText, { exact: false }).first().waitFor({ timeout: 45000 });
    } catch {
      console.log(
        `  ${YELLOW}⊘ ${shot.out}: "${shot.waitForText}" never appeared` +
        ` -- the data behind it did not arrive (for the backup restore preview,` +
        ` re-run make screenshots-backups-seed: its helper answers for two hours). Skipping.${RESET}`
      );
      return null;
    }
  }
  return steps;
}

async function captureDetail(page, shot, vp) {
  await page.setViewportSize(shot.viewport || vp);
  const id = hostIds[shot.rowText];
  if (!id) throw new Error(`no host id for ${shot.rowText} (run seed first so host_ids.json exists)`);
  const url = `${TARGET}${shot.base || '/hosts'}/${id}${shot.tabHash ? '#' + shot.tabHash : ''}`;
  await gotoWithRetry(page, url, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(settleFor(shot) + 1500);
  // Plugin-injected host-detail tabs (Health, Vulnerabilities, ...) that aren't
  // addressable by URL hash are clicked by visible name -- now left-rail buttons
  // after the nav redesign (selectTab falls back to a real tab if needed).
  if (shot.tab) {
    await selectTab(page, shot.tab, Boolean(shot.tabExact));
    await page.waitForTimeout((settleFor(shot)));
  }
  // Optional interaction ON a detail tab.  captureClick can only drive a
  // top-level route, but some dialogs only exist inside a host-detail tab --
  // Create Child Host lives on the Child Hosts tab, and its Windows fields do
  // not render until a Windows distribution is picked, so the shot needs a
  // click AND a select before it is worth taking.
  if (shot.clickButton) {
    await page
      .getByRole('button', { name: shot.clickButton, exact: false })
      .first()
      .click({ timeout: 15000 });
    await page.waitForTimeout(settleFor(shot));
  }
  if (shot.selectOption) {
    await selectMuiOption(
      page,
      shot.selectOption.label,
      shot.selectOption.option,
      Boolean(shot.selectOption.inDialog),
      Boolean(shot.selectOption.exact),
    );
    await page.waitForTimeout(settleFor(shot));
  }
  // A dialog opened on a detail tab (Restore files on the Backup tab) may need
  // the same steps as a click shot's dialog before it shows anything.
  if ((await interact(page, shot)) === null) return 'skipped';
  if (shot.fill || shot.check || shot.thenClickButton || shot.waitForText) {
    await page.waitForTimeout(shot.clickSettleMs || settleFor(shot));
  }
  if (!(await scrollIntoView(page, shot))) return 'skipped';
  const out = join(OUT_DIR, shot.out);
  const isNew = !existsSync(out);
  await assertNotStillLoading(page, shot);
  await page.screenshot({ path: out, fullPage: false });
  logShot(shot, isNew, `detail: ${shot.rowText}${shot.tabHash ? ' #' + shot.tabHash : shot.tab ? ' tab:' + shot.tab : ''}`);
}

// Pick an option from a MUI Select.  MUI renders a hidden <input> plus a div
// that opens a portal-mounted listbox, so neither selectOption() nor a plain
// click on the visible text works -- the combobox has to be opened first and the
// option matched inside the portal.
async function selectMuiOption(page, label, option, inDialog = false, exact = false) {
  // Both steps go through clickWithRetry rather than a plain click.  A MUI
  // Select re-mounts its node when the field's options arrive (and again if it
  // flips between native and non-native), so a plain click can resolve the
  // combobox and then lose it: "element was detached from the DOM, retrying"
  // until the timeout, which is how child-host-create-windows failed a full
  // run while passing on either side of it.  clickWithRetry re-resolves the
  // locator each attempt and only clicks once the same node survives a settle
  // window -- the same treatment clickRowAction already gets.
  // `inDialog` looks only inside the open dialog: a page behind it can carry
  // the same label (the alert rules grid's "Condition column menu" button
  // matched "Condition" first, so the dialog's select was never opened).
  const scope = inDialog ? page.getByRole('dialog') : page;
  await clickWithRetry(
    page,
    // `exact`: the select whose own field label is exactly `label`, found
    // through its form control -- "Condition" must not match "Condition
    // Parameters (JSON)", and a Select whose InputLabel is not linked to it
    // (no labelId) has no accessible name for getByLabel to find.
    () =>
      exact
        ? scope
            .locator('.MuiFormControl-root')
            .filter({
              has: page.locator('label', {
                hasText: new RegExp(`^${label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$`),
              }),
            })
            .getByRole('combobox')
            .first()
        : scope.getByLabel(label, { exact: false }).first(),
    `selectMuiOption label "${label}"`,
  );
  // The listbox is portal-mounted, so it arrives a frame later and can be
  // re-keyed as the options settle -- the same race, one level down.
  await clickWithRetry(
    page,
    () => page.getByRole('option', { name: option, exact: false }).first(),
    `selectMuiOption option "${option}"`,
  );
}

// Open a page, then optionally drive one interaction before shooting:
//  - shot.clickRow: click the first table row containing that text (selects
//    it, e.g. a tenant on /tenants); runs after `tab`, before the clicks below.
//  - shot.clickButton: click a button by visible name (opens a dialog, e.g.
//    "New Metric" / "Upload Key" → the define/upload dialog).
//  - shot.clickRowAction: click an action IconButton in the FIRST data row of a
//    MUI DataGrid, selected by 1-based index within that row's actions cell
//    (e.g. the "Graph" or "Assignments" icon → the metric graph / key
//    assignments sub-view). DataGrid action cells have no accessible name, so we
//    target them positionally via the standard [data-field="actions"] cell.
//  - shot.selectOption / shot.thenClickButton: two MORE steps, run AFTER the
//    above, for a panel whose content only exists once a question has been
//    answered. The golden-host baseline diff is the case: it renders nothing
//    until a reference host is picked and Compare is pressed, so a shot that
//    stopped at the row action would document an empty form.
// Everything else mirrors captureRoute (viewport, goto, settle).
async function captureClick(page, shot, vp) {
  await page.setViewportSize(shot.viewport || vp);
  await gotoWithRetry(page, `${TARGET}${shot.route}`, {
    waitUntil: 'domcontentloaded',
    timeout: 60000,
  });
  await page.waitForTimeout(settleFor(shot));
  await prepareCards(page, shot);
  let detail = shot.route;
  // Select the tab BEFORE clicking anything: a panel on a non-default tab is
  // not in the DOM yet, so a click targeted at it would miss and the shot would
  // silently capture the default tab instead -- a screenshot that looks fine and
  // documents the wrong thing.
  if (shot.tab) {
    // selectTab, not getByRole('tab'): pages reached this way may use the nav
    // rail (buttons) rather than real tabs, and it already polls for a late
    // subtree instead of asking once.
    await selectTab(page, shot.tab, Boolean(shot.tabExact));
    await page.waitForTimeout(1000);
    detail += ` » tab "${shot.tab}"`;
  }
  // Select one row of a table by its text -- the Tenant Management list
  // opens a tenant's detail panel when its row is clicked (the row has no
  // button to target).
  if (shot.clickRow) {
    await clickWithRetry(
      page,
      () => page.getByRole('row').filter({ hasText: shot.clickRow }).first(),
      `clickRow "${shot.clickRow}"`,
    );
    await page.waitForTimeout(1000);
    detail += ` » row "${shot.clickRow}"`;
  }
  if (shot.clickButton) {
    await clickWithRetry(
      page,
      () => page.getByRole('button', { name: shot.clickButton, exact: false }).first(),
      `clickButton "${shot.clickButton}"`,
    );
    detail += ` » "${shot.clickButton}"`;
  }
  // A button inside one element, for a label several buttons on the page
  // share -- the Backups page has a "Change" for the transport and another
  // for each target's off-site copy.  `within` is a CSS selector; the first
  // element it matches is the one used.
  if (shot.clickButtonWithin) {
    const { within, button } = shot.clickButtonWithin;
    await clickWithRetry(
      page,
      () =>
        page.locator(within).first().getByRole('button', { name: button, exact: true }).first(),
      `clickButtonWithin "${button}" in ${within}`,
    );
    detail += ` » "${button}" in ${within}`;
  }
  // Feed a fixture file to a (hidden) <input type="file"> by its data-testid --
  // the asset-tag CSV import shows its dry run only once a file is chosen.
  // The path is relative to this directory, so the fixture lives in the repo.
  if (shot.uploadFile) {
    await page
      .getByTestId(shot.uploadFile.testId)
      .setInputFiles(join(__dir, shot.uploadFile.path), { timeout: 15000 });
    detail += ` » upload ${shot.uploadFile.path}`;
  }
  if (shot.clickRowAction) {
    const idx = shot.clickRowAction; // 1-based position within the actions cell
    await clickWithRetry(
      page,
      () =>
        page.locator('.MuiDataGrid-row [data-field="actions"] button').nth(idx - 1),
      `clickRowAction #${idx} on ${shot.route}`,
    );
    detail += ` » row action #${idx}`;
  }
  // A button in one table row, found by text in that row -- the Backups
  // hosts table is a plain MUI table (not a DataGrid), and every row has the
  // same buttons.  With `menu: true` the action lives in the row's "More"
  // menu (the Backups rows show one primary button and the rest there), so
  // the menu is opened first and the item picked from it.
  if (shot.clickInRow) {
    const { rowText, button, menu } = shot.clickInRow;
    const row = () => page.getByRole('row').filter({ hasText: rowText });
    if (menu) {
      await clickWithRetry(
        page,
        () => row().getByRole('button', { name: 'More', exact: false }).first(),
        `clickInRow "More" on "${rowText}"`,
      );
      await clickWithRetry(
        page,
        () => page.getByRole('menuitem', { name: button, exact: false }).first(),
        `menu item "${button}" on "${rowText}"`,
      );
    } else {
      await clickWithRetry(
        page,
        () => row().getByRole('button', { name: button, exact: false }).first(),
        `clickInRow "${button}" on "${rowText}"`,
      );
    }
    detail += ` » "${button}" on ${rowText}`;
  }
  if (shot.selectOption) {
    // The control lives inside the dialog the row action just opened, so it
    // cannot be targeted before that click has landed.
    await selectMuiOption(
      page,
      shot.selectOption.label,
      shot.selectOption.option,
      Boolean(shot.selectOption.inDialog),
      Boolean(shot.selectOption.exact),
    );
    detail += ` » ${shot.selectOption.label}="${shot.selectOption.option}"`;
    await page.waitForTimeout(500);
  }
  const steps = await interact(page, shot);
  if (steps === null) return 'skipped';
  detail += steps;
  // Let the dialog animate in / the sub-view load its data (samples, assignments).
  await page.waitForTimeout(shot.clickSettleMs || settleFor(shot) + 1500);
  if (!(await scrollIntoView(page, shot))) return 'skipped';
  const out = join(OUT_DIR, shot.out);
  const isNew = !existsSync(out);
  await assertNotStillLoading(page, shot);
  await page.screenshot({ path: out, fullPage: false });
  logShot(shot, isNew, detail);
}

async function captureReport(page, shot, vp) {
  await page.setViewportSize(shot.viewport || vp);
  await gotoWithRetry(page, `${TARGET}/reports`, {
    waitUntil: 'domcontentloaded',
    timeout: 60000,
  });
  await page.waitForTimeout(2000);
  // Reports are grouped into tabs (Hosts, Users, ...). Cards on a non-default tab
  // aren't in the DOM until that tab is selected, so switch first if specified.
  if (shot.tab) {
    await page.getByRole('tab', { name: shot.tab, exact: false }).first().click({ timeout: 15000 });
    await page.waitForTimeout(1000);
  }
  // Click the report card by its visible name, then the View action.
  const card = page.getByText(shot.reportName, { exact: false }).first();
  await card.click({ timeout: 15000 });
  await page.waitForTimeout(1000);
  // The viewer may expose a "View Report" button; click it if present.
  const viewBtn = page.getByRole('button', { name: /view report|view|preview/i }).first();
  if (await viewBtn.count()) {
    await viewBtn.click().catch(() => {});
  }
  await page.waitForTimeout(shotlist.settleMs || 3000);
  const out = join(OUT_DIR, shot.out);
  const isNew = !existsSync(out);
  await assertNotStillLoading(page, shot);
  await page.screenshot({ path: out, fullPage: false });
  logShot(shot, isNew, `report: ${shot.reportName}`);
}

async function main() {
  if (!PW) {
    console.error('ERROR: set SCREENSHOT_PW (a seeded user, e.g. from fixtures.json) or SCREENSHOT_ADMIN_PW.');
    process.exit(2);
  }
  const vp = { width: shotlist.viewportDefaults.width, height: shotlist.viewportDefaults.height };
  const browser = await chromium.launch();
  const context = await browser.newContext({
    viewport: vp,
    deviceScaleFactor: shotlist.viewportDefaults.deviceScaleFactor || 2,
    colorScheme: 'light',
  });
  // Opt-in trace: SCREENSHOT_TRACE=1 records a replayable timeline (DOM
  // snapshots per action, screencast, network) so a timeout can be watched
  // frame by frame rather than guessed at. Off by default -- it costs time and
  // tens of MB, which a green run should not pay.
  if (TRACE) {
    mkdirSync(DIAG_DIR, { recursive: true });
    await context.tracing.start({ screenshots: true, snapshots: true, sources: false });
  }

  const page = await context.newPage();

  console.log(`Capturing from ${TARGET} as ${USER} -> ${OUT_DIR}`);

  let ok = 0, fail = 0, skipped = 0;
  // Pre-auth shots (e.g. the login page) -- captured before we authenticate, on
  // the fresh unauthenticated page (after login the app redirects away from /login).
  for (const shot of shotlist.shots.filter((s) => s.type === 'login' && inTier(s))) {
    try {
      await page.setViewportSize(shot.viewport || vp);
      await page.goto(`${TARGET}${shot.route}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
      await page.waitForTimeout(settleFor(shot));
      const out = join(OUT_DIR, shot.out);
      const isNew = !existsSync(out);
      await assertNotStillLoading(page, shot);
      await page.screenshot({ path: out, fullPage: false });
      logShot(shot, isNew, `${shot.route}, pre-auth`);
      ok++;
    } catch (err) {
      console.error(`  ✗ ${shot.out}: ${err.message}`);
      await diagnose(page, shot, err);
      fail++;
    }
  }

  await login(page);

  for (const shot of shotlist.shots) {
    // Skip non-shot entries: `_note` doc objects (no `out`) and skip/login types.
    if (!shot.out || shot.type === 'skip' || shot.type === 'login') continue;
    if (!inTier(shot)) continue;
    try {
      let r;
      if (shot.type === 'report') r = await captureReport(page, shot, vp);
      else if (shot.type === 'detail') r = await captureDetail(page, shot, vp);
      else if (shot.type === 'click') r = await captureClick(page, shot, vp);
      else r = await captureRoute(page, shot, vp);
      if (r === 'skipped') skipped++;
      else ok++;
    } catch (err) {
      console.error(`  ✗ ${shot.out}: ${err.message}`);
      await diagnose(page, shot, err);
      fail++;
    }
  }
  if (TRACE) {
    const tracePath = join(DIAG_DIR, `trace-${TIER}.zip`);
    await context.tracing.stop({ path: tracePath }).catch(() => {});
    console.log(`\nTrace written: screenshots/diagnostics/trace-${TIER}.zip`);
    console.log(`View it with:  npx playwright show-trace ${tracePath}`);
  }
  await browser.close();
  const total = shotlist.shots.filter(s => s.out && s.type !== 'skip' && inTier(s)).length;
  console.log(
    `\nCaptured ${ok}/${total} ${TIER} screenshots (${fail} failed` +
    `${skipped ? `, ${skipped} skipped` : ''}).`
  );
  if (newCount) {
    console.log(`${GREEN}${newCount} new screenshot(s) generated this run (marked [new] above).${RESET}`);
  }
  process.exit(fail ? 1 : 0);
}

main();
