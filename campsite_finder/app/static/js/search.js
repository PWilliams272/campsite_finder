// Catalog search. Pure functions (no DOM) so they can be tested on their own.
var CatalogSearch = (function () {
    function normalize(text) {
        return String(text || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
            .replace(/['’]/g, '').replace(/[^a-z0-9]+/g, ' ').trim();
    }

    // Common words people leave out or abbreviate.
    const ALIASES = { nf: 'national forest', np: 'national park', mt: 'mount', cg: 'campground' };

    function tokens(query) {
        return normalize(query).split(' ').filter(Boolean)
            .flatMap(t => (ALIASES[t] ? ALIASES[t].split(' ') : [t]));
    }

    // Every query token must start some word of the text.
    function matches(haystack, queryTokens) {
        return queryTokens.every(t => haystack.indexOf(' ' + t) !== -1);
    }

    function prepare(campgrounds) {
        return campgrounds.filter(c => c.reservable).map(c => Object.assign({}, c, {
            _name: ' ' + normalize(c.name),
            _area: ' ' + normalize(c.area),
            _all: ' ' + normalize(c.name + ' ' + c.area + ' ' + c.state),
        }));
    }

    // A campground passes if any wanted type exists there. Unknown types pass.
    function hasType(campground, wanted) {
        if (!wanted.length || !campground.types) return true;
        return wanted.concat('other').some(t => campground.types[t] > 0);
    }

    // The state filter hides campgrounds; site types only grey them and sort
    // them last, so you can see what exists and why it won't match.
    function inScope(campground, options) {
        return !options.state || campground.state === options.state;
    }

    function matchingFirst(list, options) {
        const wanted = options.types || [];
        return list.sort((a, b) => hasType(b, wanted) - hasType(a, wanted));
    }

    function search(prepared, query, options) {
        options = options || {};
        const q = tokens(query);
        const pool = prepared.filter(c => inScope(c, options));
        if (!q.length) return { areas: [], campgrounds: [], total: 0 };

        const wanted = options.types || [];
        const byArea = new Map();
        pool.forEach(c => {
            if (!c.area || !matches(c._area, q)) return;
            const area = byArea.get(c.area) || { name: c.area, count: 0, matching: 0 };
            area.count += 1;
            area.matching += hasType(c, wanted) ? 1 : 0;
            byArea.set(c.area, area);
        });
        const areas = Array.from(byArea.values())
            .sort((a, b) => (b.matching > 0) - (a.matching > 0) || b.count - a.count || a.name.localeCompare(b.name));

        const phrase = ' ' + q.join(' ');
        const rank = c => (c._name.startsWith(phrase) ? 0 : matches(c._name, q) ? 1 : 2);
        const found = matchingFirst(pool.filter(c => matches(c._all, q))
            .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name)), options);
        return { areas: areas.slice(0, 8), campgrounds: found.slice(0, 50), total: found.length };
    }

    function inArea(prepared, area, options) {
        return matchingFirst(prepared.filter(c => c.area === area && inScope(c, options || {})), options || {});
    }

    function inBounds(prepared, bounds, options) {
        return matchingFirst(prepared.filter(c => c.lat && c.lon && inScope(c, options || {}) &&
            c.lat >= bounds.south && c.lat <= bounds.north && c.lon >= bounds.west && c.lon <= bounds.east), options || {});
    }

    function states(prepared) {
        return Array.from(new Set(prepared.map(c => c.state).filter(Boolean))).sort();
    }

    return { normalize, prepare, search, inArea, inBounds, states, hasType };
})();
if (typeof module !== 'undefined') module.exports = CatalogSearch;
