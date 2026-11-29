import os
from datetime import datetime, time, timedelta
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuthToken, User

from .models import Location, Pallet, Shuttle
from .reports import activity_queryset, occupancy_history

PASSWORD = 'correct-horse-9'


def client_for(user):
    raw_key, _ = AuthToken.issue(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Token {raw_key}')
    return client


def load_payload(**overrides):
    payload = {
        'pallet_number': 'PLT-5001',
        'barcode': '4006381339999',
        'product': 'Steel bolts M8',
        'quantity': 100,
        'location': 'B2',
    }
    payload.update(overrides)
    return payload


class WarehouseTestCase(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin1', password=PASSWORD, role=User.Role.ADMIN)
        self.tech = User.objects.create_user('tech1', password=PASSWORD, role=User.Role.TECHNICIAN)
        self.auditor = User.objects.create_user('aud1', password=PASSWORD, role=User.Role.AUDITOR)
        self.tech_client = client_for(self.tech)
        self.auditor_client = client_for(self.auditor)
        self.admin_client = client_for(self.admin)

    def load(self, **overrides):
        return self.tech_client.post('/api/warehouse/pallets/load/', load_payload(**overrides), format='json')


class MapAndViewingTests(WarehouseTestCase):
    def test_grid_has_25_cells_with_a1_as_transfer_point(self):
        response = self.auditor_client.get('/api/warehouse/map/')
        self.assertEqual(response.status_code, 200)
        cells = response.data['cells']
        self.assertEqual(len(cells), 25)
        transfer = [cell for cell in cells if cell['kind'] == 'transfer']
        self.assertEqual([cell['label'] for cell in transfer], ['A1'])
        self.assertEqual(response.data['summary'], {'occupied': 0, 'free': 24, 'total_storage': 24})

    def test_every_role_can_view_map_pallets_and_shuttle(self):
        Shuttle.objects.create(identifier='SHT-01', battery_percent=80)
        for client in (self.tech_client, self.auditor_client, self.admin_client):
            for path in ('/api/warehouse/map/', '/api/warehouse/pallets/', '/api/shuttle/'):
                self.assertEqual(client.get(path).status_code, 200, path)

    def test_anonymous_users_are_rejected(self):
        for path in ('/api/warehouse/map/', '/api/shuttle/', '/api/dashboard/'):
            self.assertEqual(APIClient().get(path).status_code, 401, path)

    def test_shuttle_without_a_record_is_a_clear_404(self):
        self.assertEqual(self.tech_client.get('/api/shuttle/').status_code, 404)

    def test_shuttle_returns_database_values(self):
        Shuttle.objects.create(identifier='SHT-01', status='charging', battery_percent=42)
        data = self.tech_client.get('/api/shuttle/').data
        self.assertEqual((data['identifier'], data['status'], data['battery_percent']), ('SHT-01', 'charging', 42))

    def test_health_endpoint_needs_no_login(self):
        self.assertEqual(APIClient().get('/health/').status_code, 200)


class LoadTests(WarehouseTestCase):
    def test_technician_loads_a_pallet(self):
        response = self.load()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['pallet']['location'], 'B2')
        self.assertEqual(response.data['summary'], {'occupied': 1, 'free': 23, 'total_storage': 24})
        cell = next(c for c in self.tech_client.get('/api/warehouse/map/').data['cells'] if c['label'] == 'B2')
        self.assertEqual(cell['pallet']['pallet_number'], 'PLT-5001')
        pallet = Pallet.objects.get()
        self.assertEqual((pallet.status, pallet.loaded_by), ('stored', self.tech))

    def test_admin_can_load_too(self):
        response = self.admin_client.post('/api/warehouse/pallets/load/', load_payload(), format='json')
        self.assertEqual(response.status_code, 201)

    def test_auditor_cannot_load(self):
        response = self.auditor_client.post('/api/warehouse/pallets/load/', load_payload(), format='json')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Pallet.objects.count(), 0)

    def test_input_is_normalised(self):
        response = self.load(pallet_number=' plt-5001 ', product='  Steel   bolts  ', location=' b2 ')
        self.assertEqual(response.status_code, 201)
        pallet = Pallet.objects.get()
        self.assertEqual((pallet.pallet_number, pallet.product, pallet.location.label), ('PLT-5001', 'Steel bolts', 'B2'))

    def test_transfer_point_is_not_a_destination(self):
        response = self.load(location='A1')
        self.assertEqual(response.status_code, 400)
        self.assertIn('location', response.data)

    def test_invalid_input_is_reported_per_field(self):
        cases = {
            'location': ['F9', 'B6', '', 'ZZZ'],
            'quantity': [0, -3, 'many', 1_000_001, 2.5],
            'product': ['', '   '],
            'pallet_number': ['', '!!', 'x' * 41],
            'barcode': ['12', 'has space', 'x' * 65],
        }
        for field, values in cases.items():
            for value in values:
                response = self.load(**{field: value})
                self.assertEqual(response.status_code, 400, f'{field}={value!r}')
                self.assertIn(field, response.data, f'{field}={value!r}')
        self.assertEqual(Pallet.objects.count(), 0)

    def test_missing_fields_are_rejected(self):
        response = self.tech_client.post('/api/warehouse/pallets/load/', {}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            set(response.data), {'pallet_number', 'barcode', 'product', 'quantity', 'location'}
        )

    def test_occupied_location_is_a_conflict(self):
        self.load()
        response = self.load(pallet_number='PLT-5002', barcode='4006381330000')
        self.assertEqual(response.status_code, 409)
        self.assertIn('already occupied', response.data['detail'])
        self.assertEqual(Pallet.objects.count(), 1)

    def test_duplicate_pallet_number_and_barcode_are_rejected(self):
        self.load()
        same_number = self.load(barcode='4006381330000', location='C3')
        self.assertEqual(same_number.status_code, 400)
        self.assertIn('pallet_number', same_number.data)
        same_barcode = self.load(pallet_number='PLT-5002', location='C3')
        self.assertEqual(same_barcode.status_code, 400)
        self.assertIn('barcode', same_barcode.data)
        both = self.load(location='C3')
        self.assertEqual({'pallet_number', 'barcode'}, set(both.data))

    def test_pallet_number_check_ignores_case(self):
        self.load()
        response = self.load(pallet_number='plt-5001', barcode='4006381330000', location='C3')
        self.assertEqual(response.status_code, 400)

    def test_failed_load_leaves_no_partial_records(self):
        self.load()
        self.load(pallet_number='PLT-5002', barcode='4006381330000')
        self.assertEqual(Pallet.objects.count(), 1)
        self.assertEqual(activity_queryset().count(), 1)

    def test_database_rejects_two_stored_pallets_in_one_location(self):
        from django.db import IntegrityError, transaction

        self.load()
        location = Location.objects.get(label='B2')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pallet.objects.create(
                pallet_number='PLT-9', barcode='99999999', product='x', quantity=1, location=location
            )


