// Availability calendar: one row per selected campground, one column per night.
// Uses the form's current selection, dates and filters (see config_form.js).
(function () {
    const PADDING_DAYS = 3;
    const DEFAULT_NIGHTS = 14;
    const MAX_NIGHTS = 62;
    const card = document.getElementById('calendar-card');
    const table = document.getElementById('calendar-table');
    const note = document.getElementById('calendar-note');
    let run = 0; // a newer click abandons the older one

    const iso = d => d.format('YYYY-MM-DD');

    function windowFor() {
        const today = dayjs().startOf('day');
        let first = startDate ? dayjs(startDate).subtract(PADDING_DAYS, 'day') : today;
        if (first.isBefore(today)) first = today;
        let last = endDate ? dayjs(endDate).add(PADDING_DAYS, 'day') : first.add(DEFAULT_NIGHTS, 'day');
        const clipped = last.diff(first, 'day') > MAX_NIGHTS;
        if (clipped) last = first.add(MAX_NIGHTS, 'day');
        const days = [];
        for (let d = first; d.isBefore(last); d = d.add(1, 'day')) days.push(d);
        return { first, last, days, clipped };
    }

    function urlFor(id, span) {
        const query = new URLSearchParams({ start: iso(span.first), end: iso(span.last) });
        if (startDate && endDate) { query.set('from', startDate); query.set('to', endDate); }
        if (chosenTypes().length) query.set('types', chosenTypes().join(','));
        if (document.getElementById('tents-required').checked) query.set('tents', '1');
        const vehicle = document.getElementById('vehicle-length').value;
        if (vehicle) query.set('vehicle', vehicle);
        const base = API_ENDPOINTS.availabilityTemplate.replace('__ID__', id);
        return base + (base.includes('?') ? '&' : '?') + query;
    }

    const inStay = d => startDate && endDate && iso(d) >= startDate && iso(d) < endDate;

    function header(span) {
        const row = element('tr');
        row.append(element('th', 'calendar-name', 'Campground'));
        span.days.forEach(d => {
            const th = element('th', inStay(d) ? 'in-stay' : '');
            th.append(element('span', 'calendar-month', d.format('MMM')),
                element('span', '', d.format('D')),
                element('span', 'calendar-month', d.format('dd')));
            row.append(th);
        });
        return row;
    }

    function campgroundRow(id, name) {
        const row = element('tr');
        const head = element('th', 'calendar-name');
        const link = element('a', '', name);
        link.href = 'https://www.recreation.gov/camping/campgrounds/' + encodeURIComponent(id);
        link.target = '_blank';
        link.rel = 'noopener';
        head.append(link, element('span', 'calendar-sites', 'Loading…'), detailsButton(id, name));
        row.append(head);
        return row;
    }

    function fill(row, data, span) {
        const sites = row.querySelector('.calendar-sites');
        sites.textContent = data.sites ? `${data.sites} matching site${data.sites === 1 ? '' : 's'}` : 'No matching sites';
        const bookable = data.nights.some((n, i) => inStay(span.days[i]) && (n.state === 'open' || n.state === 'full'));
        if (data.sites && data.whole_stay !== null && bookable) {
            row.querySelector('.calendar-name').append(element('span',
                'calendar-sites' + (data.whole_stay ? ' calendar-whole' : ''),
                `${data.whole_stay} open for your whole stay`));
        }
        const text = { full: '0', unreleased: 'NYR', closed: '—' };
        data.nights.forEach((night, i) => {
            const state = data.sites ? night.state : 'closed';
            const cell = element('td', `is-${state}${inStay(span.days[i]) ? ' in-stay' : ''}`,
                state === 'open' ? String(night.available) : text[state]);
            row.append(cell);
        });
    }

    // On narrow screens, start with your own dates in view, not the days before.
    function scrollToStay() {
        const first = table.querySelector('th.in-stay');
        const pane = table.parentElement;
        const name = table.querySelector('th.calendar-name');
        pane.scrollLeft = 0;
        if (first && first.offsetLeft + first.offsetWidth * 3 > pane.clientWidth) {
            pane.scrollLeft = first.offsetLeft - name.offsetWidth;
        }
    }

    // Says plainly when nothing can be booked, and why if recreation.gov does.
    async function addTripNotes(id, row, data, span) {
        const name = row.querySelector('.calendar-name');
        const warn = text => name.append(element('span', 'calendar-warning', text));
        const stay = data.nights.filter((_, i) => inStay(span.days[i]));
        const nights = stay.length ? stay : data.nights;
        const when = stay.length ? 'your dates' : 'these dates';
        if (data.sites && nights.every(n => n.state === 'closed')) warn(`Not open for booking on ${when}`);
        const unreleased = data.sites && nights.every(n => n.state === 'unreleased');
        if (!startDate || !endDate) { if (unreleased) warn(`Not released yet for ${when}`); return; }
        try {
            const response = await fetch(campgroundUrl(id));
            if (!response.ok) return;
            const trip = (await response.json()).trip || {};
            if (trip.release) warn(releaseText(trip.release));
            else if (unreleased) warn(`Not released yet for ${when}`);
            (trip.closures || []).forEach(c => warn(closureText(c)));
        } catch (err) { /* notes are a bonus; the counts are already shown */ }
    }

    async function show() {
        card.hidden = false;
        if (!selected.size) { table.replaceChildren(); note.textContent = 'Select at least one campground first.'; return; }
        const mine = ++run;
        const span = windowFor();
        const rows = Array.from(selected, ([id, name]) => ({ id, row: campgroundRow(id, name) }));
        table.replaceChildren(header(span), ...rows.map(r => r.row));
        card.scrollIntoView({ behavior: 'smooth', block: 'start' });
        scrollToStay();
        // One campground at a time, to stay within recreation.gov's limits.
        for (let i = 0; i < rows.length; i++) {
            note.textContent = `Loading ${i + 1} of ${rows.length}…`;
            const { id, row } = rows[i];
            try {
                const response = await fetch(urlFor(id, span));
                const data = await response.json();
                if (!response.ok) throw new Error(data.error || 'Could not load availability.');
                if (mine !== run) return;
                fill(row, data, span);
                await addTripNotes(id, row, data, span);
            } catch (err) {
                if (mine !== run) return;
                row.querySelector('.calendar-sites').textContent =
                    err instanceof SyntaxError ? 'Could not load availability.' : err.message;
            }
        }
        note.textContent = `As of ${dayjs().format('h:mm A')}.` +
            (span.clipped ? ` Showing the first ${MAX_NIGHTS} nights.` : '') +
            (startDate ? '' : ' Pick a date range to see other nights.');
    }

    document.getElementById('show-calendar').addEventListener('click', show);
})();
