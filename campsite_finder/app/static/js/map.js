// Campground map: NPS boundaries for context plus a pin per campground,
// kept in sync with the picker in config_form.js through CampsiteMap.
var CampsiteMap = (function () {
    var map = null;
    var parkLayer = null;
    var markers = {}; // facilityId -> L.CircleMarker
    var unmatched = new Set(); // ids with none of the ticked site types
    var parkFeaturesPromise = null;

    function escapeHtml(s) {
        return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    }

    function loadParkFeatures() {
        if (!parkFeaturesPromise) {
            parkFeaturesPromise = fetch(API_ENDPOINTS.parkBoundaries)
                .then(r => { if (!r.ok) throw new Error('boundary bundle ' + r.status); return r.json(); })
                .then(gj => gj.features || []);
        }
        return parkFeaturesPromise;
    }

    function cssVar(name) {
        return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || '#1976d2';
    }

    function markerStyle(state, id) {
        if (state !== 'highlighted' && unmatched.has(id)) {
            return state === 'selected'
                ? { radius: 10, weight: 2, color: '#fff', fillColor: '#8a939f', fillOpacity: 1 }
                : { radius: 6, weight: 1.5, color: '#8a939f', fillColor: '#d5d9df', fillOpacity: 0.85 };
        }
        if (state === 'selected') return { radius: 10, weight: 2, color: '#fff', fillColor: cssVar('--lg-gold'), fillOpacity: 1 };
        if (state === 'highlighted') return { radius: 10, weight: 2, color: cssVar('--lg-highlight'), fillColor: cssVar('--lg-highlight'), fillOpacity: 1 };
        return { radius: 7, weight: 1.5, color: cssVar('--lg-gold'), fillColor: '#fff', fillOpacity: 1 };
    }

    function tooltipHtml(cg, summary) {
        return '<div class="camp-tip"><b>' + escapeHtml(cg.name) + '</b>' +
            '<div class="section-note">' + escapeHtml([cg.area, cg.state].filter(Boolean).join(' · ')) + '</div>' +
            (summary ? '<div class="section-note">' + escapeHtml(summary) + '</div>' : '') +
            (quickFacts(cg) ? '<div class="section-note">' + escapeHtml(quickFacts(cg)) + '</div>' : '') + '</div>';
    }

    function init(elementId) {
        map = L.map(elementId, { zoomControl: true, attributionControl: false });
        map.setView([39.5, -98.35], 4);
        L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}', {
            maxZoom: 16, attribution: 'Tiles &copy; Esri'
        }).addTo(map);
    }

    // Outline an NPS unit when the chosen area is one (forests have no outline).
    function outlineArea(areaName) {
        if (parkLayer) { map.removeLayer(parkLayer); parkLayer = null; }
        if (!areaName) return;
        var core = s => String(s || '').toLowerCase().replace(/national parks?/g, ' ').replace(/&|\band\b/g, ' ')
            .replace(/[^a-z0-9]+/g, ' ').trim();
        var wanted = ' ' + core(areaName) + ' ';
        loadParkFeatures().then(function (features) {
            var matched = features.filter(f => {
                var unit = f.properties && f.properties.UNIT_NAME;
                return unit && /national park/i.test(areaName) && wanted.indexOf(' ' + core(unit) + ' ') !== -1;
            });
            if (!matched.length) return;
            parkLayer = L.geoJSON({ type: 'FeatureCollection', features: matched }, {
                interactive: false,
                style: { color: cssVar('--lg-highlight'), weight: 2, dashArray: '6,4', fillColor: cssVar('--lg-highlight'), fillOpacity: 0.05 }
            }).addTo(map);
        }).catch(err => console.error('park boundaries failed', err));
    }

    function setCampgrounds(campgrounds, selectedIds, onToggle, summarize, fit, matches) {
        Object.values(markers).forEach(m => map.removeLayer(m));
        markers = {};
        unmatched = new Set(campgrounds.filter(cg => !matches(cg)).map(cg => cg.id));
        var latlngs = [];
        campgrounds.forEach(function (cg) {
            if (!cg.lat || !cg.lon) return;
            var marker = L.circleMarker([cg.lat, cg.lon], markerStyle(selectedIds.has(cg.id) ? 'selected' : 'default', cg.id)).addTo(map);
            marker.bindTooltip(tooltipHtml(cg, summarize(cg)), { direction: 'top', opacity: 0.97, className: 'camptip' });
            marker.on('click', function () { onToggle(cg); });
            markers[cg.id] = marker;
            latlngs.push([cg.lat, cg.lon]);
        });
        if (fit && latlngs.length) map.fitBounds(latlngs, { padding: [40, 40], maxZoom: 12 });
    }

    function setSelected(id, isSelected) {
        if (markers[id]) markers[id].setStyle(markerStyle(isSelected ? 'selected' : 'default', id));
    }

    var openId = null;
    function highlight(id) {
        if (openId && openId !== id && markers[openId]) markers[openId].closeTooltip();
        if (markers[id]) {
            markers[id].setStyle(markerStyle('highlighted', id));
            markers[id].openTooltip();
            openId = id;
        }
    }

    function unhighlight(id, isSelected) {
        if (markers[id]) {
            markers[id].setStyle(markerStyle(isSelected ? 'selected' : 'default', id));
            markers[id].closeTooltip();
        }
        if (openId === id) openId = null;
    }

    function bounds() {
        var b = map.getBounds();
        return { south: b.getSouth(), north: b.getNorth(), west: b.getWest(), east: b.getEast() };
    }

    function refresh() { map.invalidateSize(); }

    return { init, outlineArea, setCampgrounds, setSelected, highlight, unhighlight, bounds, refresh };
})();
