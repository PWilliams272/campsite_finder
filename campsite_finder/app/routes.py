import os
import gzip
import hashlib
import json
import logging
import time
import uuid as uuid_lib
from datetime import date, datetime, timezone
import requests
from flask import render_template, request, jsonify, abort, Response
from campsite_finder.calendar_view import MAX_NIGHTS, nightly_counts
from campsite_finder.catalog import load_catalog
from campsite_finder.campground_info import closures_between, get_info, release_for
from campsite_finder.site_types import LABELS
from campsite_finder.config_utils import add_config, normalize_config_value, group_campgrounds_by_area, validate_config_value, load_config
from campsite_finder.access_tokens import EDIT_PAGE_BASE, generate_access_token, verify_access_token, build_edit_url, build_quick_disable_url
from . import campsite_bp

logger = logging.getLogger(__name__)

MAX_ACTIVE_ALERTS_PER_USER = 10
CATALOG_TTL_SECONDS = 600
_catalog_cache = {}

def cached_catalog():
    """The catalog plus its serialized forms, re-read from storage periodically."""
    if not _catalog_cache or time.monotonic() - _catalog_cache['loaded'] > CATALOG_TTL_SECONDS:
        catalog = load_catalog()
        body = json.dumps(catalog, separators=(',', ':')).encode()
        _catalog_cache.update(
            loaded=time.monotonic(), by_id={e['id']: e for e in catalog['campgrounds']},
            body=body, gzipped=gzip.compress(body), etag=hashlib.sha256(body).hexdigest()[:20])
    return _catalog_cache

def catalog_response():
    cache = cached_catalog()
    use_gzip = 'gzip' in request.headers.get('Accept-Encoding', '')
    response = Response(cache['gzipped' if use_gzip else 'body'], mimetype='application/json')
    if use_gzip:
        response.headers['Content-Encoding'] = 'gzip'
    response.headers['Vary'] = 'Accept-Encoding'
    response.headers['Cache-Control'] = 'private, max-age=0, must-revalidate'
    response.set_etag(cache['etag'])
    return response.make_conditional(request)

# Where signed-in people manage alerts (the embedded page on the main site). Token-only
# pages, such as the emailed edit link, can't tell who is viewing and link here instead.
MAIN_SITE_URL = os.environ.get('CAMPSITE_FINDER_MAIN_SITE_URL', 'https://peterwilliams.dev/campsites')

def require_access_token(uuid):
    token = request.args.get('token')
    if not verify_access_token(token, uuid):
        abort(403)

def current_user_id():
    """The logged-in user's id, forwarded by nginx from the site's login
    check (X-Auth-User-Id) — empty/absent for anonymous or token-only
    requests (e.g. the emailed edit link, or local dev with no nginx)."""
    return request.headers.get('X-Auth-User-Id') or None

def is_admin():
    return request.headers.get('X-Auth-Role') == 'admin'

@campsite_bp.context_processor
def inject_auth_state():
    # Used by base.html to decide which nav links to show.
    return {'current_user_id': current_user_id(), 'viewer_is_admin': is_admin(), 'site_type_labels': LABELS,
            'main_site_url': MAIN_SITE_URL, 'edit_page_base': EDIT_PAGE_BASE}

@campsite_bp.route('/')
def index():
    return render_template('campsite_finder_index.html', admin_page=False)

@campsite_bp.route('/api/catalog')
def api_catalog():
    return catalog_response()

@campsite_bp.route('/edit_config/<uuid>/catalog')
def edit_catalog(uuid):
    """The same catalog for the emailed edit link, which has no site login:
    nginx only lets token-gated paths through without one."""
    require_access_token(uuid)
    return catalog_response()

def availability_response(campground_id):
    """Night-by-night open-site counts for the calendar."""
    args = request.args
    try:
        start, end = date.fromisoformat(args['start']), date.fromisoformat(args['end'])
        stay = (date.fromisoformat(args['from']), date.fromisoformat(args['to'])) if args.get('from') else None
    except (KeyError, ValueError):
        return jsonify({'error': 'Choose valid dates.'}), 400
    if not campground_id.isdigit() or not 0 < (end - start).days <= MAX_NIGHTS:
        return jsonify({'error': 'That request is not valid.'}), 400
    vehicle = args.get('vehicle', '')
    params = {
        'site_types': [t for t in args.get('types', '').split(',') if t in LABELS],
        'tents_permitted': args.get('tents') == '1',
        'vehicle_length': int(vehicle) if vehicle.isdigit() else None,
    }
    try:
        return jsonify(nightly_counts(campground_id, start, end, params, stay))
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 429:
            return jsonify({'error': 'recreation.gov is limiting requests. Try again in a minute.'}), 503
        logger.exception('Availability failed for %s', campground_id)
    except Exception:
        logger.exception('Availability failed for %s', campground_id)
    return jsonify({'error': 'Could not load availability.'}), 502

