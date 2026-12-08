import json
import logging
from datetime import date, datetime, timedelta, timezone
import pandas as pd
from .campground_info import closures_between, get_info, release_for
from .data_io import load_config, save_config, load_pickle, save_pickle
from .availability import check_available, check_for_changes, carry_over_failed, prune_expired_notifications, apply_cooldown, record_notifications
from .notify import email_subject, format_email, format_release_email, send_email
from .site_types import LABELS
from .settings import get_notification_cooldown_minutes
from .access_tokens import build_edit_url, build_quick_disable_url

logger = logging.getLogger(__name__)

def disable_expired_configs(config):
    """
    Auto-disables any active config whose end_date has passed, so a stale
    alert doesn't keep checking (and doesn't keep counting toward RIDB rate
    limits) indefinitely after the trip it was for is over.

    Returns True if any config was changed (caller should save).
    """
    today = date.today().isoformat()
    changed = False
    for params in config.values():
        end_date = params.get('end_date')
        if params.get('active', False) and end_date and end_date < today:
            params['active'] = False
            changed = True
    return changed

def search_fingerprint(params):
    """Identifies what an alert is searching for, so saved state from an
    earlier version of the same alert can be recognised and discarded."""
    fields = ('start_date', 'end_date', 'campgrounds', 'partial', 'tents_permitted',
              'site_types', 'vehicle_length')
    return json.dumps({f: params.get(f) for f in fields}, sort_keys=True)

def load_state(key, default):
    try:
        return load_pickle(key)
    except FileNotFoundError:
        return default

def site_details(availability):
    """{campground: {site: {'type', 'loop', 'nights'}}} for describing sites in email."""
    details = {}
    for row in availability.itertuples():
        info = details.setdefault(row.CampgroundName, {}).setdefault(row.CampsiteName, {})
        if isinstance(row.Category, str) and row.Category in LABELS:
            info['type'] = LABELS[row.Category]
        if isinstance(row.Loop, str) and row.Loop.strip():
            info['loop'] = row.Loop.strip()
        if isinstance(row.Nights, str) and row.Nights:
            info['nights'] = row.Nights.split(',')
    return details

REMIND_BEFORE = timedelta(hours=24)
RULES_REFRESH = timedelta(days=7)

def closure_notes(params, campground_names):
    """{campground: [listed closure, ...]} for the alert's nights."""
    notes = {}
    for name in campground_names:
        try:
            info = get_info(params['campgrounds'][name])
            found = closures_between(info, date.fromisoformat(params['start_date']),
                                     date.fromisoformat(params['end_date']))
        except Exception:
            logger.warning('No closure information for %s', name, exc_info=True)
            continue
        if found:
            notes[name] = found
    return notes

def send_release_reminders(key, params, now=None):
    """
    Emails once, within a day of booking opening for the alert's arrival date,
    for each campground whose dates are not released yet.
    """
    if not params.get('active') or not params.get('release_reminder', True):
        return
    now = now or datetime.now(timezone.utc)
    arrival = date.fromisoformat(params['start_date'])
    state = load_state(f"{key}_release.pkl", {})
    changed, due = False, []
    for name, campground_id in (params.get('campgrounds') or {}).items():
        entry = state.get((campground_id, params['start_date']))
        if not entry or now - entry['checked'] > RULES_REFRESH:
            try:
                release = release_for(arrival, get_info(campground_id))
            except Exception:
                logger.warning('No booking rules for %s', name, exc_info=True)
                continue
            entry = dict(release, checked=now, reminded=bool(entry and entry['reminded']))
            state[(campground_id, params['start_date'])] = entry
            changed = True
        if not entry['reminded'] and entry['opens'] - REMIND_BEFORE <= now < entry['opens']:
            due.append((name, campground_id, entry))
    if due:
        links = dict(params, edit_url=build_edit_url(key), quick_disable_url=build_quick_disable_url(key))
        send_email(*format_release_email(links, due), params.get('email_to'))
        for _, _, entry in due:
            entry['reminded'] = True
        changed = True
    if changed:
        save_pickle(state, f"{key}_release.pkl")

def process_config_key(key, params):
    """
    Runs the end-to-end check and notification workflow for a single configuration key.
    
    Args:
        key (str): The config key, used for naming the pickle file.
        params (dict): Configuration parameters for this check, including email recipients and search criteria.
    """
    if params.get('active', False) is False:
        return  # Skip processing if this config is not active
    email_to = params.get('email_to')
    current_availability = check_available(params)
    failed = current_availability.attrs.get('failed_campgrounds', [])
    empty = pd.DataFrame(columns=current_availability.columns)
    previous_availability = load_state(f"{key}.pkl", empty)
    notified_state = load_state(f"{key}_notified.pkl", {})

    # An edited alert is a new search: what was open for the old dates or
    # filters says nothing about what is newly open for these.
    fingerprint = search_fingerprint(params)
    saved_fingerprint = previous_availability.attrs.get('fingerprint')
    if saved_fingerprint and saved_fingerprint != fingerprint:
        previous_availability, notified_state = empty, {}

    current_availability = carry_over_failed(current_availability, previous_availability, failed)
    current_availability.attrs = {'fingerprint': fingerprint}
    new_full_avail, new_partial_avail, site_ids = check_for_changes(current_availability, previous_availability)

    cooldown_minutes = get_notification_cooldown_minutes()
    notified_state = prune_expired_notifications(notified_state, cooldown_minutes)
    new_full_avail, new_partial_avail = apply_cooldown(new_full_avail, new_partial_avail, notified_state, cooldown_minutes)
    if not params.get('partial'):
        new_partial_avail = {}

    # Add edit_url to params for email if not present — a token-gated link
    # that lets the recipient manage this alert with no login (see
    # app/access_tokens.py).
    if 'edit_url' not in params:
        params = dict(params)  # copy to avoid mutating original
        params['edit_url'] = build_edit_url(key)
        params['quick_disable_url'] = build_quick_disable_url(key)
    details = site_details(current_availability)
    announced = [c for c, sites in list(new_full_avail.items()) + list(new_partial_avail.items()) if sites]
    if announced:
        params = dict(params, closures=closure_notes(params, sorted(set(announced) & set(params.get('campgrounds') or {}))))
    body = format_email(new_full_avail, new_partial_avail, params, site_ids, details)
    if body:
        send_email(email_subject(new_full_avail, new_partial_avail, params), body, email_to)
        notified_state = record_notifications(notified_state, new_full_avail, new_partial_avail)
    # Saved only after a successful send: if sending raises, the next run
    # still sees these sites as new and tries again.
    save_pickle(current_availability, f"{key}.pkl")
    save_pickle(notified_state, f"{key}_notified.pkl")

def lambda_handler(event, context):
    """
    AWS Lambda handler function. Loads configuration and processes each config key.
    
    Args:
        event: Lambda event payload.
        context: Lambda context object.
    
    Returns:
        dict: Status message.
    """
    config = load_config()
    if disable_expired_configs(config):
        save_config(config)
    failed_keys = []
    for key, params in config.items():
        try:
            process_config_key(key, params)
        except Exception:
            # One broken/malformed config must not stop every other user's
            # alert from being checked in this run.
            logger.exception("Failed to process config %s", key)
            failed_keys.append(key)
        try:
            send_release_reminders(key, params)
        except Exception:
            logger.exception("Release reminder failed for config %s", key)
    return {"status": "OK" if not failed_keys else "PARTIAL_FAILURE", "failed_keys": failed_keys}