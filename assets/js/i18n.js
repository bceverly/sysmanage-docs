// Copyright (c) 2024-2026 Bryan Everly
// Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
// See the LICENSE file in the project root for the full terms.

// SysManage Documentation Site - Internationalization System

class I18n {
    constructor() {
        this.languages = {
            'en': { name: 'English', rtl: false },
            'es': { name: 'Español', rtl: false },
            'fr': { name: 'Français', rtl: false },
            'de': { name: 'Deutsch', rtl: false },
            'it': { name: 'Italiano', rtl: false },
            'pt': { name: 'Português', rtl: false },
            'nl': { name: 'Nederlands', rtl: false },
            'ja': { name: '日本語', rtl: false },
            'zh_CN': { name: '简体中文', rtl: false },
            'zh_TW': { name: '繁體中文', rtl: false },
            'ko': { name: '한국어', rtl: false },
            'ru': { name: 'Русский', rtl: false },
            'ar': { name: 'العربية', rtl: true },
            'hi': { name: 'हिन्दी', rtl: false }
        };

        this.currentLanguage = this.detectLanguage();
        this.translations = {};
        this.loadedLanguages = new Set();
        // Don't call init() in constructor - it will be called after DOM is ready
    }

    detectLanguage() {
        // Check localStorage first
        const saved = localStorage.getItem('sysmanage-docs-language');
        if (saved && this.languages[saved]) {
            return saved;
        }

        // Check browser language
        const browserLang = navigator.language || navigator.userLanguage;
        const langCode = browserLang.toLowerCase();

        // Direct match
        if (this.languages[langCode]) {
            return langCode;
        }

        // Handle variants (e.g., en-US -> en)
        const primaryLang = langCode.split('-')[0];
        if (this.languages[primaryLang]) {
            return primaryLang;
        }

        // Handle Chinese variants
        if (langCode.includes('zh')) {
            if (langCode.includes('tw') || langCode.includes('hk') || langCode.includes('mo')) {
                return 'zh_TW';
            }
            return 'zh_CN';
        }

        // Default to English
        return 'en';
    }

    async init() {
        await this.loadLanguage(this.currentLanguage);
        this.createLanguageSwitcher();
        this.applyLanguage();
        this.updateDirection();
    }

    async loadLanguage(langCode) {
        if (this.loadedLanguages.has(langCode)) {
            return;
        }

        try {
            // Determine the relative path back to the site root, for ANY page
            // depth -- not just /docs/. (The old code only handled /docs/, so
            // pages like /roadmap/ fetched /roadmap/assets/locales/*.json → 404
            // → every string fell back to its raw key.)
            //
            // Depth = number of directory levels below root. A path ending in
            // '/' is a directory (index.html); a path ending in a filename
            // (contains a dot in the last segment) does not count that segment.
            const path = window.location.pathname;
            const segments = path.split('/').filter(Boolean);
            const lastIsFile =
                segments.length > 0 && segments[segments.length - 1].includes('.');
            const depth = lastIsFile ? segments.length - 1 : segments.length;
            const basePath = '../'.repeat(depth);

            const response = await fetch(`${basePath}assets/locales/${langCode}.json`);
            if (response.ok) {
                const translations = await response.json();
                this.translations[langCode] = translations;
                this.loadedLanguages.add(langCode);
            } else {
                console.warn(`Failed to load translations for ${langCode}`);
                // Fallback to English if not already loaded
                if (langCode !== 'en' && !this.loadedLanguages.has('en')) {
                    await this.loadLanguage('en');
                }
            }
        } catch (error) {
            console.error('Error loading language %s:', langCode, error);
        }
    }