class UnloadTests(WarehouseTestCase):
    def unload(self, label='B2', client=None):
        return (client or self.tech_client).post(f'/api/warehouse/locations/{label}/unload/')

    def test_unload_frees_the_location_and_keeps_history(self):
        self.load()
        response = self.unload()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['summary']['occupied'], 0)
        pallet = Pallet.objects.get()
        self.assertEqual(pallet.status, 'unloaded')
        self.assertEqual((pallet.unloaded_by, pallet.location.label), (self.tech, 'B2'))
        self.assertEqual([event['action'] for event in activity_queryset()], ['unload', 'load'])
        cell = next(c for c in self.tech_client.get('/api/warehouse/map/').data['cells'] if c['label'] == 'B2')
        self.assertIsNone(cell['pallet'])

    def test_unloading_an_empty_location_is_a_clear_404(self):
        response = self.unload()
        self.assertEqual(response.status_code, 404)
        self.assertIn('no pallet', response.data['detail'])

    def test_unloading_twice_fails_the_second_time(self):
        self.load()
        self.assertEqual(self.unload().status_code, 200)
        self.assertEqual(self.unload().status_code, 404)

    def test_transfer_point_and_unknown_locations_cannot_be_unloaded(self):
        self.assertEqual(self.unload('A1').status_code, 400)
        self.assertEqual(self.unload('Z9').status_code, 400)

    def test_auditor_cannot_unload(self):
        self.load()
        self.assertEqual(self.unload(client=self.auditor_client).status_code, 403)
        self.assertEqual(Pallet.objects.get().status, 'stored')

    def test_identifiers_can_be_reused_after_unload(self):
        self.load()
        self.unload()
        again = self.load()
        self.assertEqual(again.status_code, 201)
        self.assertEqual(Pallet.objects.count(), 2)
        self.assertEqual(Pallet.objects.filter(status='stored').count(), 1)

    def test_lowercase_location_in_url_is_accepted(self):
        self.load()
        self.assertEqual(self.unload('b2').status_code, 200)


