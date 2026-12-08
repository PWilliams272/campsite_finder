"""Catalog, site types, filtering and search. No network."""
import gzip
import json
import os
import shutil
import subprocess
import unittest
from unittest import mock

from tests.test_alerts import ALERT, TempData  # also sets the test environment

import pandas as pd

from campsite_finder import availability, catalog, notify
from campsite_finder.access_tokens import generate_access_token
from campsite_finder.app import create_app, routes
from campsite_finder.config_utils import group_campgrounds_by_area, normalize_config_value
from campsite_finder.site_types import categorize

ENTRY = {'id': '232447', 'name': 'Upper Pines', 'area': 'Yosemite National Park', 'state': 'California',
         'org': 'National Park Service', 'lat': 37.7, 'lon': -119.5, 'reservable': True, 'sites': 2}


class SiteTypeTests(unittest.TestCase):
    def test_categories(self):
        cases = {
            'STANDARD NONELECTRIC': 'standard', 'TENT ONLY ELECTRIC': 'tent', 'RV NONELECTRIC': 'rv',
            'GROUP TENT ONLY AREA NONELECTRIC': 'group', 'GROUP PICNIC AREA': 'day_use', 'WALK TO': 'walk_to',
            'HIKE TO': 'walk_to', 'CABIN ELECTRIC': 'cabin', 'EQUESTRIAN NONELECTRIC': 'equestrian',
            'BOAT IN': 'boat', 'MANAGEMENT': 'management', 'ZONE': 'other', None: 'other',
        }
        for raw, expected in cases.items():
            self.assertEqual(categorize(raw), expected, raw)
        self.assertEqual(categorize('STANDARD NONELECTRIC', 'Day'), 'day_use')


class CatalogTests(TempData):
    def test_summary_skips_unbookable(self):
        sites = [
            {'CampsiteType': 'RV ELECTRIC', 'CampsiteReservable': True,
             'PERMITTEDEQUIPMENT': [{'EquipmentName': 'RV', 'MaxLength': 30}, {'EquipmentName': 'Tent', 'MaxLength': 99}]},
            {'CampsiteType': 'MANAGEMENT', 'CampsiteReservable': True},
            {'CampsiteType': 'STANDARD NONELECTRIC', 'CampsiteReservable': False},
        ]
        self.assertEqual(catalog.summarize_sites(sites), ({'rv': 1}, 30))

    def test_names_are_tidied(self):
        self.assertEqual(catalog.clean_name("(LAKE ALPINE)  O'NEIL CAMPGROUND"), "(Lake Alpine) O'neil Campground")

    def test_build_keeps_site_types_and_refuses_collapse(self):
        catalog.save_catalog({'232447': dict(ENTRY, types={'tent': 2}, types_checked='2099-01-01')})
        with mock.patch.object(catalog, 'fetch_campgrounds', return_value={'232447': dict(ENTRY)}):
            self.assertEqual(catalog.build()['232447']['types'], {'tent': 2})
        with mock.patch.object(catalog, 'fetch_campgrounds', return_value={}):
            with self.assertRaises(RuntimeError):
                catalog.build()

    def test_batch_stops_before_timeout_and_resumes(self):
        found = {i: dict(ENTRY, id=i) for i in ('1', '2', '3')}
        remaining = iter([800, 800, 10])
        with mock.patch.object(catalog, 'fetch_campgrounds', side_effect=lambda: {k: dict(v) for k, v in found.items()}), \
                mock.patch.object(catalog, 'fetch_site_summary', return_value=({'tent': 1}, 0)) as fetch, \
                mock.patch.object(catalog.time, 'sleep'):
            catalog.build(with_types=True, time_left=lambda: next(remaining))
            self.assertEqual(fetch.call_count, 2)
            catalog.build(with_types=True)
            self.assertEqual(fetch.call_count, 3)

    def test_catalog_routes(self):
        self.write({'t1': ALERT})
        catalog.save_catalog({'232447': ENTRY})
        routes._catalog_cache.clear()
        self.addCleanup(routes._catalog_cache.clear)
        client = create_app().test_client()
        response = client.get('/api/catalog', headers={'Accept-Encoding': 'gzip'})
        self.assertEqual(json.loads(gzip.decompress(response.data))['campgrounds'][0]['id'], '232447')
        etag = response.headers['ETag']
        self.assertEqual(client.get('/api/catalog', headers={'If-None-Match': etag}).status_code, 304)
        self.assertEqual(client.get('/edit_config/t1/catalog').status_code, 403)
        self.assertEqual(client.get(f'/edit_config/t1/catalog?token={generate_access_token("t1")}').status_code, 200)

    def test_grouping_by_area(self):
        conf = {'campgrounds': {'Upper Pines': '232447', 'Mystery': '1'}}
        self.assertEqual(group_campgrounds_by_area(conf, {'232447': ENTRY}),
                         [('Yosemite National Park', [('Upper Pines', '232447')]), (None, [('Mystery', '1')])])


