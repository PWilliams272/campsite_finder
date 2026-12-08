// Alert form: campground search and selection, filters, and saving.
const MAX_CAMPGROUNDS = 20;
const MAX_MAP_PINS = 300;

const searchInput = document.getElementById('campground-search');
const stateSelect = document.getElementById('state-filter');
const resultsDiv = document.getElementById('search-results');
const selectedDiv = document.getElementById('selected-campgrounds-list');
const countNote = document.getElementById('selected-count');

let catalog = [];
const selected = new Map(); // campground id -> name
let openArea = null;        // area whose campgrounds are listed
let mapList = null;         // campgrounds listed from the map view

function pill(label, onRemove) {
    const el = document.createElement('span');
    el.className = 'pill';
    const text = document.createElement('span');
    text.textContent = label;
    el.appendChild(text);
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'pill-remove';
    remove.setAttribute('aria-label', 'Remove ' + label);
    remove.textContent = '×';
    remove.onclick = onRemove;
    el.appendChild(remove);
    return el;
}

function element(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
}

function chosenTypes() {
    return Array.from(document.querySelectorAll('input[name="site-type"]:checked')).map(i => i.value);
}

function options() {
    return { state: stateSelect.value, types: chosenTypes() };
}

// False when the campground is known to have none of the ticked site types.
function matchesTypes(cg) {
    return !cg || CatalogSearch.hasType(cg, chosenTypes());
}

function noMatchText() {
    return 'No ' + chosenTypes().map(t => SITE_TYPE_LABELS[t]).join(' or ') + ' sites';
}

function typeSummary(cg) {
    if (!cg.types) return cg.sites ? `${cg.sites} site${cg.sites === 1 ? '' : 's'}` : '';
    return Object.keys(SITE_TYPE_LABELS).filter(t => cg.types[t])
        .map(t => SITE_TYPE_LABELS[t] + ' ' + cg.types[t]).join(' · ') || 'No bookable sites listed';
}

function setStatusNote(text) {
    resultsDiv.replaceChildren(element('p', 'result-note', text));
}

function toggle(cg) {
    if (selected.has(cg.id)) {
        selected.delete(cg.id);
    } else if (selected.size >= MAX_CAMPGROUNDS) {
        showStatus(`An alert can watch up to ${MAX_CAMPGROUNDS} campgrounds.`, 'danger');
        return;
    } else {
        selected.set(cg.id, cg.name);
    }
    CampsiteMap.setSelected(cg.id, selected.has(cg.id));
    renderSelected();
    renderResults(false);
}

function clearSelected() {
    const ids = Array.from(selected.keys());
    selected.clear();
    ids.forEach(id => CampsiteMap.setSelected(id, false));
    renderSelected();
    renderResults(false);
}

// Tells the availability panel that the selection, dates or filters changed.
function formChanged() {
    document.dispatchEvent(new Event('alert-form-changed'));
}

function renderSelected() {
    const byId = new Map(catalog.map(cg => [cg.id, cg]));
    let unmatched = 0;
    selectedDiv.replaceChildren(...Array.from(selected, ([id, name]) => {
        const el = pill(name, () => {
            selected.delete(id);
            CampsiteMap.setSelected(id, false);
            renderSelected();
            renderResults(false);
        });
        const info = detailsButton(id, name);
        info.textContent = 'ⓘ';
        el.insertBefore(info, el.lastChild);
        if (!matchesTypes(byId.get(id))) {
            el.classList.add('is-unmatched');
            el.title = noMatchText();
            unmatched += 1;
        }
        el.addEventListener('mouseenter', () => CampsiteMap.highlight(id));
        el.addEventListener('mouseleave', () => CampsiteMap.unhighlight(id, true));
        return el;
    }));
    countNote.textContent = selected.size ? `${selected.size} of ${MAX_CAMPGROUNDS} selected` +
        (unmatched ? ` · ${unmatched} greyed out: ${noMatchText().toLowerCase().replace('no ', 'no matching ')}` : '') : '';
    document.getElementById('clear-selected').hidden = !selected.size;
    formChanged();
}

