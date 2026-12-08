import json
import logging
from datetime import date
import pandas as pd
from .data_io import load_config, save_config, load_pickle, save_pickle
from .availability import check_available, check_for_changes, carry_over_failed, prune_expired_notifications, apply_cooldown, record_notifications
from .notify import format_email, send_email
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
    site_labels = {}
    for row in current_availability.itertuples():
        if isinstance(row.Category, str) and row.Category in LABELS:
            site_labels.setdefault(row.CampgroundName, {})[row.CampsiteName] = LABELS[row.Category]
    body = format_email(new_full_avail, new_partial_avail, params, site_ids, site_labels)
    if body:
        send_email("New Campsites Available!", body, email_to)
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
    return {"status": "OK" if not failed_keys else "PARTIAL_FAILURE", "failed_keys": failed_keys}