    createLanguageSwitcher() {
        const headers = document.querySelectorAll('.site-header .nav-menu');

        headers.forEach(header => {
            // Remove existing language switcher
            const existing = header.querySelector('.language-switcher');
            if (existing) {
                existing.remove();
            }

            const switcher = document.createElement('div');
            switcher.className = 'language-switcher';

            const currentLang = this.languages[this.currentLanguage];
            const button = document.createElement('button');
            button.className = 'language-button';
            button.innerHTML = `<span class="language-icon">🌐</span><span>${currentLang.name}</span>`;

            const dropdown = document.createElement('div');
            dropdown.className = 'language-dropdown';

            Object.entries(this.languages).forEach(([code, lang]) => {
                const option = document.createElement('a');
                option.href = '#';
                option.className = 'language-option';
                if (code === this.currentLanguage) {
                    option.classList.add('active');
                }

                option.innerHTML = `
                    <span class="language-name">${lang.name}</span>
                    <span class="language-code">${code}</span>
                `;

                option.addEventListener('click', (e) => {
                    e.preventDefault();
                    this.changeLanguage(code);
                    dropdown.classList.remove('show');
                    button.classList.remove('open');
                });

                dropdown.appendChild(option);
            });

            button.addEventListener('click', (e) => {
                e.stopPropagation();
                dropdown.classList.toggle('show');
                button.classList.toggle('open');
            });

            switcher.appendChild(button);
            switcher.appendChild(dropdown);
            header.appendChild(switcher);
        });

        // Close dropdown when clicking outside
        document.addEventListener('click', () => {
            document.querySelectorAll('.language-dropdown').forEach(dropdown => {
                dropdown.classList.remove('show');
            });
            document.querySelectorAll('.language-button').forEach(button => {
                button.classList.remove('open');
            });
        });
    }

    async changeLanguage(langCode) {
        if (langCode === this.currentLanguage) return;

        await this.loadLanguage(langCode);
        this.currentLanguage = langCode;
        localStorage.setItem('sysmanage-docs-language', langCode);

        this.applyLanguage();
        this.updateDirection();
        this.updateLanguageSwitcher();
    }

    updateLanguageSwitcher() {
        const buttons = document.querySelectorAll('.language-button');
        const currentLang = this.languages[this.currentLanguage];

        buttons.forEach(button => {
            button.innerHTML = `<span class="language-icon">🌐</span><span>${currentLang.name}</span>`;
        });

        // Update active state in dropdowns
        document.querySelectorAll('.language-option').forEach(option => {
            option.classList.remove('active');
            const code = option.querySelector('.language-code').textContent;
            if (code === this.currentLanguage) {
                option.classList.add('active');
            }
        });
    }

    updateDirection() {
        const isRTL = this.languages[this.currentLanguage].rtl;
        document.documentElement.setAttribute('dir', isRTL ? 'rtl' : 'ltr');
        document.documentElement.setAttribute('lang', this.currentLanguage);
    }

