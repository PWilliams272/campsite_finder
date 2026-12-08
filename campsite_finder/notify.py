"""Builds and sends the alert and welcome emails."""
import os
from datetime import date, timedelta
from html import escape
from zoneinfo import ZoneInfo
from .settings import get_local_data_dir, get_mode, get_notification_bcc
from .site_types import LABELS

# Inline-CSS palette mirrored from app/static/css/tokens.css's light-mode
# values — email clients don't load stylesheets or support CSS variables,
# so this is a hand-kept subset, not a generated sync target.
_BG = "#f2f5f7"
_CARD = "#ffffff"
_BORDER = "#dde4ec"
_SOFT = "#f6f8fa"
_TEXT = "#171d27"
_TEXT_2 = "#57657a"
_PRIMARY = "#1976d2"
_HEADER = "#1f4d3a"
_SUCCESS = "#2e7d4f"
_WARNING = "#8a6a12"
_FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"

_SITE_URL = "https://www.recreation.gov/camping/campsites/{}"
_CAMPGROUND_URL = "https://www.recreation.gov/camping/campgrounds/{}"
MAX_SITES_PER_CAMPGROUND = 25


def _day(value, weekday=True):
    return value.strftime('%a, %b %-d' if weekday else '%b %-d')


def _stay(params):
    """(first night's date, departure date) of an alert."""
    start = date.fromisoformat(params['start_date'])
    end = params.get('end_date')
    return start, date.fromisoformat(end) if end else start + timedelta(days=1)


def _plural(number, word):
    return f"{number} {word}{'' if number == 1 else 's'}"


def _join(names):
    if len(names) < 3:
        return ' and '.join(names)
    return ', '.join(names[:-1]) + f', and {names[-1]}'


def _link(url, label, color=_PRIMARY, extra=''):
    return f'<a href="{url}" style="color:{color};text-decoration:none;{extra}">{label}</a>'


def _button(url, label):
    return (f'<a href="{url}" style="display:inline-block;padding:11px 20px;background:{_PRIMARY};'
            f'color:#ffffff;text-decoration:none;border-radius:8px;font-weight:600;font-size:14px;">{label}</a>')


def _footer(params):
    links = ''
    if params.get('edit_url'):
        links += f'<div style="margin-bottom:14px;">{_button(params["edit_url"], "View or edit this alert")}</div>'
    if params.get('quick_disable_url'):
        links += _link(params['quick_disable_url'], 'Pause these emails', _TEXT_2, 'text-decoration:underline;')
    return links


def _request_details(params):
    """A table restating what the alert asks for."""
    rows = []
    try:
        start, end = _stay(params)
        rows.append(('Dates', f"{_day(start)} to {_day(end)}, {end.year} ({_plural((end - start).days, 'night')})"))
    except (KeyError, TypeError, ValueError):
        pass
    campgrounds = params.get('campgrounds') or {}
    if campgrounds:
        rows.append(('Campgrounds', '<br>'.join(
            _link(_CAMPGROUND_URL.format(escape(str(i))), escape(name)) for name, i in campgrounds.items())))
    types = [LABELS[t] for t in params.get('site_types') or [] if t in LABELS]
    rows.append(('Site types', escape(', '.join(types)) or 'Any'))
    needs = []
    if params.get('tents_permitted'):
        needs.append('Must allow tents')
    if params.get('vehicle_length'):
        needs.append(f"Fits a {int(params['vehicle_length'])} ft vehicle")
    if needs:
        rows.append(('Requirements', '<br>'.join(needs)))
    rows.append(('Matching', 'Any open night in your dates' if params.get('partial') else 'Whole stay only'))
    cells = ''.join(
        f'<tr><td valign="top" style="padding:5px 14px 5px 0;color:{_TEXT_2};white-space:nowrap;">{label}</td>'
        f'<td valign="top" style="padding:5px 0;">{value}</td></tr>' for label, value in rows)
    return (f'<div style="margin:22px 0 0 0;padding:14px 16px;background:{_SOFT};border-radius:10px;">'
            f'<div style="font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;'
            f'color:{_TEXT_2};margin-bottom:6px;">Your alert</div>'
            f'<table role="presentation" cellpadding="0" cellspacing="0" style="font-size:13px;">{cells}</table></div>')