@campsite_bp.route('/api/availability/<campground_id>')
def api_availability(campground_id):
    return availability_response(campground_id)

@campsite_bp.route('/edit_config/<uuid>/availability/<campground_id>')
def edit_availability(uuid, campground_id):
    require_access_token(uuid)
    return availability_response(campground_id)

def trip_note(info, start, end):
    """Listed closures during the stay, and when booking opens if it hasn't."""
    release = release_for(start, info)
    return {'closures': closures_between(info, start, end),
            'release': release if release['opens'] > datetime.now(timezone.utc) else None}

def campground_response(campground_id):
    """Details for one campground, with notes about the trip dates if given."""
    if not campground_id.isdigit():
        return jsonify({'error': 'That request is not valid.'}), 400
    try:
        info = dict(get_info(campground_id))
    except Exception:
        logger.exception('Details failed for %s', campground_id)
        return jsonify({'error': 'Could not load details.'}), 502
    try:
        start, end = date.fromisoformat(request.args['from']), date.fromisoformat(request.args['to'])
        note = trip_note(info, start, end)
        release = note['release']
        info['trip'] = {'closures': note['closures'], 'release': release and {
            'opens': release['opens'].isoformat(), 'estimated': release['estimated']}}
    except (KeyError, ValueError):
        pass
    return jsonify(info)

@campsite_bp.route('/api/campground/<campground_id>')
def api_campground(campground_id):
    return campground_response(campground_id)

@campsite_bp.route('/edit_config/<uuid>/campground/<campground_id>')
def edit_campground(uuid, campground_id):
    require_access_token(uuid)
    return campground_response(campground_id)

WELCOME_NOTES_SECONDS = 8

def welcome_notes(params):
    """Trip notes for the setup email, within a time budget so saving stays quick."""
    notes, deadline = {}, time.monotonic() + WELCOME_NOTES_SECONDS
    for name, campground_id in params['campgrounds'].items():
        if time.monotonic() > deadline:
            break
        try:
            notes[name] = trip_note(get_info(campground_id), date.fromisoformat(params['start_date']),
                                    date.fromisoformat(params['end_date']))
        except Exception:
            logger.warning('No trip notes for %s', name, exc_info=True)
    return notes

@campsite_bp.route('/add_config', methods=['POST'])
def add_config_route():
    from campsite_finder.notify import format_welcome_email, send_email
    data = request.get_json(silent=True) or {}
    value = data.get('value')
    if not isinstance(value, dict) or not value:
        return jsonify({"error": "Missing alert details"}), 400
    # Set by nginx from the site's verified login (auth_request_set /
    # X-Auth-User-Id) — this route is only reachable while logged in, so this
    # is always present in production; None locally/without nginx in front.
    value = dict(value)
    value['owner_id'] = current_user_id()
    value['owner_username'] = request.headers.get('X-Auth-Username')
    config_value = normalize_config_value(value)
    error = validate_config_value(config_value)
    if not error and not is_admin():
        error = check_active_limit(load_config(), current_user_id())
    if error:
        return jsonify({"error": error}), 400
    # The key is generated here, never taken from the client: a client-chosen
    # key could overwrite someone else's alert.
    key = uuid_lib.uuid4().hex
    add_config(key, config_value)
    email_to = config_value.get('email_to')
    params = dict(config_value)
    params['edit_url'] = build_edit_url(key)
    params['quick_disable_url'] = build_quick_disable_url(key)
    try:
        send_email("Your Campsite Alert is Set Up!", format_welcome_email(params, welcome_notes(params)), email_to)
    except Exception:
        # The alert is saved and will be checked; only the confirmation failed.
        logger.exception("Welcome email failed for config %s", key)
        return jsonify({"success": True, "warning": "Alert saved, but the confirmation email could not be sent."})
    return jsonify({"success": True})

def check_active_limit(configs, owner_id):
    active = sum(1 for c in configs.values() if c.get('owner_id') == owner_id and c.get('active'))
    if active >= MAX_ACTIVE_ALERTS_PER_USER:
        return f"You already have {active} active alerts. Pause or delete one first."
    return None

