"""
Night-by-night open-site counts for one campground, using the same site filters
as the alert checker.
"""
import time
from datetime import datetime, timedelta

from . import recreationgov as rg
from .availability import filter_sites

MAX_NIGHTS = 62
SITES_TTL_SECONDS = 6 * 3600   # a campground's site list rarely changes
MONTH_TTL_SECONDS = 120
_cache = {}
_NOT_BOOKABLE = {'Closed', 'Not Reservable', 'Not Reservable Management', None}


def _cached(key, ttl, load):
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    value = load()
    if len(_cache) > 500:
        _cache.clear()
    _cache[key] = (time.monotonic(), value)
    return value


def night_state(statuses):
    """Summarizes one night's statuses across the matching sites."""
    if 'Available' in statuses:
        return 'open'
    # Some sites may be closed while the rest await release; none are booked.
    if 'NYR' in statuses and all(s == 'NYR' or s in _NOT_BOOKABLE for s in statuses):
        return 'unreleased'
    if all(s in _NOT_BOOKABLE for s in statuses):
        return 'closed'
    return 'full'


def nightly_counts(campground_id, start, end, params, stay=None):
    """
    Args:
        campground_id (str): Campground facility ID.
        start, end (datetime.date): Nights from start up to but not including end.
        params (dict): Site filters, as in an alert.
        stay (tuple, optional): (arrive, depart) dates, to count sites open every night.

    Returns:
        dict: 'sites' (matching sites), 'nights' ([{date, available, state}]) and
        'whole_stay' (sites open every night of the stay, or None).
    """
    sites = _cached(('sites', campground_id), SITES_TTL_SECONDS,
                    lambda: rg.get_campground_data(campground_id))
    ids = [str(i) for i in filter_sites(sites, params)['CampsiteID']] if len(sites) else []

    first = datetime.combine(start, datetime.min.time())
    last = datetime.combine(end, datetime.min.time())
    statuses = {i: {} for i in ids}
    if ids:
        for month in rg.month_starts(first, last):
            feed = _cached(('month', campground_id, month), MONTH_TTL_SECONDS,
                           lambda: rg.fetch_month(campground_id, month))
            for site_id in ids:
                statuses[site_id].update((feed.get(site_id) or {}).get('availabilities', {}))

    nights = []
    for offset in range((end - start).days):
        day = start + timedelta(days=offset)
        of_night = [statuses[i].get(rg.night_key(day)) for i in ids]
        nights.append({'date': day.isoformat(), 'available': of_night.count('Available'),
                       'state': night_state(of_night)})

    whole_stay = None
    if stay and stay[0] >= start and stay[1] <= end and stay[1] > stay[0]:
        keys = [rg.night_key(stay[0] + timedelta(days=i)) for i in range((stay[1] - stay[0]).days)]
        whole_stay = sum(all(statuses[i].get(k) == 'Available' for k in keys) for i in ids)
    return {'sites': len(ids), 'nights': nights, 'whole_stay': whole_stay}