class PalletListTests(WarehouseTestCase):
    def setUp(self):
        super().setUp()
        self.load()
        self.load(pallet_number='PLT-5002', barcode='4006381330002', product='Copper wire', location='C3')
        self.load(pallet_number='PLT-5003', barcode='4006381330003', product='Copper tape', location='D4')
        self.tech_client.post('/api/warehouse/locations/D4/unload/')

    def test_default_list_shows_stored_pallets_only(self):
        data = self.auditor_client.get('/api/warehouse/pallets/').data
        self.assertEqual(data['count'], 2)

    def test_status_filter_and_search(self):
        unloaded = self.auditor_client.get('/api/warehouse/pallets/?status=unloaded').data
        self.assertEqual([p['pallet_number'] for p in unloaded['results']], ['PLT-5003'])
        search = self.auditor_client.get('/api/warehouse/pallets/?search=copper').data
        self.assertEqual([p['pallet_number'] for p in search['results']], ['PLT-5002'])
        by_location = self.auditor_client.get('/api/warehouse/pallets/?search=b2').data
        self.assertEqual([p['pallet_number'] for p in by_location['results']], ['PLT-5001'])

    def test_ordering_is_whitelisted(self):
        ascending = self.auditor_client.get('/api/warehouse/pallets/?ordering=quantity').status_code
        junk = self.auditor_client.get('/api/warehouse/pallets/?ordering=password').status_code
        self.assertEqual((ascending, junk), (200, 200))

    def test_pallet_detail_includes_its_history(self):
        pallet = Pallet.objects.get(pallet_number='PLT-5003')
        data = self.auditor_client.get(f'/api/warehouse/pallets/{pallet.id}/').data
        self.assertEqual([event['action'] for event in data['history']], ['unload', 'load'])
        self.assertEqual(data['history'][0]['performed_by'], 'tech1')

    def test_activity_log_is_for_auditors_and_admins(self):
        self.assertEqual(self.auditor_client.get('/api/warehouse/activity/').status_code, 200)
        self.assertEqual(self.admin_client.get('/api/warehouse/activity/').status_code, 200)
        self.assertEqual(self.tech_client.get('/api/warehouse/activity/').status_code, 403)

    def test_activity_lists_every_load_and_unload_newest_first(self):
        data = self.auditor_client.get('/api/warehouse/activity/').data
        self.assertEqual(data['count'], 4)
        newest = data['results'][0]
        self.assertEqual(
            (newest['action'], newest['pallet_number'], newest['location'], newest['performed_by']),
            ('unload', 'PLT-5003', 'D4', 'tech1'),
        )
        times = [event['occurred_at'] for event in data['results']]
        self.assertEqual(times, sorted(times, reverse=True))

    def test_activity_is_paginated(self):
        data = self.auditor_client.get('/api/warehouse/activity/?page_size=3').data
        self.assertEqual((data['count'], len(data['results'])), (4, 3))
        self.assertIsNotNone(data['next'])


