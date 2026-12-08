import re
from datetime import date
from .data_io import load_config, save_config
from .site_types import LABELS

MAX_RECIPIENTS = 5
MAX_CAMPGROUNDS = 20
_EMAIL_RE = re.compile(r'^[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+$')

def validate_config_value(conf):
    """
    Checks a normalized config before it is saved.

    Returns:
        str or None: A message for the user, or None if the config is valid.
    """
    campgrounds = conf.get('campgrounds') or {}
    if not campgrounds:
        return 'Select at least one campground.'
    if len(campgrounds) > MAX_CAMPGROUNDS:
        return f'Select no more than {MAX_CAMPGROUNDS} campgrounds.'
    if not all(str(i).isdigit() for i in campgrounds.values()):
        return 'A selected campground is not valid. Remove it and add it again.'
    emails = conf.get('email_to')
    if not isinstance(emails, list) or not emails:
        return 'Enter at least one email address.'
    if len(emails) > MAX_RECIPIENTS:
        return f'Use no more than {MAX_RECIPIENTS} email addresses.'
    if not all(isinstance(e, str) and _EMAIL_RE.match(e) for e in emails):
        return 'One of the email addresses is not valid.'
    try:
        start = date.fromisoformat(conf.get('start_date') or '')
        end = date.fromisoformat(conf.get('end_date') or '')
    except (TypeError, ValueError):
        return 'Choose a date range.'
    if end <= start:
        return 'The end date must be after the start date.'
    return None

def _positive_int(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if 0 < number <= 100 else None

def normalize_config_value(value, existing=None):
    """
    Build a clean, schema-consistent config value from form input, merged
    onto an existing config (for edits) or defaults (for new configs).
    All keys lowercase, campground/park IDs coerced to strings.
    """
    existing = existing or {}
    national_parks = value.get('national_parks', existing.get('national_parks', {}))
    campgrounds = value.get('campgrounds', existing.get('campgrounds', {}))
    return {
        'name': value.get('name', existing.get('name')),
        'start_date': value.get('start_date', existing.get('start_date')),
        'end_date': value.get('end_date', existing.get('end_date')),
        'national_parks': {k: str(v) for k, v in national_parks.items()},
        'campgrounds': {k: str(v) for k, v in campgrounds.items()},
        'email_to': value.get('email_to', existing.get('email_to', [])),
        'partial': value.get('partial', existing.get('partial', False)),
        'release_reminder': bool(value.get('release_reminder', existing.get('release_reminder', True))),
        'tents_permitted': value.get('tents_permitted', existing.get('tents_permitted', False)),
        'active': value.get('active', existing.get('active', True)),
        'site_types': [t for t in (value.get('site_types', existing.get('site_types')) or []) if t in LABELS],
        'vehicle_length': _positive_int(value.get('vehicle_length', existing.get('vehicle_length'))),
        # Set once at creation from the site's forwarded auth identity, never
        # overwritten on edit — edit access itself is governed by the signed
        # per-config token (see app/access_tokens.py), not by owner_id.
        'owner_id': existing.get('owner_id', value.get('owner_id')),
        # A snapshot of the submitter's username at creation time, purely for
        # display (grouping the admin page by account). Not live — if the
        # account is later renamed, past submissions keep the old name, same
        # as the self-reported 'name' field above.
        'owner_username': existing.get('owner_username', value.get('owner_username')),
    }

def group_campgrounds_by_area(conf, catalog_by_id):
    """
    Groups a config's campgrounds by park or forest, for display.

    Args:
        conf (dict): A saved config; 'campgrounds' is {name: id}.
        catalog_by_id (dict): {id: catalog entry}.

    Returns:
        list[tuple[str or None, list[tuple[str, str]]]]: (area, [(name, id), ...]) in
        first-seen order; area is None for campgrounds not in the catalog.
    """
    groups = {}
    for name, campground_id in (conf.get('campgrounds') or {}).items():
        area = catalog_by_id.get(str(campground_id), {}).get('area') or None
        groups.setdefault(area, []).append((name, campground_id))
    return list(groups.items())

def read_config(key=None):
    """
    Load the config and optionally return just a specific key.
    """
    config = load_config()
    if key is not None:
        return config.get(key)
    return config

def add_config(key, value):
    """
    Add or update a config key with the given value, and save.
    """
    config = load_config()
    config[key] = value
    save_config(config)

def remove_config(key):
    """
    Remove a key from the config and save.
    """
    config = load_config()
    if key in config:
        del config[key]
        save_config(config)
        return True
    return False

def update_config(updates: dict):
    """
    Update multiple keys in the config and save.
    """
    config = load_config()
    config.update(updates)
    save_config(config)