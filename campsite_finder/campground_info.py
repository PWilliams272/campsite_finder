"""
Per-campground details from recreation.gov: amenities, listed closures, notices
and when booking opens.
"""
import re
import time
from datetime import date, datetime, timedelta
from html import unescape
from zoneinfo import ZoneInfo

import requests

INFO_URL = 'https://www.recreation.gov/api/camps/campgrounds/{}'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CampFinderBot/1.0)'}
TTL_SECONDS = 6 * 3600
# recreation.gov usually releases new dates at 10 a.m. Eastern (7 a.m. Pacific).
RELEASE_HOUR = 10
RELEASE_ZONE = ZoneInfo('America/New_York')
DEFAULT_WINDOW_MONTHS = 6
_cache = {}


def fetch_info(campground_id):
    """Returns recreation.gov's raw record for one campground."""
    response = requests.get(INFO_URL.format(campground_id), headers=HEADERS, timeout=10)
    response.raise_for_status()
    return response.json().get('campground') or {}


def _text(html):
    return re.sub(r'\s+', ' ', unescape(re.sub(r'<[^>]+>', ' ', html or ''))).strip()


def _rule(raw, name):
    return ((raw.get('facility_rules') or {}).get(name) or {})


def summarize(raw):
    """
    Reduces a raw record to what the app shows. An amenity that is not listed is
    unknown, not necessarily absent.
    """
    amenities = sorted(raw.get('amenities') or {})

    def having(pattern):
        return [a for a in amenities if re.search(pattern, a, re.I)]

    closures = [{'start': d['start_date'][:10], 'end': d['end_date'][:10], 'text': _text(d.get('description'))}
                for d in raw.get('important_dates') or [] if d.get('start_date') and d.get('end_date')]
    window = _rule(raw, 'reservationWindow')
    return {
        'amenities': amenities,
        'toilets': having(r'toilet|restroom'),
        'water': having(r'drinking water|potable|water spigot|^water$|water hookup'),
        'showers': having(r'shower'),
        'dump_station': having(r'dump'),
        'hookups': having(r'hookup'),
        'closures': closures,
        'notices': [t for t in (_text(n.get('notice_text')) for n in raw.get('notices') or []) if t][:8],
        'overview': _text((raw.get('facility_description_map') or {}).get('Overview'))[:900],
        'cancellation': _text(raw.get('cancellation_description')),
        'phone': raw.get('facility_phone') or '',
        'window': window.get('value') or None,
        'window_unit': (window.get('units') or 'Months').lower(),
        'block_day': _rule(raw, 'blockReleaseDay').get('value') or None,
        'max_stay': _rule(raw, 'maxConsecutiveStay').get('value') or None,
    }


def get_info(campground_id):
    """Summarized details, cached for a few hours."""
    hit = _cache.get(campground_id)
    if hit and time.monotonic() - hit[0] < TTL_SECONDS:
        return hit[1]
    info = summarize(fetch_info(campground_id))
    if len(_cache) > 500:
        _cache.clear()
    _cache[campground_id] = (time.monotonic(), info)
    return info


def _add_months(day, months):
    year, month = divmod(day.month - 1 + months, 12)
    first = date(day.year + year, month + 1, 1)
    last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return first.replace(day=min(day.day, last.day))


def release_for(arrival, info):
    """
    When a stay starting on `arrival` can first be booked.

    Monthly-block campgrounds release a month of arrival dates on one day (for
    example the 15th, five months ahead); the rest roll forward daily.

    Returns:
        dict: 'opens' (aware datetime) and 'estimated' (True when the campground
        does not list its booking window and the usual six months is assumed).
    """
    window = info.get('window')
    estimated = not window
    window = int(window or DEFAULT_WINDOW_MONTHS)
    block = info.get('block_day')
    if not estimated and info.get('window_unit', '').startswith('day'):
        day = arrival - timedelta(days=window)
    elif block:
        day = _add_months(arrival, 1 - window)
        if day.day < int(block):
            day = _add_months(day, -1)
        day = day.replace(day=int(block))
    else:
        day = _add_months(arrival, -window)
    opens = datetime(day.year, day.month, day.day, RELEASE_HOUR, tzinfo=RELEASE_ZONE)
    return {'opens': opens, 'estimated': estimated}


def closures_between(info, start, end):
    """Listed closures that touch the nights from start up to end."""
    return [c for c in info.get('closures') or []
            if c['start'] < end.isoformat() and c['end'] >= start.isoformat()]