function campgroundRow(cg) {
    const matched = matchesTypes(cg);
    const row = element('label', matched ? 'result-row' : 'result-row is-unmatched');
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.checked = selected.has(cg.id);
    box.addEventListener('change', () => { toggle(cg); box.checked = selected.has(cg.id); });
    const body = element('span', 'result-body');
    body.append(element('span', 'result-name', cg.name),
        element('span', 'result-meta', [cg.area, cg.state].filter(Boolean).join(' · ')),
        element('span', 'result-meta', typeSummary(cg)),
        element('span', 'result-meta', quickFacts(cg)));
    if (!matched) body.append(element('span', 'result-warning', noMatchText()));
    row.append(box, body, detailsButton(cg.id, cg.name));
    row.addEventListener('mouseenter', () => CampsiteMap.highlight(cg.id));
    row.addEventListener('mouseleave', () => CampsiteMap.unhighlight(cg.id, selected.has(cg.id)));
    return row;
}

// A tick box that adds or removes every listed campground with bookable sites.
function addAllBox(list, label, compact) {
    const usable = list.filter(cg => (!cg.types || Object.keys(cg.types).length) && matchesTypes(cg));
    const have = usable.filter(cg => selected.has(cg.id)).length;
    const missing = usable.length - have;
    const tooMany = selected.size + missing > MAX_CAMPGROUNDS;
    const wrap = element('label', 'add-all');
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.checked = usable.length > 0 && missing === 0;
    box.indeterminate = have > 0 && missing > 0;
    box.disabled = !usable.length || (tooMany && !have);
    box.setAttribute('aria-label', `${label} (${usable.length})`);
    box.addEventListener('change', () => {
        // Past the limit, a partly ticked box can only clear.
        const add = box.checked && !tooMany;
        usable.forEach(cg => {
            if (add) selected.set(cg.id, cg.name); else selected.delete(cg.id);
            CampsiteMap.setSelected(cg.id, add);
        });
        renderSelected();
        renderResults(false);
    });
    const text = element('span', 'result-body');
    text.append(element('span', 'result-name', compact ? label : `${label} (${usable.length})`));
    if (tooMany && !compact) text.append(element('span', 'result-meta',
        `An alert holds ${MAX_CAMPGROUNDS}. Narrow with filters or tick campgrounds one by one.`));
    wrap.append(box, text);
    return wrap;
}

function areaRow(area) {
    const row = element('div', area.matching ? 'result-row result-area' : 'result-row result-area is-unmatched');
    const inside = CatalogSearch.inArea(catalog, area.name, options());
    const open = element('button', 'area-open');
    open.type = 'button';
    const all = addAllBox(inside, 'All', true);
    const note = all.querySelector('input').disabled && inside.length > MAX_CAMPGROUNDS
        ? ` · over ${MAX_CAMPGROUNDS}, open to pick` : '';
    const some = area.matching < area.count ? ` · ${area.matching} with your site types` : '';
    open.append(element('span', 'result-name', area.name),
        element('span', 'result-meta', `${area.count} campground${area.count === 1 ? '' : 's'}${some}${note} →`));
    open.addEventListener('click', () => { openArea = area.name; mapList = null; renderResults(true); });
    row.append(all, open);
    return row;
}

function listHeader(title, backLabel) {
    const header = element('div', 'result-header');
    const back = element('button', 'btn btn-sm', backLabel);
    back.type = 'button';
    back.addEventListener('click', () => { openArea = null; mapList = null; renderResults(true); });
    header.append(back, element('strong', '', title));
    return header;
}