@campsite_bp.route("/admin")
def admin():
    from campsite_finder.config_utils import load_config
    configs = load_config()
    edit_tokens = {uuid: generate_access_token(uuid) for uuid in configs}
    campground_groups = {uuid: group_campgrounds_by_area(conf, cached_catalog()['by_id']) for uuid, conf in configs.items()}

    # Group by owner_id (the true account identity) rather than the
    # self-typed 'name' field, which isn't guaranteed consistent per person
    # (e.g. a typo on one submission shouldn't split someone into two
    # apparent people).
    by_owner = {}
    for uuid, conf in configs.items():
        by_owner.setdefault(conf.get('owner_id'), []).append((uuid, conf))

    def group_label(owner_id, entries):
        if owner_id is None:
            return 'No account on file'
        username = next((c.get('owner_username') for _, c in entries if c.get('owner_username')), None)
        return username or f'Account #{owner_id}'

    groups = [
        {'label': group_label(owner_id, entries), 'configs': dict(entries)}
        for owner_id, entries in sorted(by_owner.items(), key=lambda kv: (kv[0] is None, kv[0] or ''))
    ]

    return render_template(
        'admin.html',
        groups=groups,
        edit_tokens=edit_tokens,
        campground_groups=campground_groups,
        admin_page=True,
        page_title='All Alerts',
        empty_message='No configurations found.',
        grouped=True,
    )

@campsite_bp.route('/my_alerts')
def my_alerts():
    from campsite_finder.config_utils import load_config
    uid = current_user_id()
    all_configs = load_config()
    # owner_id is stamped from this same header at creation time (see
    # add_config_route) — string-compared since both sides come from the
    # same X-Auth-User-Id header. Configs created before ownership tracking
    # existed (owner_id is None) intentionally never show here — only in
    # the full /admin view.
    configs = {k: v for k, v in all_configs.items() if uid and v.get('owner_id') == uid}
    edit_tokens = {uuid: generate_access_token(uuid) for uuid in configs}
    campground_groups = {uuid: group_campgrounds_by_area(conf, cached_catalog()['by_id']) for uuid, conf in configs.items()}
    return render_template(
        'admin.html',
        configs=configs,
        edit_tokens=edit_tokens,
        campground_groups=campground_groups,
        admin_page=False,
        my_alerts_page=True,
        page_title='My Alerts',
        empty_message="You haven't submitted any alerts yet.",
        grouped=False,
    )

@campsite_bp.route('/toggle_active/<uuid>', methods=['POST'])
def toggle_active(uuid):
    from campsite_finder.config_utils import load_config, save_config
    require_access_token(uuid)
    configs = load_config()
    if uuid not in configs:
        return "Config not found", 404
    configs[uuid]['active'] = request.json.get('active', True)
    save_config(configs)
    return '', 204

@campsite_bp.route('/edit_config/<uuid>', methods=['GET', 'POST'])
def edit_config(uuid):
    from campsite_finder.config_utils import load_config, save_config
    require_access_token(uuid)
    configs = load_config()
    if uuid not in configs:
        return "Config not found", 404
    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        value = data.get('value') or {}
        updated = normalize_config_value(value, existing=configs[uuid])
        error = validate_config_value(updated)
        if error:
            return jsonify({'error': error}), 400
        configs[uuid] = updated
        save_config(configs)
        return jsonify({'status': 'success'}), 200
    # GET: render form
    return render_template(
        'campsite_finder_index.html',
        edit_mode=True,
        config=configs[uuid],
        uuid=uuid,
        access_token=request.args.get('token'),
        admin_page=False,
    )

@campsite_bp.route('/quick_disable/<uuid>', methods=['GET', 'POST'])
def quick_disable(uuid):
    """Unsubscribe link from alert emails. Opening it only asks for
    confirmation, because mail scanners follow links; the button's POST is
    what pauses the alert. Token-gated and idempotent."""
    from campsite_finder.config_utils import save_config
    require_access_token(uuid)
    configs = load_config()
    if uuid not in configs:
        return "Config not found", 404
    done = request.method == 'POST'
    if done:
        configs[uuid]['active'] = False
        save_config(configs)
    return render_template('quick_disable.html', config=configs[uuid], done=done)

@campsite_bp.route('/delete_config/<uuid>', methods=['POST'])
def delete_config(uuid):
    from campsite_finder.config_utils import load_config, save_config
    require_access_token(uuid)
    configs = load_config()
    if uuid in configs:
        del configs[uuid]
        save_config(configs)
        return '', 204
    return "Config not found", 404
