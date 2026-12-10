"""GET /api/v1/service-clients shows the company scope and never the key or its hash."""

from __future__ import annotations

from django.test import TestCase
from rest_framework.test import APIClient

from apps.authapi.principal import EmailPrincipal
from apps.email.keys import issue_service_key


def _staff() -> APIClient:
    client = APIClient()
    client.force_authenticate(user=EmailPrincipal(user_id=1, company_id=None, email='staff@example.com', is_staff=True))
    return client


class ServiceClientsListTests(TestCase):
    def test_list_returns_company_scope(self):
        scoped_raw, scoped = issue_service_key(service='saas', name='saas-production', allowed_company_ids=[1])
        open_raw, _ = issue_service_key(service='identity')
        response = _staff().get('/api/v1/service-clients')
        self.assertEqual(response.status_code, 200)
        clients = {row['service']: row for row in response.json()['clients']}
        self.assertEqual(clients['saas']['allowed_company_ids'], [1])
        self.assertIsNone(clients['identity']['allowed_company_ids'])
        body = response.content.decode()
        for secret in (scoped_raw, open_raw, scoped.key_hash):
            self.assertNotIn(secret, body)
        self.assertNotIn('key_hash', body)
        self.assertNotIn('"key"', body)

    def test_empty_company_list_is_returned_as_empty(self):
        issue_service_key(service='storage', allowed_company_ids=[])
        response = _staff().get('/api/v1/service-clients')
        self.assertEqual(response.json()['clients'][0]['allowed_company_ids'], [])

    def test_list_is_staff_only(self):
        self.assertIn(APIClient().get('/api/v1/service-clients').status_code, (401, 403))

    def test_list_serializer_documents_company_scope(self):
        # /api/v1/service-clients is staff-only and left out of the published OpenAPI document.
        from apps.email.schema import ServiceClientSerializer

        fields = ServiceClientSerializer().fields
        self.assertTrue(fields['allowed_company_ids'].allow_null)
        self.assertNotIn('key', fields)
        self.assertNotIn('key_hash', fields)
