"""
Builds the campground catalog that search runs on.

Campgrounds come from recreation.gov's public search (a few requests for the
whole country). Site-type counts come from RIDB, one paced request per
reservable campground, so they are reused for REFRESH_DAYS once fetched.

    python -m campsite_finder.catalog            # campground list only
    python -m campsite_finder.catalog --types    # also fill in site types

In AWS, lambda_handler runs in batches on a weekly schedule: each invocation
works through out-of-date campgrounds until its time is nearly up.
"""
import argparse
import logging
import re
import time
from collections import Counter
from datetime import date, timedelta

import requests

from .data_io import load_json, save_json
from .site_types import categorize_site

logger = logging.getLogger(__name__)

CATALOG_KEY = 'catalog.json'
SEARCH_URL = 'https://www.recreation.gov/api/search'
PAGE_SIZE = 500
REFRESH_DAYS = 5  # under a week, so every weekly run re-checks everything
STOP_BEFORE_TIMEOUT_SECONDS = 90
SECONDS_BETWEEN_SITE_REQUESTS = 1.5
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CampFinderBot/1.0)'}


def clean_name(name):
    """Collapses stray whitespace and un-shouts ALL-CAPS names."""
    name = re.sub(r'\s+', ' ', name or '').strip()
    if name.isupper():
        name = re.sub(r"[A-Za-z]+('[A-Za-z]+)?", lambda m: m.group(0).capitalize(), name)
    return name


def extras_from_search(result):
    """Price, ratings and one photo link, omitted when recreation.gov has none."""
    extras = {}
    price = result.get('price_range') or {}
    if price.get('amount_max'):
        extras['price'] = [price.get('amount_min') or price['amount_max'], price['amount_max']]
    if result.get('number_of_ratings') and result.get('average_rating'):
        extras['rating'] = round(float(result['average_rating']), 1)
        extras['ratings'] = int(result['number_of_ratings'])
    if result.get('aggregate_cell_coverage'):
        extras['cell'] = round(float(result['aggregate_cell_coverage']), 1)
    photo = result.get('preview_image_url') or ''
    if photo.startswith('https://'):
        extras['photo'] = photo
    return extras


def entry_from_search(result):
    """Converts one search result into a catalog entry, or None if unusable."""
    try:
        lat, lon = float(result.get('latitude') or 0), float(result.get('longitude') or 0)
    except (TypeError, ValueError):
        lat, lon = 0.0, 0.0
    if not result.get('entity_id') or not result.get('name'):
        return None
    return {
        'id': str(result['entity_id']),
        'name': clean_name(result['name']),
        'area': clean_name(result.get('parent_name')),
        'state': result.get('state_code') or '',
        'org': result.get('org_name') or '',
        'lat': round(lat, 5) or None,
        'lon': round(lon, 5) or None,
        'reservable': bool(result.get('reservable')),
        'sites': int(result.get('campsites_count') or 0),
        **extras_from_search(result),
    }


def fetch_campgrounds():
    """Returns {id: entry} for every campground recreation.gov lists."""
    entries, start = {}, 0
    while True:
        response = requests.get(SEARCH_URL, headers=HEADERS, timeout=60,
                                params={'fq': 'entity_type:campground', 'size': PAGE_SIZE, 'start': start})
        response.raise_for_status()
        payload = response.json()
        results = payload.get('results') or []
        for result in results:
            entry = entry_from_search(result)
            if entry:
                entries[entry['id']] = entry
        start += PAGE_SIZE
        if not results or start >= int(payload.get('total') or 0):
            return entries
        time.sleep(1)


def summarize_sites(sites):
    """Counts RIDB campsite records by category and finds the longest vehicle allowed."""
    types, longest = Counter(), 0
    for site in sites:
        category = categorize_site(site)
        if category in ('management', 'day_use') or not site.get('CampsiteReservable'):
            continue
        types[category] += 1
        for equipment in site.get('PERMITTEDEQUIPMENT') or []:
            if (equipment.get('EquipmentName') or '').lower() != 'tent':
                longest = max(longest, int(equipment.get('MaxLength') or 0))
    return dict(types), longest


