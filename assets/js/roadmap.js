/*
 * Copyright (c) 2024-2026 Bryan Everly
 * Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
 * See the LICENSE file in the project root for the full terms.
 *
 * Roadmap page: pick an edition on the left, see what it has and what is
 * coming for it on the right.  Each bullet names the lowest edition it lands
 * in; every edition includes the ones before it, so a bullet shows for its
 * own edition and every edition after it.  The choice is kept in the URL
 * (#enterprise) so a link can open the page on one edition.
 */
(function () {
    'use strict';

    var ORDER = ['community', 'professional', 'enterprise', 'saas'];

    function rank(edition) {
        return ORDER.indexOf(edition);
    }

    function nameOf(edition) {
        var button = document.querySelector('.roadmap-edition[data-edition="' + edition + '"]');
        return button ? button.textContent.trim() : edition;
    }

    function tag(item, edition, show) {
        var badge = item.querySelector('.roadmap-tag');
        if (!show) {
            if (badge) badge.remove();
            return;
        }
        if (!badge) {
            badge = document.createElement('span');
            badge.className = 'roadmap-tag roadmap-tag-' + edition;
            item.appendChild(badge);
        }
        badge.textContent = nameOf(edition);
    }

    function apply(selected) {
        var all = selected === 'all';
        document.querySelectorAll('.roadmap-edition').forEach(function (button) {
            button.setAttribute('aria-pressed', String(button.dataset.edition === selected));
        });
        document.querySelectorAll('.roadmap-available').forEach(function (card) {
            card.hidden = !all && card.dataset.editionCard !== selected;
        });
        document.querySelectorAll('.roadmap-card:not(.roadmap-available)').forEach(function (card) {
            var shown = 0;
            card.querySelectorAll('li[data-edition]').forEach(function (item) {
                var visible = all || rank(item.dataset.edition) <= rank(selected);
                item.hidden = !visible;
                // Name the edition when several are on screen, or when the
                // bullet comes from an edition below the one chosen.
                tag(item, item.dataset.edition, visible && (all || item.dataset.edition !== selected));
                if (visible) shown += 1;
            });
            card.hidden = shown === 0;
        });
        document.querySelectorAll('.roadmap-group').forEach(function (group) {
            group.hidden = !group.querySelector('.roadmap-card:not([hidden])');
        });
    }

    function current() {
        var wanted = window.location.hash.replace('#', '');
        return ORDER.indexOf(wanted) >= 0 ? wanted : 'all';
    }

    function init() {
        document.querySelectorAll('.roadmap-edition').forEach(function (button) {
            button.addEventListener('click', function () {
                var edition = button.dataset.edition;
                window.history.replaceState(null, '', edition === 'all' ? window.location.pathname : '#' + edition);
                apply(edition);
            });
        });
        window.addEventListener('hashchange', function () { apply(current()); });
        apply(current());
        // The edition names are translated after load: refresh the badges.
        document.addEventListener('i18n:applied', function () { apply(current()); });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
}());