def _closure_lines(closures):
    return ''.join(f'<div>{_day(date.fromisoformat(c["start"]), False)} to {_day(date.fromisoformat(c["end"]), False)}: '
                   f'{escape(c["text"])}</div>' for c in closures)


def _heads_up(notes):
    """A highlighted box of {campground: [html line, ...]}."""
    if not notes:
        return ''
    items = ''.join(f'<div style="margin-top:6px;"><strong>{escape(name)}</strong>{"".join(lines)}</div>'
                    for name, lines in notes.items())
    return (f'<div style="margin:18px 0 0 0;padding:12px 16px;background:#fff6dd;border-radius:10px;'
            f'font-size:13px;"><strong style="color:{_WARNING};">Heads up</strong>{items}</div>')


def format_when(opens):
    """For example "Fri, Jan 15 at 7:00 AM Pacific"."""
    local = opens.astimezone(ZoneInfo('America/Los_Angeles'))
    return f"{_day(local.date())} at {local.strftime('%-I:%M %p')} Pacific"


def format_release_email(params, due):
    """
    Reminder that booking is about to open.

    Args:
        params (dict): The alert, plus its links.
        due (list): (campground name, id, {'opens', 'estimated'}) tuples.

    Returns:
        tuple: (subject, html body).
    """
    start, end = _stay(params)
    first = min(entry['opens'] for _, _, entry in due)
    rows = ''
    for name, campground_id, entry in due:
        note = ' (estimated: usual six-month window)' if entry['estimated'] else ''
        rows += (f'<tr><td style="padding:10px 0;border-top:1px solid {_BORDER};">'
                 f'<div style="font-weight:600;">{escape(name)}</div>'
                 f'<div style="font-size:12px;color:{_TEXT_2};">Expected to open {format_when(entry["opens"])}{note}</div></td>'
                 f'<td align="right" style="padding:10px 0 10px 12px;border-top:1px solid {_BORDER};">'
                 f'{_link(_CAMPGROUND_URL.format(escape(str(campground_id))), "Open&nbsp;&rarr;", extra="font-weight:700;")}</td></tr>')
    body = (f'<p style="margin:0 0 4px 0;">Booking is about to open for your trip, '
            f'<strong>{_day(start)} to {_day(end)}</strong>.</p>'
            f'<p style="margin:0;color:{_TEXT_2};font-size:12px;">Sign in to recreation.gov and pick your site '
            f'beforehand; popular campgrounds fill within minutes.</p>'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:14px;">{rows}</table>')
    body += _request_details(params)
    subject = f"Booking opens {format_when(first)}"
    return subject, _wrap_email('Booking opens soon', body, _footer(params), preview=subject)


def _wrap_email(title, body_html, footer_html='', preview=''):
    """Table-based card layout, which is what renders consistently across email clients."""
    footer = (f'<tr><td style="padding:18px 22px 22px;border-top:1px solid {_BORDER};font-size:13px;">'
              f'{footer_html}</td></tr>') if footer_html else ''
    return f"""
    <div style="display:none;max-height:0;overflow:hidden;">{escape(preview)}</div>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{_BG};">
      <tr><td align="center" style="padding:24px 10px;">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
               style="max-width:560px;background:{_CARD};border:1px solid {_BORDER};border-radius:14px;overflow:hidden;font-family:{_FONT};color:{_TEXT};font-size:14px;line-height:1.5;text-align:left;">
          <tr><td style="padding:18px 22px;background:{_HEADER};color:#ffffff;">
            <div style="font-size:12px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;opacity:.8;">&#9978; Campsite Finder</div>
            <div style="font-size:21px;font-weight:700;margin-top:4px;">{escape(title)}</div>
          </td></tr>
          <tr><td style="padding:20px 22px;">{body_html}</td></tr>
          {footer}
        </table>
      </td></tr>
    </table>
    """


def _site_row(name, site_id, info, partial, nights_total):
    title = f'Site {escape(str(name))}'
    about = ' · '.join(escape(str(v)) for v in (info.get('type'), info.get('loop')) if v)
    nights = info.get('nights') or []
    if partial and nights:
        shown = ', '.join(_day(date.fromisoformat(n)) for n in nights[:6])
        more = f' +{len(nights) - 6} more' if len(nights) > 6 else ''
        status = (f'<span style="color:{_WARNING};font-weight:600;">{len(nights)} of {nights_total} nights:</span> '
                  f'{shown}{more}')
    elif partial:
        status = f'<span style="color:{_WARNING};font-weight:600;">Some of your nights</span>'
    else:
        status = f'<span style="color:{_SUCCESS};font-weight:600;">Open your whole stay</span>'
    book = _link(_SITE_URL.format(escape(str(site_id))), 'Book&nbsp;&rarr;', extra='font-weight:700;') if site_id else ''
    return (f'<tr><td style="padding:10px 0;border-top:1px solid {_BORDER};">'
            f'<div style="font-weight:600;">{title}'
            f'<span style="font-weight:400;color:{_TEXT_2};font-size:12px;">{" · " + about if about else ""}</span></div>'
            f'<div style="font-size:12px;color:{_TEXT_2};">{status}</div></td>'
            f'<td align="right" style="padding:10px 0 10px 12px;border-top:1px solid {_BORDER};white-space:nowrap;">{book}</td></tr>')


def _new_sites(new_full_avail, new_partial_avail, params):
    """{campground: [(site, is_partial), ...]} for what this email announces."""
    found = {}
    groups = [(new_full_avail, False)] + ([(new_partial_avail, True)] if params.get('partial') else [])
    for availability, partial in groups:
        for campground, sites in availability.items():
            if sites:
                found.setdefault(campground, []).extend((site, partial) for site in sites)
    return found


def email_subject(new_full_avail, new_partial_avail, params):
    """For example: "3 sites open at Upper Pines (Jun 1 - Jun 3)"."""
    found = _new_sites(new_full_avail, new_partial_avail, params)
    total = sum(len(v) for v in found.values())
    names = sorted(found)
    place = names[0] if len(names) == 1 else _plural(len(names), 'campground')
    start, end = _stay(params)
    return f"{_plural(total, 'site')} open at {place} ({_day(start, False)} - {_day(end, False)})"


def format_email(new_full_avail, new_partial_avail, params, site_ids=None, details=None):
    """
    Create an HTML email summarizing new campsite availabilities.

    Args:
        new_full_avail (dict): {campground_name: [site1, ...]} fully available sites.
        new_partial_avail (dict): {campground_name: [site1, ...]} partially available sites.
        params (dict): The alert; must include 'start_date'.
        site_ids (dict, optional): {campground_name: {site_name: CampsiteID}}, used to link each
            site to its recreation.gov reservation page.
        details (dict, optional): {campground_name: {site_name: {'type', 'loop', 'nights'}}}.

    Returns:
        str or None: HTML-formatted email body, or None if there are no new availabilities.
    """
    found = _new_sites(new_full_avail, new_partial_avail, params)
    total = sum(len(v) for v in found.values())
    if not total:
        return None

    start, end = _stay(params)
    nights_total = (end - start).days
    stay = f"{_day(start)} to {_day(end)}"
    title = f"{_plural(total, 'campsite')} just opened"
    body = (f'<p style="margin:0 0 4px 0;">New availability at <strong>{escape(_join(sorted(found)))}</strong> '
            f'for <strong>{stay}</strong>.</p>'
            f'<p style="margin:0;color:{_TEXT_2};font-size:12px;">Openings go quickly. recreation.gov will not '
            f'pre-fill your dates, so pick them after following a link.</p>')

    campgrounds = params.get('campgrounds') or {}
    for campground in sorted(found):
        sites = sorted(found[campground], key=lambda s: (s[1], str(s[0])))
        heading = escape(campground)
        if campground in campgrounds:
            heading = _link(_CAMPGROUND_URL.format(escape(str(campgrounds[campground]))), heading, _TEXT)
        rows = ''.join(
            _site_row(site, (site_ids or {}).get(campground, {}).get(site),
                      (details or {}).get(campground, {}).get(site, {}), partial, nights_total)
            for site, partial in sites[:MAX_SITES_PER_CAMPGROUND])
        hidden = len(sites) - MAX_SITES_PER_CAMPGROUND
        if hidden > 0:
            rows += (f'<tr><td colspan="2" style="padding:10px 0;border-top:1px solid {_BORDER};color:{_TEXT_2};'
                     f'font-size:12px;">and {_plural(hidden, "more site")}. Open the campground page to see them all.</td></tr>')
        body += (f'<div style="margin-top:20px;font-size:16px;font-weight:700;">{heading}'
                 f'<span style="font-weight:400;font-size:12px;color:{_TEXT_2};"> · {_plural(len(sites), "site")}</span></div>'
                 f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:6px;">{rows}</table>')

    body += _heads_up({name: [_closure_lines(c)] for name, c in (params.get('closures') or {}).items()})
    body += _request_details(params)
    return _wrap_email(title, body, _footer(params), preview=f'{_join(sorted(found))}: {stay}')


def send_email(subject, html_body, recipients, sender="campsitefinder@peterwilliams.dev"):
    """
    Send an email notification with the given subject and HTML body.

    BCCs CAMPSITE_FINDER_BCC if it is set and not already a recipient.
    In local mode, saves the email to a file in the local data directory instead of sending.

    Args:
        subject (str): Email subject line.
        html_body (str): HTML-formatted email body.
        recipients (list): List of recipient email addresses.
        sender (str): Sender email address (default: "campsitefinder@peterwilliams.dev").
    """
    bcc = get_notification_bcc()
    if get_mode() == 'local':
        os.makedirs(get_local_data_dir(), exist_ok=True)
        fname = os.path.join(get_local_data_dir(), "email_test.html")
        with open(fname, "w") as f:
            f.write(f"<h2>{subject}</h2>\n{html_body}")
        print(f"[LOCAL MODE] Email would be sent to: {recipients} (bcc: {bcc})\nSaved HTML to: {fname}")
    else:
        import boto3
        # Explicit region: SES's client construction requires one (unlike
        # S3's), and the EC2 host's environment doesn't set a default.
        client = boto3.client("ses", region_name=os.environ.get("AWS_DEFAULT_REGION", "us-east-2"))
        message = {"Subject": {"Data": subject}, "Body": {"Html": {"Data": html_body}}}
        destination = {"ToAddresses": recipients}
        if bcc and bcc not in recipients:
            destination["BccAddresses"] = [bcc]
        client.send_email(
            Source=sender,
            Destination=destination,
            Message=message
        )

def format_welcome_email(params, notes=None):
    """
    Create an HTML welcome email for a new configuration.

    Args:
        params (dict): The alert, plus 'edit_url' and 'quick_disable_url'.
        notes (dict, optional): {campground: {'closures': [...], 'release': {...} or None}}.

    Returns:
        str: HTML-formatted welcome email body.
    """
    name = escape(params.get('name') or 'there')
    body = (f'<p style="margin:0 0 10px 0;">Hi {name},</p>'
            f'<p style="margin:0;">We are now watching these campgrounds and will email you when a matching '
            f'site opens up. You can change or pause the alert any time with the button below, no login needed.</p>')
    lines = {}
    for campground, note in (notes or {}).items():
        found = []
        release = note.get('release')
        if release:
            guess = ' (estimated)' if release['estimated'] else ''
            found.append(f'<div>Your dates are not bookable yet. Expected to open {format_when(release["opens"])}{guess}.</div>')
        if note.get('closures'):
            found.append(_closure_lines(note['closures']))
        if found:
            lines[campground] = found
    body += _heads_up(lines) + _request_details(params)
    return _wrap_email('Your alert is set up', body, _footer(params))
