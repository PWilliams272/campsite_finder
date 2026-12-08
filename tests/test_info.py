"""Shelter sites, campground details and release reminders. No network, no email."""
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from tests.test_alerts import ALERT, TempData  # also sets the test environment

import pandas as pd

from campsite_finder import availability, campground_info, catalog, main, notify
from campsite_finder.app import create_app
from campsite_finder.site_types import categorize

BLOCK = {'facility_rules': {'reservationWindow': {'value': 5, 'units': ''}, 'blockReleaseDay': {'value': 15}},
         'amenities': {'Vault Toilets': '', 'Drinking Water': '', 'Dump Station': ''},
         'important_dates': [{'start_date': '2099-06-02T00:00:00Z', 'end_date': '2099-06-05T00:00:00Z',
                              'description': '<p>Loop A &amp; B</p>'}]}


class ShelterTests(unittest.TestCase):
    def test_shade_shelter_is_an_ordinary_site(self):
        self.assertEqual(categorize('SHELTER NONELECTRIC', 'Overnight', ['RV', 'Tent']), 'standard')
        self.assertEqual(categorize('OVERNIGHT SHELTER ELECTRIC', 'Overnight', ['Tent']), 'tent')

    def test_huts_stay_shelters(self):
        self.assertEqual(categorize('SHELTER NONELECTRIC', 'Overnight', ['Tent'], 'Hike-In'), 'cabin')
        self.assertEqual(categorize('SHELTER NONELECTRIC', 'Overnight', []), 'cabin')
        self.assertEqual(categorize('CABIN ELECTRIC', 'Overnight', ['RV']), 'cabin')
        self.assertEqual(categorize('GROUP SHELTER NONELECTRIC', 'Overnight', ['Tent']), 'group')

    def test_unrecorded_type_passes_type_filters(self):
        sites = pd.DataFrame([{'CampsiteReservable': True, 'Category': c, 'MaxVehicleLength': 0,
                               'TentsPermitted': True} for c in ('other', 'cabin', 'standard')])
        kept = availability.filter_sites(sites, {'site_types': ['standard']})
        self.assertEqual(list(kept['Category']), ['other', 'standard'])


class InfoTests(unittest.TestCase):
    def setUp(self):
        self.info = campground_info.summarize(BLOCK)

    def release_day(self, arrival, info):
        return campground_info.release_for(arrival, info)['opens'].date()

    def test_monthly_block_release(self):
        # recreation.gov's example: on January 15, arrivals May 15 to June 14 open.
        self.assertEqual(self.release_day(date(2027, 5, 15), self.info), date(2027, 1, 15))
        self.assertEqual(self.release_day(date(2027, 6, 14), self.info), date(2027, 1, 15))
        self.assertEqual(self.release_day(date(2027, 5, 14), self.info), date(2026, 12, 15))

    def test_rolling_release_and_estimate(self):
        listed = {'window': 4, 'window_unit': 'months'}
        self.assertEqual(self.release_day(date(2027, 6, 30), listed), date(2027, 2, 28))
        guess = campground_info.release_for(date(2027, 6, 8), {})
        self.assertTrue(guess['estimated'])
        self.assertEqual(guess['opens'].date(), date(2026, 12, 8))

    def test_amenities_and_closures(self):
        self.assertEqual(self.info['toilets'], ['Vault Toilets'])
        self.assertEqual(self.info['water'], ['Drinking Water'])
        self.assertEqual(len(campground_info.closures_between(self.info, date(2099, 6, 1), date(2099, 6, 3))), 1)
        self.assertEqual(campground_info.closures_between(self.info, date(2099, 6, 6), date(2099, 6, 8)), [])

    def test_catalog_extras(self):
        extras = catalog.extras_from_search({
            'price_range': {'amount_min': 20, 'amount_max': 36}, 'average_rating': 4.386, 'number_of_ratings': 9,
            'preview_image_url': 'https://cdn.example/x.webp'})
        self.assertEqual((extras['price'], extras['rating']), ([20, 36], 4.4))
        self.assertEqual(catalog.extras_from_search({'preview_image_url': 'javascript:1'}), {})


class ReminderTests(TempData):
    PARAMS = dict(ALERT, start_date='2027-05-20', end_date='2027-05-22', campgrounds={'Upper Pines': '232447'})
    OPENS = datetime(2027, 1, 15, 15, tzinfo=timezone.utc)  # 10 a.m. Eastern

    def run_at(self, before, params=None):
        with mock.patch.object(main, 'send_email') as send:
            main.send_release_reminders('k', params or self.PARAMS, now=self.OPENS - before)
        return send

    def test_one_reminder_the_day_before(self):
        self.fetch_info.return_value = BLOCK
        self.assertEqual(self.run_at(timedelta(days=3)).call_count, 0)
        send = self.run_at(timedelta(hours=23))
        self.assertEqual(send.call_count, 1)
        self.assertIn('Fri, Jan 15 at 7:00 AM Pacific', send.call_args[0][0])
        self.assertEqual(self.run_at(timedelta(hours=1)).call_count, 0)

    def test_no_reminder_once_open_or_switched_off(self):
        self.fetch_info.return_value = BLOCK
        self.assertEqual(self.run_at(timedelta(hours=-1)).call_count, 0)
        off = dict(self.PARAMS, release_reminder=False)
        self.assertEqual(self.run_at(timedelta(hours=2), off).call_count, 0)

    def test_welcome_email_warns_about_closures(self):
        self.fetch_info.return_value = BLOCK
        self.write({})
        with mock.patch.object(notify, 'send_email') as send:
            create_app().test_client().post('/add_config', json={'value': ALERT}, headers={'X-Auth-User-Id': '8'})
        body = send.call_args[0][1]
        self.assertIn('Loop A &amp; B', body)
        self.assertIn('not bookable yet', body)

    def test_details_route(self):
        self.fetch_info.return_value = BLOCK
        client = create_app().test_client()
        data = client.get('/api/campground/232447?from=2099-06-01&to=2099-06-03').get_json()
        self.assertEqual(len(data['trip']['closures']), 1)
        self.assertIsNotNone(data['trip']['release'])
        self.assertEqual(client.get('/api/campground/abc').status_code, 400)


if __name__ == '__main__':
    unittest.main()