class FilterTests(unittest.TestCase):
    def sites(self):
        rows = [('1', 'standard', 20), ('2', 'rv', 40), ('3', 'group', 0), ('4', 'management', 0)]
        return pd.DataFrame([
            {'CampsiteName': n, 'CampsiteID': n, 'CampsiteReservable': True, 'TentsPermitted': True,
             'Available': 'Available', 'Category': c, 'MaxVehicleLength': length} for n, c, length in rows])

    def names(self, **filters):
        with mock.patch.object(availability, 'get_campground_availability', return_value=self.sites()):
            result = availability.check_available(dict(ALERT, campgrounds={'A': '1'}, **filters))
        return list(result['CampsiteName'])

    def test_filters(self):
        self.assertEqual(self.names(), ['1', '2', '3'])  # never management
        self.assertEqual(self.names(site_types=['group']), ['3'])
        self.assertEqual(self.names(vehicle_length=30), ['2'])

    def test_filter_values_are_cleaned(self):
        conf = normalize_config_value(dict(ALERT, site_types=['rv', 'bogus'], vehicle_length='abc'))
        self.assertEqual((conf['site_types'], conf['vehicle_length']), (['rv'], None))

    def test_email_shows_site_type(self):
        body = notify.format_email({'A': ['7']}, {}, ALERT, {'A': {'7': '99'}}, {'A': {'7': {'type': 'Tent only'}}})
        self.assertIn('Tent only', body)


@unittest.skipUnless(shutil.which('node'), 'node not installed')
class SearchScriptTests(unittest.TestCase):
    def test_search(self):
        path = os.path.join(os.path.dirname(__file__), '..', 'campsite_finder', 'app', 'static', 'js', 'search.js')
        entries = [
            dict(ENTRY, types={'standard': 2}),
            dict(ENTRY, id='2', name='Convict Lake', area='Inyo National Forest', types={'rv': 5}),
            dict(ENTRY, id='3', name='Walk-up Only', area='Inyo National Forest', reservable=False),
            dict(ENTRY, id='4', name='Fallen Leaf', area='Lake Tahoe Basin', state='Nevada'),
        ]
        script = f'''
            const S = require({json.dumps(os.path.abspath(path))});
            const c = S.prepare({json.dumps(entries)});
            const ids = (q, o) => S.search(c, q, o).campgrounds.map(x => x.id).sort();
            console.log(JSON.stringify({{
                partial: ids('uppe pin'), forest: S.search(c, 'inyo nf').areas, lake: ids('lake'),
                state: ids('lake', {{state: 'Nevada'}}), type: S.search(c, 'national', {{types: ['rv']}}).campgrounds.map(x => x.id), empty: ids('')
            }}));'''
        out = json.loads(subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out['partial'], ['232447'])
        self.assertEqual(out['forest'], [{'name': 'Inyo National Forest', 'count': 1, 'matching': 1}])
        self.assertEqual(out['lake'], ['2', '4'])
        self.assertEqual(out['state'], ['4'])
        # Campgrounds without the type stay listed, after those that have it.
        self.assertEqual(out['type'], ['2', '232447'])
        self.assertEqual(out['empty'], [])


if __name__ == '__main__':
    unittest.main()