// Redraws the result list; `fit` also moves the map to the new results.
function renderResults(fit) {
    if (!catalog.length) return;
    let shown = [];
    const nodes = [];
    const scroll = resultsDiv.scrollTop;

    if (mapList) {
        shown = CatalogSearch.inBounds(catalog, mapList, options());
        nodes.push(listHeader(`${shown.length} in this map view`, 'Clear'));
        if (shown.length) nodes.push(addAllBox(shown, 'Add all in this view'));
        nodes.push(...shown.slice(0, 100).map(campgroundRow));
        if (shown.length > 100) nodes.push(element('p', 'result-note', 'Showing 100. Zoom in to narrow the list.'));
    } else if (openArea) {
        shown = CatalogSearch.inArea(catalog, openArea, options());
        nodes.push(listHeader(openArea, '← Back'));
        if (shown.length) nodes.push(addAllBox(shown, 'Add all'));
        nodes.push(...shown.map(campgroundRow));
        if (!shown.length) nodes.push(element('p', 'result-note', 'Nothing here matches those filters.'));
    } else {
        const found = CatalogSearch.search(catalog, searchInput.value, options());
        shown = found.campgrounds;
        if (found.areas.length) nodes.push(element('p', 'result-heading', 'Parks, forests and areas'), ...found.areas.map(areaRow));
        if (shown.length) nodes.push(element('p', 'result-heading', 'Campgrounds'), ...shown.map(campgroundRow));
        if (found.total > shown.length) nodes.push(element('p', 'result-note', `Showing ${shown.length} of ${found.total}. Type more to narrow.`));
        if (searchInput.value.trim() && !found.areas.length && !shown.length) nodes.push(element('p', 'result-note', 'No campgrounds match.'));
    }

    resultsDiv.replaceChildren(...nodes);
    resultsDiv.scrollTop = fit ? 0 : scroll;
    if (!fit) return;
    CampsiteMap.outlineArea(openArea);
    const pins = new Map(shown.slice(0, MAX_MAP_PINS).map(cg => [cg.id, cg]));
    catalog.filter(cg => selected.has(cg.id)).forEach(cg => pins.set(cg.id, cg));
    CampsiteMap.setCampgrounds(Array.from(pins.values()), selected, toggle, typeSummary, !mapList, matchesTypes);
}

// The result list closes on a click elsewhere or Escape, keeping the typed text.
// Only the list and the controls that drive it (and the details pop-up) count as inside.
const searchControls = [resultsDiv, searchInput.closest('.search-row'),
    document.querySelector('.search-actions')];
function showResults(show) { resultsDiv.hidden = !show; }
document.addEventListener('click', e => {
    // composedPath still includes rows that a click handler has just redrawn.
    const inside = e.composedPath().some(node => searchControls.includes(node) || node.tagName === 'DIALOG');
    if (!inside) showResults(false);
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') showResults(false); });
searchInput.addEventListener('focus', () => showResults(true));
searchInput.addEventListener('click', () => showResults(true));
stateSelect.addEventListener('focus', () => showResults(true));

searchInput.addEventListener('input', () => { openArea = null; mapList = null; showResults(true); renderResults(true); });
searchInput.addEventListener('keydown', e => { if (e.key === 'Enter') e.preventDefault(); });
stateSelect.addEventListener('change', () => renderResults(true));
document.querySelectorAll('input[name="site-type"]').forEach(i => i.addEventListener('change', () => {
    renderSelected();
    renderResults(true);
}));
document.getElementById('clear-selected').addEventListener('click', clearSelected);
document.getElementById('tents-required').addEventListener('change', formChanged);
document.getElementById('vehicle-length').addEventListener('input', formChanged);
document.getElementById('search-map-view').addEventListener('click', () => {
    openArea = null;
    mapList = CampsiteMap.bounds();
    showResults(true);
    renderResults(true);
});
document.getElementById('toggle-map').addEventListener('click', e => {
    const panel = document.querySelector('.map-panel');
    panel.dataset.view = 'map';
    const open = panel.classList.toggle('is-open');
    e.target.textContent = open ? 'Hide map' : 'Show map';
    if (open) { CampsiteMap.refresh(); renderResults(true); }
});

function loadCatalog() {
    setStatusNote('Loading campgrounds…');
    fetch(API_ENDPOINTS.catalog)
        .then(r => { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(data => {
            catalog = CatalogSearch.prepare(data.campgrounds || []);
            if (!catalog.length) { setStatusNote('The campground list has not been built yet.'); return; }
            CatalogSearch.states(catalog).forEach(state => stateSelect.add(new Option(state, state)));
            resultsDiv.replaceChildren();
            renderSelected();
            renderResults(true);
        })
        .catch(() => setStatusNote('Could not load campgrounds. Reload the page to try again.'));
}

// --- Email pillfield ---
let emailList = [];
const emailInput = document.getElementById('email-input');
const emailListDiv = document.getElementById('email-list');

emailInput.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') {
        e.preventDefault();
        const val = emailInput.value.trim();
        if (val && isValidEmail(val) && !emailList.includes(val)) {
            emailList.push(val);
            renderEmailList();
            emailInput.value = '';
        }
    }
});
function renderEmailList() {
    emailListDiv.innerHTML = '';
    emailList.forEach((email, idx) => {
        emailListDiv.appendChild(pill(email, () => {
            emailList.splice(idx, 1);
            renderEmailList();
        }));
    });
}
function isValidEmail(email) {
    return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);
}