    // True when a translation carries an HTML tag (<strong>, </code>, <a …>) or
    // a character-reference entity (&amp;, &mdash;, &#8594;, &#x2192;).  Many
    // first-party strings in the locale JSON legitimately contain markup; setting
    // such a string via textContent leaks the raw tags/entities into the page, so
    // we detect markup and render via innerHTML instead.
    static containsMarkup(str) {
        return (
            typeof str === 'string' &&
            /<\/?[a-z][\s\S]*?>|&(?:#\d+|#x[0-9a-f]+|[a-z][a-z0-9]*);/i.test(str)
        );
    }

    // Translations are machine-generated (an LLM translation service) and are
    // rendered as HTML, so a value must never be able to carry script.  Found
    // 2026-10-02: ar.json held raw model output ("<tool_call>... Correction
    // Needed!") in a translation.  Only the markup our own strings use is
    // kept; anything else is unwrapped to its text, script-capable elements
    // are dropped with their content, and links may only point to http(s),
    // mailto or this site.  MITRE "Lucky 13" #2 (XSS, CWE-79); the same
    // allow-list is enforced on the locale files by scripts/lucky13_check.py.
    static sanitizeHtml(html) {
        const allowedTags = new Set(['A', 'B', 'BR', 'CODE', 'DIV', 'EM', 'I', 'KBD', 'LI', 'OL',
            'P', 'PRE', 'SMALL', 'SPAN', 'STRONG', 'SUB', 'SUP', 'UL']);
        const droppedTags = new Set(['SCRIPT', 'STYLE', 'IFRAME', 'OBJECT', 'EMBED', 'TEMPLATE',
            'NOSCRIPT', 'SVG', 'MATH', 'LINK', 'META', 'BASE', 'FORM', 'INPUT', 'BUTTON', 'TEXTAREA']);
        const allowedAttrs = new Set(['href', 'class', 'target', 'rel', 'title']);
        const ELEMENT_NODE = 1;
        const COMMENT_NODE = 8;
        // A <template>'s content is inert: nothing in it loads or runs.
        const template = document.createElement('template');
        template.innerHTML = html;
        const clean = (parent) => {
            Array.from(parent.childNodes).forEach((node) => {
                if (node.nodeType === COMMENT_NODE) {
                    node.remove();
                    return;
                }
                if (node.nodeType !== ELEMENT_NODE) {
                    return;
                }
                if (droppedTags.has(node.tagName)) {
                    node.remove();
                    return;
                }
                clean(node);
                if (!allowedTags.has(node.tagName)) {
                    node.replaceWith(...node.childNodes);
                    return;
                }
                Array.from(node.attributes).forEach((attr) => {
                    const name = attr.name.toLowerCase();
                    const value = attr.value.trim();
                    const badHref = name === 'href' &&
                        /^[a-z][a-z0-9+.-]*:/i.test(value) && !/^(https?|mailto):/i.test(value);
                    if (!allowedAttrs.has(name) || badHref) {
                        node.removeAttribute(attr.name);
                    }
                });
                if (node.getAttribute('target') === '_blank') {
                    node.setAttribute('rel', 'noopener noreferrer');
                }
            });
        };
        clean(template.content);
        return template.content;
    }

    // Re-insert inline markup that was lifted out of a translatable string.
    //
    // A sentence carrying <code>/<strong>/<em> MID-SENTENCE is rejected by the
    // translation service far more often than the same prose without it: the
    // service guards token integrity and reports `fallback:placeholders` when
    // the model fails to reproduce the tags.  Measured on this repo: after the
    // list-item markup was lifted out, every remaining untranslated string --
    // 28 keys, 109 values -- still carried inline markup, and NO pure-prose
    // string was left untranslated.  Half of those carry a single tag, so it is
    // not only the dense ones.
    //
    // The tags cannot simply be split into sibling spans, because word order
    // differs per language and the fragments would be reassembled wrongly.  So
    // the locale value carries {{c1}}, {{c2}} … instead and the markup is put
    // back HERE, from the element's own children.  Placeholders survive
    // translation where tags do not -- that is exactly what the service
    // protects.
    //
    // Cached on first use because applyLanguage() overwrites innerHTML: after
    // the first language switch the original children are gone.
    static inlineParts(element) {
        if (!element.__i18nInlineParts) {
            element.__i18nInlineParts = Array.from(
                element.querySelectorAll('code, strong, em')
            ).map(node => node.outerHTML);
        }
        return element.__i18nInlineParts;
    }

    // Substitute {{cN}} with the Nth inline element.  Strings without a {{cN}}
    // token are returned untouched, so this cannot affect any existing key --
    // note the digits are required, which is what keeps it clear of the
    // pre-existing {{count}} interpolation.
    static fillInlineParts(translation, element) {
        if (typeof translation !== 'string' || !/\{\{c\d+\}\}/.test(translation)) {
            return translation;
        }
        const parts = I18n.inlineParts(element);
        return translation.replace(/\{\{c(\d+)\}\}/g, (token, n) => {
            const part = parts[Number(n) - 1];
            // Leave the token visible rather than silently deleting content if
            // a translation invents an index we have no markup for.
            return part === undefined ? token : part;
        });
    }

    // What the page itself says, kept before the first translation replaces
    // it: a string not translated yet in the reader's language (still
    // "[TODO]") shows this English, never the marker or the key.  Only the
    // reader's language file is fetched, so this is the English at hand.
    // Copies of the element's own nodes, never parsed from text.
    static original(element) {
        if (!element.__i18nOriginal) {
            const attr = element.getAttribute('data-i18n-attr');
            element.__i18nOriginal = attr
                ? { attr, value: element.getAttribute(attr) }
                : { nodes: Array.from(element.childNodes, node => node.cloneNode(true)) };
        }
        return element.__i18nOriginal;
    }

    static restoreOriginal(element) {
        const original = I18n.original(element);
        if (original.attr) {
            if (original.value !== null) element.setAttribute(original.attr, original.value);
        } else {
            element.replaceChildren(...original.nodes.map(node => node.cloneNode(true)));
        }
    }

    applyLanguage() {
        const elements = document.querySelectorAll('[data-i18n]');
        elements.forEach(element => {
            const key = element.getAttribute('data-i18n');
            I18n.original(element);
            I18n.inlineParts(element);
            const found = this.lookup(key);
            if (found === undefined) {
                I18n.restoreOriginal(element);
                return;
            }
            const translation = I18n.fillInlineParts(found, element);

            if (element.hasAttribute('data-i18n-attr')) {
                const attr = element.getAttribute('data-i18n-attr');
                element.setAttribute(attr, translation);
            } else if (
                element.hasAttribute('data-i18n-html') ||
                I18n.containsMarkup(translation)
            ) {
                // Render as HTML when the string carries tags/entities.  The
                // explicit data-i18n-html attribute still forces this for any
                // string the heuristic might miss.
                element.replaceChildren(I18n.sanitizeHtml(translation));
            } else {
                element.textContent = translation;
            }
        });

        // Update placeholders
        const placeholderElements = document.querySelectorAll('[data-i18n-placeholder]');
        placeholderElements.forEach(element => {
            const key = element.getAttribute('data-i18n-placeholder');
            if (element.__i18nPlaceholder === undefined) {
                element.__i18nPlaceholder = element.getAttribute('placeholder');
            }
            const found = this.lookup(key);
            const translation = found !== undefined ? found : element.__i18nPlaceholder;
            if (translation !== null) element.setAttribute('placeholder', translation);
        });

        // Update document title
        const titleKey = document.documentElement.getAttribute('data-i18n-title');
        if (titleKey) {
            if (this.originalTitle === undefined) this.originalTitle = document.title;
            const found = this.lookup(titleKey);
            document.title = found !== undefined ? found : this.originalTitle;
        }
        // Pages that build text from translated elements (the roadmap's
        // edition badges) refresh themselves on this.
        document.dispatchEvent(new CustomEvent('i18n:applied'));
    }

    t(key, params = {}) {
        const langTranslations = this.translations[this.currentLanguage] || {};
        const fallbackTranslations = this.translations['en'] || {};

        let translation = this.lookup(key, langTranslations, fallbackTranslations);
        if (translation === undefined) translation = key;

        // Replace parameters
        Object.entries(params).forEach(([param, value]) => {
            translation = translation.replace(`{{${param}}}`, value);
        });

        return translation;
    }

    /** The reader's translation of ``key``, else English when it is loaded,
     * else undefined.  A value still marked "[TODO]" is not translated yet:
     * a page may be published before every language has caught up. */
    lookup(key, own = this.translations[this.currentLanguage] || {},
        english = this.translations['en'] || {}) {
        const mine = I18n.translated(this.getNestedValue(own, key));
        if (typeof mine === 'string' && mine) return mine;
        const fallback = I18n.translated(this.getNestedValue(english, key));
        return typeof fallback === 'string' && fallback ? fallback : undefined;
    }

    static translated(value) {
        return typeof value === 'string' && value.startsWith('[TODO]') ? undefined : value;
    }

    getNestedValue(obj, path) {
        return path.split('.').reduce((current, key) => {
            return current && current[key];
        }, obj);
    }

    // Helper method for dynamic content
    translate(key, params = {}) {
        return this.t(key, params);
    }
}

// Initialize i18n system when DOM is ready
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', async () => {
        window.i18n = new I18n();
        await window.i18n.init();
    });
} else {
    // DOM is already loaded
    window.i18n = new I18n();
    window.i18n.init();
}

// Export for use in other scripts
if (typeof module !== 'undefined' && module.exports) {
    module.exports = I18n;
}