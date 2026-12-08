// The "Details" panel for one campground, and shared formatting for it.
const dialog = document.getElementById('campground-dialog');

function priceText(cg) {
    if (!cg.price) return '';
    const [low, high] = cg.price;
    return low === high ? `$${high} a night` : `$${low}–$${high} a night`;
}

function ratingText(cg) {
    return cg.rating ? `★ ${cg.rating} (${cg.ratings.toLocaleString()})` : '';
}

function quickFacts(cg) {
    return [ratingText(cg), priceText(cg)].filter(Boolean).join(' · ');
}

function campgroundUrl(id) {
    const base = API_ENDPOINTS.campgroundTemplate.replace('__ID__', id);
    if (!startDate || !endDate) return base;
    return base + (base.includes('?') ? '&' : '?') + new URLSearchParams({ from: startDate, to: endDate });
}

function releaseText(release) {
    const when = new Intl.DateTimeFormat('en-US', {
        weekday: 'short', month: 'short', day: 'numeric', year: 'numeric',
        hour: 'numeric', minute: '2-digit', timeZoneName: 'short'
    }).format(new Date(release.opens));
    return `Booking for your dates is expected to open ${when}` + (release.estimated ? ' (estimated)' : '') + '.';
}

function closureText(c) {
    const show = d => dayjs(d).format('MMM D, YYYY');
    return `${show(c.start)} – ${show(c.end)}: ${c.text}`;
}

function detailsButton(id, name) {
    const button = element('button', 'details-link', 'Details');
    button.type = 'button';
    button.setAttribute('aria-label', 'Details for ' + name);
    button.addEventListener('click', e => { e.preventDefault(); openDetails(id, name); });
    return button;
}

function section(title, ...lines) {
    const box = element('div', 'detail-section');
    box.append(element('h3', '', title), ...lines.map(t => element('p', '', t)));
    return box;
}

function detailBody(info, cg) {
    const nodes = [];
    const trip = info.trip || {};
    const warnings = (trip.release ? [releaseText(trip.release)] : []).concat((trip.closures || []).map(closureText));
    if (warnings.length) {
        const box = section('For your dates', ...warnings);
        box.classList.add('detail-warning');
        nodes.push(box);
    }
    const listed = items => items.length ? items.join(', ') : 'Not listed';
    const facts = element('dl', 'detail-facts');
    [['Toilets', listed(info.toilets)], ['Drinking water', listed(info.water)], ['Showers', listed(info.showers)],
        ['Hookups', listed(info.hookups)], ['Dump station', info.dump_station.length ? 'Yes' : 'Not listed'],
        ['Cell signal', cg.cell ? `${cg.cell} of 4, rated by visitors` : 'Not rated'],
        ['Longest stay', info.max_stay ? `${info.max_stay} nights` : 'Not listed'],
        ['Phone', info.phone || 'Not listed']]
        .forEach(([k, v]) => facts.append(element('dt', '', k), element('dd', '', v)));
    nodes.push(facts);
    const others = (info.closures || []).filter(c => c.end >= dayjs().format('YYYY-MM-DD'));
    if (others.length) nodes.push(section('Listed closures', ...others.map(closureText)));
    if (info.notices.length) nodes.push(section('Notices', ...info.notices));
    if (info.overview) nodes.push(section('About', info.overview));
    if (info.cancellation) nodes.push(section('Cancellation', info.cancellation));
    if (info.amenities.length) nodes.push(section('All listed amenities', info.amenities.join(', ')));
    return nodes;
}

function openDetails(id, name) {
    const cg = catalog.find(c => c.id === id) || {};
    const close = element('button', 'btn btn-sm', 'Close');
    close.type = 'button';
    close.addEventListener('click', () => dialog.close());
    const head = element('div', 'detail-head');
    const title = element('h2', 'card-title', name);
    title.id = 'dialog-title';
    head.append(title, close);
    const body = element('div');
    body.append(element('p', 'result-note', 'Loading…'));
    const link = element('a', 'btn btn-primary', 'Open on recreation.gov');
    link.href = 'https://www.recreation.gov/camping/campgrounds/' + encodeURIComponent(id);
    link.target = '_blank';
    link.rel = 'noopener';

    const content = [head];
    if (cg.photo) {
        const photo = element('img', 'detail-photo');
        photo.src = cg.photo;
        photo.alt = '';
        photo.addEventListener('error', () => photo.remove());
        content.push(photo);
    }
    content.push(element('p', 'section-note', [cg.area, cg.state].filter(Boolean).join(' · ')),
        element('p', 'detail-quick', [quickFacts(cg), typeSummary(cg)].filter(Boolean).join(' · ')), body, link);
    dialog.replaceChildren(...content);
    dialog.dataset.id = id;
    dialog.showModal();
    dialog.scrollTop = 0;

    fetch(campgroundUrl(id))
        .then(r => r.json().then(data => { if (!r.ok) throw new Error(data.error); return data; }))
        .then(info => { if (dialog.dataset.id === id) body.replaceChildren(...detailBody(info, cg)); })
        .catch(() => body.replaceChildren(element('p', 'result-note', 'Could not load details.')));
}

dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