// --- Segmented toggles (partial / tents-permitted) ---
function wireSegmented(id) {
    const el = document.getElementById(id);
    el.querySelectorAll('button').forEach(btn => {
        btn.addEventListener('click', () => {
            el.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', 'false'));
            btn.setAttribute('aria-pressed', 'true');
            el.dataset.checked = btn.dataset.value;
        });
    });
}
wireSegmented('partial-toggle');
function segmentedValue(id) {
    return document.getElementById(id).dataset.checked === 'true';
}

// --- Date range picker ---
let startDate = '';
let endDate = '';
const dateRangeInput = document.getElementById('date-range');
const picker = new Litepicker({
    element: dateRangeInput,
    singleMode: false,
    format: 'YYYY-MM-DD',
    tooltip: true,
    numberOfColumns: window.innerWidth > 640 ? 2 : 1,
    numberOfMonths: window.innerWidth > 640 ? 2 : 1,
    autoApply: true,
    tooltipText: totalDays => {
        if (!totalDays || totalDays <= 1) return '';
        const nights = totalDays - 1;
        return nights === 1 ? '1 night' : `${nights} nights`;
    },
    pluralize: (i, label) => {
        if (label === 'day') return i === 1 ? '1 night' : `${i} nights`;
        return `${i} ${label}${i > 1 ? 's' : ''}`;
    }
});
window.picker = picker;

function updateDateRangeInput(start, end) {
    startDate = start ? start.format('YYYY-MM-DD') : '';
    endDate = end ? end.format('YYYY-MM-DD') : '';
    if (start && end) {
        const nights = end.diff(start, 'days');
        dateRangeInput.value = `${startDate} to ${endDate} (${nights} night${nights === 1 ? '' : 's'})`;
    } else if (start) {
        dateRangeInput.value = startDate;
    } else {
        dateRangeInput.value = '';
    }
    formChanged();
}
picker.on('selected', (start, end) => updateDateRangeInput(start, end));
picker.on('hide', () => updateDateRangeInput(picker.getDate(), picker.getEndDate()));
dateRangeInput.addEventListener('input', () => {
    if (!dateRangeInput.value) { startDate = ''; endDate = ''; formChanged(); }
});

function showStatus(message, kind) {
    const box = document.createElement('div');
    box.className = `alert alert-${kind}`;
    box.textContent = message;
    document.getElementById('submit-status').replaceChildren(box);
}

