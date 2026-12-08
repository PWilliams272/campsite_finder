"""Calendar counts and email content. No network, no email."""
import unittest
from datetime import date
from unittest import mock

from tests.test_alerts import ALERT, TempData, frame  # also sets the test environment

import pandas as pd

from campsite_finder import calendar_view, notify, recreationgov
from campsite_finder.access_tokens import generate_access_token
from campsite_finder.app import create_app

SITES = pd.DataFrame([
    {'CampsiteID': i, 'CampsiteName': i, 'CampsiteReservable': True, 'Category': c,
     'MaxVehicleLength': 20, 'TentsPermitted': True, 'Loop': 'A'}
    for i, c in (('1', 'standard'), ('2', 'standard'), ('3', 'group'))])


def feed(**by_site):
    return {site.lstrip('s'): {'availabilities': {f'2099-06-0{day}T00:00:00Z': status
                                                  for day, status in enumerate(statuses, 1)}}
            for site, statuses in by_site.items()}


MONTH = feed(s1=['Available', 'Available', 'NYR', 'Closed'], s2=['Available', 'Reserved', 'NYR', 'Closed'],
             s3=['Available', 'Available', 'NYR', 'Closed'])


class Feeds(TempData):
    def setUp(self):
        super().setUp()
        calendar_view._cache.clear()
        for name, value in (('get_campground_data', SITES), ('fetch_month', MONTH)):
            patcher = mock.patch.object(recreationgov, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)


class CalendarTests(Feeds):
    def test_counts_follow_the_alert_filters(self):
        result = calendar_view.nightly_counts(
            '1', date(2099, 6, 1), date(2099, 6, 5), {'site_types': ['standard'], 'tents_permitted': False},
            stay=(date(2099, 6, 1), date(2099, 6, 3)))
        self.assertEqual(result['sites'], 2)
        self.assertEqual([n['available'] for n in result['nights']], [2, 1, 0, 0])
        self.assertEqual([n['state'] for n in result['nights']], ['open', 'open', 'unreleased', 'closed'])
        self.assertEqual(result['whole_stay'], 1)

    def test_unreleased_with_some_sites_closed(self):
        self.assertEqual(calendar_view.night_state(['NYR', 'NYR', 'Closed']), 'unreleased')
        self.assertEqual(calendar_view.night_state(['NYR', 'Reserved']), 'full')

    def test_availability_marks_open_nights(self):
        with mock.patch.object(recreationgov, 'get_campground_data', return_value=SITES.copy()):
            df = recreationgov.get_campground_availability('1', '2099-06-01', '2099-06-03').set_index('CampsiteID')
        self.assertEqual(df.loc['1', 'Available'], 'Available')
        self.assertEqual(df.loc['2', 'Available'], 'Partial')
        self.assertEqual(df.loc['2', 'Nights'], '2099-06-01')

    def test_empty_feed_is_not_an_error(self):
        with mock.patch.object(recreationgov, 'fetch_month', return_value={}):
            df = recreationgov.get_campground_availability('1', '2099-06-01', '2099-06-03')
        self.assertEqual(set(df['Available']), {'Unavailable'})

    def test_routes(self):
        self.write({'t1': ALERT})
        client = create_app().test_client()
        query = 'start=2099-06-01&end=2099-06-05'
        self.assertEqual(client.get(f'/api/availability/1?{query}').get_json()['sites'], 3)
        self.assertEqual(client.get('/api/availability/1?start=2099-01-01&end=2099-12-01').status_code, 400)
        self.assertEqual(client.get(f'/api/availability/x?{query}').status_code, 400)
        self.assertEqual(client.get(f'/edit_config/t1/availability/1?{query}&token=bad').status_code, 403)
        token = generate_access_token('t1')
        self.assertEqual(client.get(f'/edit_config/t1/availability/1?{query}&token={token}').status_code, 200)


class EmailTests(unittest.TestCase):
    PARAMS = dict(ALERT, partial=True, site_types=['standard'], vehicle_length=20)

    def test_alert_restates_the_request_and_open_nights(self):
        body = notify.format_email(
            {}, {'Upper Pines': ['7']}, self.PARAMS, {'Upper Pines': {'7': '99'}},
            {'Upper Pines': {'7': {'loop': 'Loop <b>', 'nights': ['2099-06-02']}}})
        for expected in ('Your alert', '2 nights', 'Lower Pines', 'Standard', 'Fits a 20 ft vehicle',
                         '1 of 2 nights', 'campsites/99', 'Loop &lt;b&gt;'):
            self.assertIn(expected, body)

    def test_partial_openings_ignored_unless_asked_for(self):
        self.assertIsNone(notify.format_email({}, {'Upper Pines': ['7']}, ALERT))

    def test_long_lists_are_capped(self):
        body = notify.format_email({'Upper Pines': [str(i) for i in range(40)]}, {}, ALERT)
        self.assertIn('15 more sites', body)

    def test_subject(self):
        subject = notify.email_subject({'Upper Pines': ['1', '2']}, {}, ALERT)
        self.assertEqual(subject, '2 sites open at Upper Pines (Jun 1 - Jun 3)')


if __name__ == '__main__':
    unittest.main()