def fetch_site_summary(campground_id):
    """Fetches one campground's sites from RIDB, waiting out rate limiting."""
    from . import recreationgov as rg
    url = f'{rg.BASE_URL}facilities/{campground_id}/campsites'
    for wait in (30, 120, 300, None):
        response = requests.get(url, headers={'apikey': rg.API_KEY}, timeout=60)
        if response.status_code != 429 or wait is None:
            response.raise_for_status()
            return summarize_sites(response.json()['RECDATA'])
        time.sleep(wait)


def load_catalog():
    """Returns the saved catalog, or an empty one if none has been built."""
    try:
        catalog = load_json(CATALOG_KEY)
    except FileNotFoundError:
        catalog = {}
    return catalog or {'built': None, 'campgrounds': []}


def save_catalog(entries):
    ordered = sorted(entries.values(), key=lambda e: (e['name'].lower(), e['id']))
    save_json({'built': date.today().isoformat(), 'campgrounds': ordered}, CATALOG_KEY)


def build(with_types=False, limit=None, time_left=None):
    """
    Refreshes the catalog, keeping site-type data that is still fresh.

    Args:
        with_types (bool): Also fetch out-of-date site types.
        limit (int, optional): Fetch types for at most this many campgrounds.
        time_left (callable, optional): Returns seconds remaining; type fetching
            stops cleanly before it runs out and resumes on the next call.
    """
    previous = {e['id']: e for e in load_catalog()['campgrounds']}
    entries = fetch_campgrounds()
    if len(entries) < 0.8 * len(previous):
        raise RuntimeError(f'Search returned {len(entries)} campgrounds, had {len(previous)}; not overwriting.')
    for campground_id, entry in entries.items():
        old = previous.get(campground_id, {})
        for field in ('types', 'max_vehicle', 'types_checked'):
            if field in old:
                entry[field] = old[field]
    save_catalog(entries)
    logger.info('Catalog has %d campgrounds', len(entries))
    if not with_types:
        return entries

    stale = (date.today() - timedelta(days=REFRESH_DAYS)).isoformat()
    pending = [e for e in entries.values() if e['reservable'] and e.get('types_checked', '') < stale]
    pending = pending[:limit] if limit else pending
    failures = checked = 0
    for number, entry in enumerate(pending, 1):
        if time_left and time_left() < STOP_BEFORE_TIMEOUT_SECONDS:
            break
        checked = number
        try:
            entry['types'], entry['max_vehicle'] = fetch_site_summary(entry['id'])
            entry['types_checked'] = date.today().isoformat()
        except Exception:
            failures += 1
            logger.exception('Site types failed for %s', entry['id'])
        if number % 100 == 0:
            save_catalog(entries)
            logger.info('Site types: %d of %d (%d failed)', number, len(pending), failures)
        time.sleep(SECONDS_BETWEEN_SITE_REQUESTS)
    save_catalog(entries)
    logger.info('Site types: %d checked, %d failed, %d left', checked, failures, len(pending) - checked)
    return entries


def lambda_handler(event, context):
    """One scheduled refresh batch."""
    logging.getLogger().setLevel(logging.INFO)
    entries = build(with_types=True, time_left=lambda: context.get_remaining_time_in_millis() / 1000)
    return {'status': 'OK', 'campgrounds': len(entries)}


if __name__ == '__main__':
    from dotenv import load_dotenv
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    parser = argparse.ArgumentParser(description='Build the campground catalog.')
    parser.add_argument('--types', action='store_true', help='also fetch site types (slow)')
    parser.add_argument('--limit', type=int, help='only fetch types for this many campgrounds')
    args = parser.parse_args()
    build(with_types=args.types, limit=args.limit)
