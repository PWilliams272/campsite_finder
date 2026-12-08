"""Alert behaviour tests. Local storage in a temp directory; no network, no email."""
import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

os.environ.setdefault('RECREATION_GOV_API_KEY', 'test-only')
os.environ['CAMPSITE_FINDER_MODE'] = 'local'
os.environ['CAMPSITE_FINDER_SECRET_KEY'] = 'test-only'

import pandas as pd

from campsite_finder import availability, campground_info, main, notify
from campsite_finder.access_tokens import generate_access_token
from campsite_finder.app import create_app

ALERT = {
    'name': 'Test', 'start_date': '2099-06-01', 'end_date': '2099-06-03',
    'national_parks': {}, 'campgrounds': {'Upper Pines': '232447', 'Lower Pines': '232450'},
    'email_to': ['a@example.com'], 'partial': False, 'tents_permitted': False,
    'active': True, 'owner_id': '7',
}


def frame(*rows, failed=()):
    df = pd.DataFrame(
        [{'CampgroundName': c, 'CampsiteName': s, 'CampsiteID': s, 'Available': a} for c, s, a in rows],
        columns=availability.RESULT_COLUMNS)
    df.attrs['failed_campgrounds'] = list(failed)
    return df


class TempData(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = directory.name
        env = mock.patch.dict(os.environ, {'CAMPSITE_FINDER_LOCAL_DATA': self.dir})
        env.start()
        self.addCleanup(env.stop)
        campground_info._cache.clear()
        info = mock.patch.object(campground_info, 'fetch_info', return_value={})
        self.fetch_info = info.start()
        self.addCleanup(info.stop)

    def write(self, configs):
        with open(os.path.join(self.dir, 'config.json'), 'w') as f:
            json.dump(configs, f)

    def read(self):
        with open(os.path.join(self.dir, 'config.json')) as f:
            return json.load(f)


class CheckerTests(TempData):
    def run_check(self, current, params=ALERT, send_error=None):
        with mock.patch.object(main, 'check_available', return_value=current), \
                mock.patch.object(main, 'send_email', side_effect=send_error) as send:
            main.process_config_key('k', params)
        return send

    def age_notifications(self, minutes):
        state = main.load_pickle('k_notified.pkl')
        old = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
        main.save_pickle({c: {s: old for s in sites} for c, sites in state.items()}, 'k_notified.pkl')

    def test_reopening_after_cart_hold_is_announced(self):
        open_ = frame(('Upper Pines', '1', 'Available'))
        self.assertEqual(self.run_check(open_).call_count, 1)
        self.run_check(frame())
        self.age_notifications(16)
        self.assertEqual(self.run_check(open_).call_count, 1)

    def test_flicker_within_cooldown_is_quiet(self):
        open_ = frame(('Upper Pines', '1', 'Available'))
        self.run_check(open_)
        self.run_check(frame())
        self.assertEqual(self.run_check(open_).call_count, 0)

    def test_failed_fetch_does_not_reannounce(self):
        open_ = frame(('Upper Pines', '1', 'Available'))
        self.run_check(open_)
        self.age_notifications(60)
        self.run_check(frame(failed=['Upper Pines']))
        self.assertEqual(self.run_check(open_).call_count, 0)

    def test_failed_send_is_retried(self):
        open_ = frame(('Upper Pines', '1', 'Available'))
        with self.assertRaises(RuntimeError):
            self.run_check(open_, send_error=RuntimeError('SES down'))
        self.assertEqual(self.run_check(open_).call_count, 1)

    def test_edited_alert_starts_fresh(self):
        open_ = frame(('Upper Pines', '1', 'Available'))
        self.run_check(open_)
        edited = dict(ALERT, start_date='2099-07-01', end_date='2099-07-03')
        self.assertEqual(self.run_check(open_, params=edited).call_count, 1)

    def test_partial_notice_does_not_hide_full_opening(self):
        params = dict(ALERT, partial=True)
        self.run_check(frame(('Upper Pines', '1', 'Partial')), params=params)
        send = self.run_check(frame(('Upper Pines', '1', 'Available')), params=params)
        self.assertEqual(send.call_count, 1)


class WebTests(TempData):
    def setUp(self):
        super().setUp()
        self.write({'t1': ALERT})
        self.client = create_app().test_client()
        self.token = generate_access_token('t1')

    def url(self, route):
        return f'/{route}/t1?token={self.token}'

    def add(self, value, **kwargs):
        with mock.patch.object(notify, 'send_email', **kwargs) as send:
            response = self.client.post('/add_config', json={'key': 't1', 'value': value},
                                        headers={'X-Auth-User-Id': '8'})
        return response, send

    def test_edit_page_sends_campgrounds_with_ids(self):
        html = self.client.get(self.url('edit_config')).get_data(as_text=True)
        prepop = json.loads(re.search(r'const PREPOP_CONFIG = (.*);', html).group(1))
        self.assertEqual(prepop['campgrounds'], ALERT['campgrounds'])

    def test_edit_rejects_campgrounds_without_ids(self):
        response = self.client.post(self.url('edit_config'), json={'value': {'campgrounds': {'0': 'Upper Pines'}}})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.read()['t1']['campgrounds'], ALERT['campgrounds'])

    def test_new_alert_cannot_overwrite_another(self):
        response, _ = self.add(dict(ALERT, name='Intruder'))
        self.assertEqual(response.status_code, 200)
        configs = self.read()
        self.assertEqual(len(configs), 2)
        self.assertEqual(configs['t1']['name'], 'Test')

    def test_recipient_limit(self):
        response, send = self.add(dict(ALERT, email_to=[f'{i}@example.com' for i in range(6)]))
        self.assertEqual(response.status_code, 400)
        send.assert_not_called()

    def test_welcome_email_failure_still_saves(self):
        response, _ = self.add(ALERT, side_effect=RuntimeError('SES down'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('warning', response.get_json())
        self.assertEqual(len(self.read()), 2)

    def test_unsubscribe_needs_confirmation(self):
        self.assertEqual(self.client.get(self.url('quick_disable')).status_code, 200)
        self.assertTrue(self.read()['t1']['active'])
        self.assertEqual(self.client.post(self.url('quick_disable')).status_code, 200)
        self.assertFalse(self.read()['t1']['active'])


if __name__ == '__main__':
    unittest.main()
