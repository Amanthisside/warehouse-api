import json
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

DOCUMENTED_PATHS = {
    '/api/auth/login/',
    '/api/auth/logout/',
    '/api/auth/me/',
    '/api/dashboard/',
    '/api/shuttle/',
    '/api/users/',
    '/api/users/{id}/',
    '/api/users/{id}/reset-password/',
    '/api/warehouse/activity/',
    '/api/warehouse/locations/{label}/unload/',
    '/api/warehouse/map/',
    '/api/warehouse/pallets/',
    '/api/warehouse/pallets/{id}/',
    '/api/warehouse/pallets/load/',
}


class ApiDocsTests(TestCase):
    def schema(self):
        response = self.client.get('/api/schema/', {'format': 'json'})
        self.assertEqual(response.status_code, 200)
        return json.loads(response.content)

    def test_schema_generates_without_warnings(self):
        call_command('spectacular', validate=True, fail_on_warn=True, stdout=StringIO())

    def test_every_endpoint_is_documented(self):
        self.assertEqual(set(self.schema()['paths']), DOCUMENTED_PATHS)

    def test_every_operation_has_a_summary_and_a_tag(self):
        for path, operations in self.schema()['paths'].items():
            for method, operation in operations.items():
                self.assertTrue(operation.get('summary'), f'{method} {path} has no summary')
                self.assertTrue(operation.get('tags'), f'{method} {path} has no tag')

    def test_login_is_public_and_everything_else_needs_a_token(self):
        paths = self.schema()['paths']
        self.assertNotIn('security', paths['/api/auth/login/']['post'])
        for path, operations in paths.items():
            if path == '/api/auth/login/':
                continue
            for method, operation in operations.items():
                self.assertEqual(operation['security'], [{'tokenAuth': []}], f'{method} {path}')

    def test_token_scheme_describes_the_authorization_header(self):
        scheme = self.schema()['components']['securitySchemes']['tokenAuth']
        self.assertEqual((scheme['type'], scheme['in'], scheme['name']), ('apiKey', 'header', 'Authorization'))

    def test_swagger_ui_and_redoc_are_public_pages(self):
        for path in ('/api/docs/', '/api/redoc/'):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIn('text/html', response['Content-Type'])

    def test_documentation_assets_are_served_by_the_app_not_a_cdn(self):
        html = self.client.get('/api/docs/').content.decode()
        self.assertNotIn('cdn.jsdelivr.net', html)
        self.assertNotIn('unpkg.com', html)
        self.assertIn('/static/drf_spectacular_sidecar/', html)
