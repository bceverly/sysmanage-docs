// Copyright (c) 2024-2026 Bryan Everly
// Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
// See the LICENSE file in the project root for the full terms.

// The failure diagnostics of capture.mjs, in a module of their own (capture.mjs
// stays under the 1000-line limit).
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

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
export async function diagnose(page, shot, err, DIAG_DIR) {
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
