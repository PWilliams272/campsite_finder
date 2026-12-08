// Availability calendar: one row per selected campground, one column per night.
// Loads in the background as the selection, dates and filters change, so it is
// usually ready when opened (see config_form.js for the form's state).
(function () {
    const PADDING_DAYS = 3;
    const DEFAULT_NIGHTS = 14;
    const MAX_NIGHTS = 62;
    const FRESH_MS = 2 * 60 * 1000;
    // recreation.gov allows limited requests, shared with the alert checker.
    const PAUSE_MS = 1200;
    const panel = document.querySelector('.map-panel');
    const fab = document.getElementById('availability-fab');
    const badge = document.getElementById('calendar-badge');
    const showButton = document.getElementById('show-availability');
    const cache = new Map(); // url -> { at, promise }
    const table = document.getElementById('calendar-table');
    const note = document.getElementById('calendar-note');
    let run = 0;   // a newer change abandons the older load
    let timer = null;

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
        return data.sites > 0 && data.nights.some((n, i) => n.state === 'open' && (!startDate || inStay(span.days[i])));
    }

    // On narrow screens, start with your own dates in view, not the days before.
    function scrollToStay() {
        const first = table.querySelector('th.in-stay');
        const pane = table.parentElement;
        const name = table.querySelector('th.calendar-name');
        if (!name) return;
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
            const trip = (await load(campgroundUrl(id))).trip || {};
            if (trip.release) warn(releaseText(trip.release));
            else if (unreleased) warn(`Not released yet for ${when}`);
            (trip.closures || []).forEach(c => warn(closureText(c)));
        } catch (err) { /* notes are a bonus; the counts are already shown */ }
    }

    const isFresh = url => cache.has(url) && Date.now() - cache.get(url).at < FRESH_MS;

    function load(url) {
        if (!isFresh(url)) {
            const promise = fetch(url).then(async response => {
                const data = await response.json();
                if (!response.ok) throw new Error(data.error || 'Could not load availability.');
                return data;
            });
            promise.catch(() => cache.delete(url)); // retry next time
            cache.set(url, { at: Date.now(), promise });
        }
        return cache.get(url).promise;
    }

    function setSummary(open, done) {
        const total = selected.size;
        badge.textContent = !total ? '' : done < total ? '…' : `${open} open`;
        fab.hidden = !total;
        const status = !total ? '' : done < total ? ` · checking ${done} of ${total}` : ` · ${open} of ${total} open`;
        fab.textContent = 'Availability' + status;
        showButton.textContent = 'Show availability' + status;
    }

    async function refresh() {
        const mine = ++run;
        if (!selected.size) {
            table.replaceChildren();
            note.textContent = 'Select campgrounds to see what is open.';
            setSummary(0, 0);
            return;
        }
        const span = windowFor();
        const rows = Array.from(selected, ([id, name]) => ({ id, row: campgroundRow(id, name) }));
        table.replaceChildren(header(span), ...rows.map(r => r.row));
        scrollToStay();
        let open = 0;
        // One campground at a time, pausing only when something was really requested.
        for (let i = 0; i < rows.length; i++) {
            setSummary(open, i);
            note.textContent = `Loading ${i + 1} of ${rows.length}…`;
            const { id, row } = rows[i];
            const url = urlFor(id, span);
            const requested = !isFresh(url);
            try {
                const data = await load(url);
                if (mine !== run) return;
                if (fill(row, data, span)) open += 1;
                await addTripNotes(id, row, data, span);
            } catch (err) {
                if (mine !== run) return;
                row.querySelector('.calendar-sites').textContent =
                    err instanceof SyntaxError ? 'Could not load availability.' : err.message;
            }
            if (requested && i < rows.length - 1) await new Promise(done => setTimeout(done, PAUSE_MS));
            if (mine !== run) return;
        }
        setSummary(open, rows.length);
        note.textContent = `As of ${dayjs().format('h:mm A')}.` +
            (span.clipped ? ` Showing the first ${MAX_NIGHTS} nights.` : '') +
            (startDate ? '' : ' Pick a date range to see other nights.');
    }

    // Waits for a pause in clicking before asking recreation.gov for anything.
    function schedule() {
        run += 1;
        clearTimeout(timer);
        timer = setTimeout(refresh, 700);
    }

    function view(name) {
        panel.dataset.view = name;
        document.getElementById('tab-map').setAttribute('aria-selected', String(name === 'map'));
        document.getElementById('tab-calendar').setAttribute('aria-selected', String(name === 'calendar'));
        if (name === 'map') { CampsiteMap.refresh(); return; }
        scrollToStay();
        // Reload anything that has gone stale since it was fetched.
        const span = windowFor();
        if (Array.from(selected.keys()).some(id => !isFresh(urlFor(id, span)))) schedule();
    }

    function closeSheet() {
        panel.classList.remove('is-sheet');
        view('map');
    }

    document.getElementById('tab-map').addEventListener('click', () => view('map'));
    document.getElementById('tab-calendar').addEventListener('click', () => view('calendar'));
    document.getElementById('panel-close').addEventListener('click', closeSheet);
    // Beside the form the panel is already on screen, so draw the eye to it;
    // on narrow screens it opens over the whole page.
    function openCalendar() {
        if (window.matchMedia('(max-width: 900px)').matches) panel.classList.add('is-sheet');
        view('calendar');
        panel.classList.remove('is-flashing');
        void panel.offsetWidth; // restart the animation on repeat clicks
        panel.classList.add('is-flashing');
        panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
    fab.addEventListener('click', openCalendar);
    showButton.addEventListener('click', openCalendar);
    document.addEventListener('keydown', e => {
        if (e.key === 'Escape' && !dialog.open && panel.classList.contains('is-sheet')) closeSheet();
    });
    document.addEventListener('alert-form-changed', schedule);
    // "Show map" returns the panel to the map.
    document.getElementById('toggle-map').addEventListener('click', () => view('map'));
    schedule();
})();