class DashboardTests(WarehouseTestCase):
    def test_dashboard_is_for_auditors_and_admins(self):
        self.assertEqual(self.auditor_client.get('/api/dashboard/').status_code, 200)
        self.assertEqual(self.admin_client.get('/api/dashboard/').status_code, 200)
        self.assertEqual(self.tech_client.get('/api/dashboard/').status_code, 403)

    def test_empty_warehouse_dashboard(self):
        data = self.auditor_client.get('/api/dashboard/').data
        self.assertEqual(len(data['history']), 7)
        self.assertEqual(data['current']['occupied'], 0)
        self.assertIsNone(data['current']['oldest_pallet'])
        self.assertTrue(all(point['occupied'] == 0 and point['free'] == 24 for point in data['history']))

    def test_today_always_matches_the_live_count(self):
        self.load()
        self.load(pallet_number='PLT-5002', barcode='4006381330002', location='C3')
        data = self.auditor_client.get('/api/dashboard/').data
        self.assertEqual(data['current']['occupied'], 2)
        self.assertEqual(data['history'][-1]['occupied'], 2)
        self.assertEqual(data['history'][-1]['free'], 22)
        self.assertEqual(data['current']['loaded_today'], 2)
        self.assertEqual(data['current']['total_units'], 200)

    def test_history_is_rebuilt_from_load_and_unload_times(self):
        now = timezone.now()
        today = timezone.localdate(now)

        def at(days_ago, hour):
            day = today - timedelta(days=days_ago)
            return datetime.combine(day, time(hour), tzinfo=timezone.get_current_timezone())

        spans = [('P1', 'B2', 5, None), ('P2', 'C3', 3, 1), ('P3', 'D4', 2, 2)]
        for index, (number, label, loaded_days, unloaded_days) in enumerate(spans):
            Pallet.objects.create(
                pallet_number=number,
                barcode=f'0000{index}000',
                product='x',
                quantity=1,
                location=Location.objects.get(label=label),
                status='unloaded' if unloaded_days is not None else 'stored',
                loaded_at=at(loaded_days, 9),
                unloaded_at=at(unloaded_days, 15) if unloaded_days is not None else None,
            )
        expected = {5: 1, 4: 1, 3: 2, 2: 2, 1: 1, 0: 1}
        by_date = {point['date']: point['occupied'] for point in occupancy_history()}
        for days_ago, occupied in expected.items():
            self.assertEqual(by_date[(today - timedelta(days=days_ago)).isoformat()], occupied, days_ago)
        self.assertEqual(by_date[(today - timedelta(days=6)).isoformat()], 0)


class SeedDemoTests(TestCase):
    ENV = {
        'EVAL_ADMIN_USERNAME': 'demo_admin',
        'EVAL_ADMIN_PASSWORD': 'Admin-demo-pass-1',
        'EVAL_AUDITOR_USERNAME': 'demo_auditor',
        'EVAL_AUDITOR_PASSWORD': 'Auditor-demo-pass-1',
        'EVAL_TECHNICIAN_USERNAME': 'demo_technician',
        'EVAL_TECHNICIAN_PASSWORD': 'Tech-demo-pass-1',
    }

    def seed(self):
        with mock.patch.dict(os.environ, self.ENV):
            call_command('seed_demo', stdout=StringIO())

    def test_seed_creates_accounts_shuttle_and_history(self):
        self.seed()
        roles = dict(User.objects.values_list('username', 'role'))
        self.assertEqual(roles, {'demo_admin': 'admin', 'demo_auditor': 'auditor', 'demo_technician': 'technician'})
        self.assertEqual(Shuttle.objects.count(), 1)
        self.assertEqual(Pallet.objects.count(), 20)
        self.assertEqual(Pallet.objects.filter(status='stored').count(), 10)
        self.assertEqual([p['occupied'] for p in occupancy_history()], [4, 6, 9, 8, 12, 11, 10])

    def test_seed_is_repeatable_and_keeps_other_data(self):
        self.seed()
        extra = User.objects.create_user('someone_else', password=PASSWORD, role=User.Role.AUDITOR)
        self.seed()
        self.assertEqual(User.objects.count(), 4)
        self.assertEqual(Pallet.objects.count(), 20)
        self.assertEqual(activity_queryset().count(), 20 + 10)
        self.assertTrue(User.objects.filter(pk=extra.pk).exists())

    def test_seed_does_not_resurrect_unloaded_demo_pallets(self):
        self.seed()
        technician = User.objects.get(username='demo_technician')
        client = client_for(technician)
        response = client.post('/api/warehouse/locations/B2/unload/')
        self.assertEqual(response.status_code, 200)
        self.seed()
        self.assertEqual(Pallet.objects.filter(status='stored').count(), 9)

    def test_demo_accounts_can_log_in_with_supplied_passwords(self):
        self.seed()
        response = APIClient().post(
            '/api/auth/login/', {'username': 'demo_auditor', 'password': self.ENV['EVAL_AUDITOR_PASSWORD']}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['user']['role'], 'auditor')
