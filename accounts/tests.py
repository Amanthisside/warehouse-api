from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from .models import AuthToken, User

PASSWORD = 'correct-horse-9'


def make_user(username, role, **extra):
    return User.objects.create_user(username=username, password=PASSWORD, role=role, **extra)


def client_for(user):
    raw_key, _ = AuthToken.issue(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Token {raw_key}')
    return client


class LoginTests(APITestCase):
    def setUp(self):
        self.user = make_user('tech1', User.Role.TECHNICIAN)

    def test_login_returns_token_and_user(self):
        response = self.client.post('/api/auth/login/', {'username': 'tech1', 'password': PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['user'], {'id': self.user.id, 'username': 'tech1', 'role': 'technician'})
        self.assertEqual(len(response.data['token']), 64)

    def test_login_records_last_sign_in(self):
        self.assertIsNone(self.user.last_login)
        self.client.post('/api/auth/login/', {'username': 'tech1', 'password': PASSWORD})
        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.last_login)

    def test_token_is_stored_hashed(self):
        response = self.client.post('/api/auth/login/', {'username': 'tech1', 'password': PASSWORD})
        self.assertFalse(AuthToken.objects.filter(key_hash=response.data['token']).exists())

    def test_wrong_password_is_rejected(self):
        response = self.client.post('/api/auth/login/', {'username': 'tech1', 'password': 'nope'})
        self.assertEqual(response.status_code, 400)

    def test_missing_fields_are_rejected(self):
        response = self.client.post('/api/auth/login/', {'username': 'tech1'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('password', response.data)

    def test_inactive_user_cannot_log_in(self):
        self.user.is_active = False
        self.user.save()
        response = self.client.post('/api/auth/login/', {'username': 'tech1', 'password': PASSWORD})
        self.assertEqual(response.status_code, 400)

    def test_me_requires_authentication(self):
        self.assertEqual(self.client.get('/api/auth/me/').status_code, 401)

    def test_me_returns_current_user(self):
        response = client_for(self.user).get('/api/auth/me/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['username'], 'tech1')

    def test_logout_invalidates_only_that_session(self):
        first = client_for(self.user)
        second = client_for(self.user)
        self.assertEqual(first.post('/api/auth/logout/').status_code, 204)
        self.assertEqual(first.get('/api/auth/me/').status_code, 401)
        self.assertEqual(second.get('/api/auth/me/').status_code, 200)

    def test_expired_token_is_rejected(self):
        client = client_for(self.user)
        AuthToken.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        response = client.get('/api/auth/me/')
        self.assertEqual(response.status_code, 401)
        self.assertIn('expired', response.data['detail'])

    def test_garbage_token_is_rejected(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Token not-a-real-token')
        self.assertEqual(client.get('/api/auth/me/').status_code, 401)


class UserManagementTests(APITestCase):
    def setUp(self):
        self.admin = make_user('admin1', User.Role.ADMIN)
        self.tech = make_user('tech1', User.Role.TECHNICIAN)
        self.auditor = make_user('aud1', User.Role.AUDITOR)
        self.admin_client = client_for(self.admin)

    def test_only_admins_can_list_users(self):
        self.assertEqual(self.admin_client.get('/api/users/').status_code, 200)
        self.assertEqual(client_for(self.tech).get('/api/users/').status_code, 403)
        self.assertEqual(client_for(self.auditor).get('/api/users/').status_code, 403)
        self.assertEqual(APIClient().get('/api/users/').status_code, 401)

    def test_admin_creates_user_who_can_sign_in(self):
        response = self.admin_client.post(
            '/api/users/', {'username': 'new.tech', 'password': 'a-long-password-1', 'role': 'technician'}
        )
        self.assertEqual(response.status_code, 201)
        self.assertNotIn('password', response.data)
        login = APIClient().post('/api/auth/login/', {'username': 'new.tech', 'password': 'a-long-password-1'})
        self.assertEqual(login.status_code, 200)

    def test_weak_passwords_are_rejected(self):
        for password in ['short', 'has a space in it 123']:
            response = self.admin_client.post(
                '/api/users/', {'username': 'weak', 'password': password, 'role': 'auditor'}
            )
            self.assertEqual(response.status_code, 400, password)
            self.assertIn('password', response.data)

    def test_duplicate_and_invalid_usernames_are_rejected(self):
        for username in ['TECH1', 'a b', 'x']:
            response = self.admin_client.post(
                '/api/users/', {'username': username, 'password': 'a-long-password-1', 'role': 'auditor'}
            )
            self.assertEqual(response.status_code, 400, username)

    def test_invalid_role_is_rejected(self):
        response = self.admin_client.post(
            '/api/users/', {'username': 'odd', 'password': 'a-long-password-1', 'role': 'root'}
        )
        self.assertEqual(response.status_code, 400)

    def test_admin_changes_a_role(self):
        response = self.admin_client.patch(f'/api/users/{self.tech.id}/', {'role': 'auditor'})
        self.assertEqual(response.status_code, 200)
        self.tech.refresh_from_db()
        self.assertEqual(self.tech.role, 'auditor')

    def test_password_cannot_be_changed_through_patch(self):
        response = self.admin_client.patch(f'/api/users/{self.tech.id}/', {'password': 'a-long-password-1'})
        self.assertEqual(response.status_code, 400)

    def test_admin_cannot_demote_or_deactivate_self(self):
        self.assertEqual(self.admin_client.patch(f'/api/users/{self.admin.id}/', {'role': 'auditor'}).status_code, 409)
        self.assertEqual(self.admin_client.delete(f'/api/users/{self.admin.id}/').status_code, 409)

    def test_last_active_admin_is_protected(self):
        second_admin = make_user('admin2', User.Role.ADMIN)
        second_client = client_for(second_admin)
        self.assertEqual(second_client.patch(f'/api/users/{self.admin.id}/', {'is_active': False}).status_code, 200)
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_active)
        third_admin = make_user('admin3', User.Role.ADMIN)
        self.assertEqual(
            client_for(third_admin).patch(f'/api/users/{second_admin.id}/', {'role': 'auditor'}).status_code, 200
        )
        self.assertEqual(
            client_for(third_admin).patch(f'/api/users/{third_admin.id}/', {'role': 'auditor'}).status_code, 409
        )

    def test_removing_access_ends_sessions_and_blocks_login(self):
        tech_client = client_for(self.tech)
        self.assertEqual(self.admin_client.delete(f'/api/users/{self.tech.id}/').status_code, 204)
        self.assertEqual(tech_client.get('/api/auth/me/').status_code, 401)
        login = APIClient().post('/api/auth/login/', {'username': 'tech1', 'password': PASSWORD})
        self.assertEqual(login.status_code, 400)
        self.assertTrue(User.objects.filter(pk=self.tech.pk).exists())

    def test_access_can_be_restored(self):
        self.admin_client.delete(f'/api/users/{self.tech.id}/')
        self.assertEqual(self.admin_client.patch(f'/api/users/{self.tech.id}/', {'is_active': True}).status_code, 200)
        login = APIClient().post('/api/auth/login/', {'username': 'tech1', 'password': PASSWORD})
        self.assertEqual(login.status_code, 200)

    def test_reset_password_ends_sessions_and_sets_new_password(self):
        tech_client = client_for(self.tech)
        response = self.admin_client.post(
            f'/api/users/{self.tech.id}/reset-password/', {'password': 'brand-new-pass-77'}
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(tech_client.get('/api/auth/me/').status_code, 401)
        old = APIClient().post('/api/auth/login/', {'username': 'tech1', 'password': PASSWORD})
        new = APIClient().post('/api/auth/login/', {'username': 'tech1', 'password': 'brand-new-pass-77'})
        self.assertEqual(old.status_code, 400)
        self.assertEqual(new.status_code, 200)

    def test_reset_password_enforces_policy(self):
        response = self.admin_client.post(f'/api/users/{self.tech.id}/reset-password/', {'password': 'short'})
        self.assertEqual(response.status_code, 400)

    def test_superuser_is_always_admin(self):
        user = User.objects.create_superuser('root', password=PASSWORD)
        self.assertEqual(user.role, User.Role.ADMIN)