// The saved format is {name: id}, so same-named campgrounds need telling apart.
function campgroundsByName() {
    const byName = {};
    selected.forEach((name, id) => {
        let key = name;
        if (key in byName) {
            const area = (catalog.find(c => c.id === id) || {}).area;
            key = area && !(`${name} (${area})` in byName) ? `${name} (${area})` : `${name} (${id})`;
        }
        byName[key] = id;
    });
    return byName;
}

// --- Submit ---
document.getElementById('campsite-form').addEventListener('submit', function (e) {
    e.preventDefault();

    const currentEmail = emailInput.value.trim();
    if (currentEmail && isValidEmail(currentEmail) && !emailList.includes(currentEmail)) {
        emailList.push(currentEmail);
        renderEmailList();
        emailInput.value = '';
    }
    if (emailList.length === 0) {
        showStatus('Please enter at least one valid email.', 'danger');
        emailInput.focus();
        return;
    }
    if (selected.size === 0) {
        showStatus('Please select at least one campground.', 'danger');
        return;
    }

    const configValue = {
        name: document.getElementById('user-name').value.trim(),
        start_date: startDate,
        end_date: endDate,
        campgrounds: campgroundsByName(),
        email_to: emailList,
        partial: segmentedValue('partial-toggle'),
        release_reminder: document.getElementById('release-reminder').checked,
        tents_permitted: document.getElementById('tents-required').checked,
        site_types: chosenTypes(),
        vehicle_length: document.getElementById('vehicle-length').value || null,
    };
    if (!EDIT_MODE) configValue.active = true;

    fetch(EDIT_MODE ? UPDATE_ENDPOINT : API_ENDPOINTS.addConfig, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ value: configValue })
    })
        .then(response => response.json().then(body => {
            if (!response.ok) throw new Error(body.error || 'Error saving alert.');
            return body;
        }))
        .then(body => showStatus(body.warning || 'Saved!', body.warning ? 'danger' : 'success'))
        .catch(err => showStatus(err instanceof SyntaxError ? 'Error saving alert.' : err.message, 'danger'));
});

// --- Startup and prepopulation (edit mode) ---
document.addEventListener('DOMContentLoaded', function () {
    CampsiteMap.init('campsite-map');
    if (EDIT_MODE && typeof PREPOP_CONFIG !== 'undefined') {
        Object.entries(PREPOP_CONFIG.campgrounds || {}).forEach(([name, id]) => selected.set(String(id), name));
        renderSelected();
        emailList = (PREPOP_CONFIG.email_to || []).slice();
        renderEmailList();
        if (PREPOP_CONFIG.start_date && PREPOP_CONFIG.end_date) {
            setTimeout(() => {
                picker.setDateRange(PREPOP_CONFIG.start_date, PREPOP_CONFIG.end_date);
                updateDateRangeInput(dayjs(PREPOP_CONFIG.start_date), dayjs(PREPOP_CONFIG.end_date));
            }, 200);
        }
    }
    loadCatalog();
});

// --- Delete (edit mode) ---
if (EDIT_MODE) {
    const deleteBtn = document.getElementById('deleteBtn');
    if (deleteBtn) {
        deleteBtn.addEventListener('click', function () {
            if (!confirm('Are you sure you want to delete this configuration? This action cannot be undone.')) return;
            fetch(DELETE_ENDPOINT, { method: 'POST', headers: { 'Content-Type': 'application/json' } })
                .then(response => {
                    if (response.ok) {
                        showStatus('Configuration deleted.', 'success');
                        document.getElementById('campsite-form').querySelectorAll('input,button,textarea,select').forEach(el => el.disabled = true);
                        setTimeout(() => { window.location.href = MAIN_PAGE_URL; }, 1200);
                    } else {
                        showStatus('Error deleting configuration.', 'danger');
                    }
                })
                .catch(() => showStatus('Error deleting configuration.', 'danger'));
        });
    }
}
