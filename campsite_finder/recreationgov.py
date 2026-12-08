import os
from datetime import datetime, timedelta
import pandas as pd
import requests
from .site_types import categorize_site

API_KEY = os.environ.get("RECREATION_GOV_API_KEY")
if not API_KEY:
    raise ValueError("RECREATION_GOV_API_KEY environment variable must be set")

REQUEST_TIMEOUT = 15
BASE_URL = "https://ridb.recreation.gov/api/v1/"
BASE_AVAIL_URL = 'https://www.recreation.gov/api/camps/availability/campground/'

def _format_date(date):
    """
    Converts a datetime or string to a datetime object.

    Args:
        date (str or datetime): Date as a string or datetime object.

    Returns:
        datetime: Converted datetime object.

    Raises:
        ValueError: If the string cannot be parsed.
        TypeError: If input is not str or datetime.
    """
    if isinstance(date, datetime):
        return date
    if isinstance(date, str):
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
            try:
                return datetime.strptime(date, fmt)
            except ValueError:
                continue
        raise ValueError(f"Cannot parse date string: {date}")
    raise TypeError(f"Date must be str or datetime, got {type(date)}")

def _max_vehicle_length(site):
    """Longest vehicle (feet) any permitted non-tent equipment allows; 0 if unstated."""
    lengths = [int(e.get('MaxLength') or 0) for e in site.get('PERMITTEDEQUIPMENT') or []
               if (e.get('EquipmentName') or '').lower() != 'tent']
    return max(lengths, default=0)

def get_campground_data(campground_id):
    """
    Retrieves site data for a campground by its facility ID.

    Args:
        campground_id (int or str): Campground facility ID.

    Returns:
        pd.DataFrame: DataFrame of campsite details.
    """
    headers = {'apikey': API_KEY}
    response = requests.get(BASE_URL + f'facilities/{campground_id}/campsites', headers=headers, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    rows = []
    for site in response.json()['RECDATA']:
        attribut_keys = [
            "Capacity/Size Rating",
            "Location Rating",
            "Picnic Table",
            "Fire Pit",
            "GRILLS",
            "BBQ",
        ]
        attribute_dict = {}
        for attribute in site['ATTRIBUTES']:
            if attribute['AttributeName'] in attribut_keys:
                attribute_dict[attribute['AttributeName']] = attribute['AttributeValue']
        row = {
            'CampsiteName': site.get('CampsiteName'),
            'CampsiteID': site.get('CampsiteID'),
            'CampsiteReservable': site.get('CampsiteReservable'),
            'CampsiteType': site.get('CampsiteType'),
            'CampsiteLatitude': site.get('CampsiteLatitude'),
            'CampsiteLongitude': site.get('CampsiteLongitude'),
            'Loop': site.get('Loop'),
            'TentsPermitted': 'tent' in [equip['EquipmentName'].lower() for equip in site.get('PERMITTEDEQUIPMENT', [])],
            'TypeOfUse': site.get('TypeOfUse'),
        }
        row['Category'] = categorize_site(site)
        row['MaxVehicleLength'] = _max_vehicle_length(site)
        row.update(attribute_dict)
        rows.append(row)
    return pd.DataFrame(rows)

def month_starts(start_date, end_date):
    """First day of every month containing a night in [start_date, end_date)."""
    months = []
    cursor = start_date.replace(day=1)
    while cursor < end_date:
        months.append(cursor)
        cursor = (cursor + timedelta(days=32)).replace(day=1)
    return months

def fetch_month(campground_id, month_start):
    """
    One month of recreation.gov's availability feed.

    Returns:
        dict: {campsite_id: {'availabilities': {'YYYY-MM-DDT00:00:00Z': status}, ...}}
    """
    headers = {'User-Agent': 'Mozilla/5.0 (compatible; CampFinderBot/1.0)'}
    date_str = f"{month_start.year}-{month_start.month:02d}-01T00%3A00%3A00.000Z"
    response = requests.get(f"{BASE_AVAIL_URL}{campground_id}/month?start_date={date_str}",
                            headers=headers, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    return response.json()['campsites']

def night_key(date):
    """The availability feed's key for one night."""
    return f"{date.strftime('%Y-%m-%d')}T00:00:00Z"

def get_campground_availability(campground_id, start_date, end_date=None):
    """
    Retrieves site availability for a campground during a specified date range.

    Args:
        campground_id (int or str): Campground facility ID.
        start_date (str or datetime): Start date of the search.
        end_date (str or datetime, optional): End date of the search. Defaults to one night.

    Returns:
        pd.DataFrame: DataFrame of campsite availability for the requested dates.
        'Available' is Available, Partial or Unavailable; 'Nights' lists the
        open nights as comma-separated ISO dates.
    """
    start_date = _format_date(start_date)
    if end_date is None:
        end_date = start_date + timedelta(days=1)
    else:
        end_date = _format_date(end_date)
    nights = [start_date + timedelta(days=i) for i in range((end_date - start_date).days)]

    availability_data = {}
    for month_start in month_starts(start_date, end_date):
        for campsite_id, site_data in fetch_month(campground_id, month_start).items():
            if campsite_id not in availability_data:
                availability_data[campsite_id] = site_data
            else:
                availability_data[campsite_id]['availabilities'].update(site_data['availabilities'])

    df = get_campground_data(campground_id).set_index('CampsiteID')
    df['Available'] = 'Unavailable'
    df['Nights'] = ''

    for campsite_id, site_data in availability_data.items():
        if campsite_id not in df.index:
            continue
        open_nights = [n.strftime('%Y-%m-%d') for n in nights
                       if site_data['availabilities'].get(night_key(n)) == 'Available']
        if open_nights:
            df.loc[campsite_id, 'Available'] = 'Available' if len(open_nights) == len(nights) else 'Partial'
            df.loc[campsite_id, 'Nights'] = ','.join(open_nights)
    return df.reset_index()
