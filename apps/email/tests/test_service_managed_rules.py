"""A service key manages the rules and copies of the events it declared, and nothing else."""

from __future__ import annotations

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.authapi.principal import EmailPrincipal
from apps.email.crypto import encrypt_json
from apps.email.keys import issue_service_key
from apps.email.models import CompanyProvider, EmailRule, LibraryTemplate
from apps.providers.registry import fake_provider

COMPANY = 5
EVENT = {
    'key': 'acme.project.invited',
    'label': 'Project invitation',
    'variables': [
        {'token': 'project_name', 'required': True, 'example': 'Atlas'},
        {'token': 'invitation_url', 'type': 'url', 'required': True, 'example': 'https://acme.example/'},
    ],
    'languages': {
        'en': {
            'subject': 'Join {{ project_name }}',
            'heading': 'You are invited to {{ project_name }}',
            'paragraph': 'Sign in with this address to accept.',
            'button': 'Open',
        },
    },
}


def _key(service='acme', companies=(COMPANY,)):
    raw, _row = issue_service_key(
        service=service,
        allowed_lanes=['transactional'],
        allowed_template_prefixes=[f'{service}.'],
        allowed_company_ids=None if companies is None else list(companies),
    )
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {raw}')
    return client


def _owner():
    client = APIClient()
    client.force_authenticate(
        user=EmailPrincipal(user_id=3, company_id=COMPANY, email='owner@acme.com', is_company_owner=True)
    )
    return client


def _paragraph(text):
    return {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': text}]}]}


@override_settings(
    EMAIL_DELIVER_SYNC=True,
    EMAIL_FALLBACK_PROVIDER='fake',
    EMAIL_ALLOW_FAKE_PROVIDER=True,
    EMAIL_PLATFORM_COMPANY_IDS=[COMPANY],
    EMAIL_PUBLIC_URL='https://mail.shellui.test',
    DEBUG=True,
)
class ServiceManagedRuleTests(TestCase):
    def setUp(self):
        fake_provider().sent.clear()
        self.acme = _key()
        declared = self.acme.put('/api/v1/catalog/declared', {'events': [EVENT]}, format='json')
        self.assertEqual(declared.status_code, 200, declared.content)
        self.owner = _owner()
        CompanyProvider.objects.create(
            company_id=COMPANY,
            provider='fake',
            from_email='ops@acme.com',
            from_name='Acme',
            credentials_ciphertext=encrypt_json({'marker': 'company'}, setting='EMAIL_CREDENTIALS_KEY'),
            credentials_hint='••••test',
            configured=True,
        )

    def _library_id(self, key='studio.promo'):
        return LibraryTemplate.objects.get(key=key).pk

    def _create(self, client=None, event_type='acme.project.invited', **extra):
        return (client or self.acme).post(
            f'/api/v1/rules?company_id={COMPANY}',
            {'event_type': event_type, 'content': {'library_id': self._library_id()}, **extra},
            format='json',
        )

    def test_service_creates_lists_edits_and_deletes_its_own_rules(self):
        created = self._create()
        self.assertEqual(created.status_code, 201, created.content)
        rule = created.json()
        self.assertEqual((rule['service'], rule['event_type']), ('acme', 'acme.project.invited'))

        # The owner's identity rules stay out of the service's list.
        listed = self.acme.get(f'/api/v1/rules?company_id={COMPANY}&service=identity')
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertEqual([row['id'] for row in listed.json()['rules']], [rule['id']])

        detail = self.acme.get(f'/api/v1/rules/{rule["id"]}?company_id={COMPANY}')
        self.assertEqual(detail.status_code, 200, detail.content)
        patched = self.acme.patch(
            f'/api/v1/rules/{rule["id"]}?company_id={COMPANY}', {'enabled': False}, format='json'
        )
        self.assertEqual(patched.status_code, 200, patched.content)
        self.assertFalse(patched.json()['enabled'])
        deleted = self.acme.delete(f'/api/v1/rules/{rule["id"]}?company_id={COMPANY}')
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(EmailRule.objects.filter(pk=rule['id']).exists())

    def test_service_cannot_reach_events_or_rules_of_another_service(self):
        foreign = self._create(event_type='hosting.deployment.failed')
        self.assertEqual(foreign.status_code, 404, foreign.content)
        renamed = self._create(service='hosting')
        self.assertEqual(renamed.status_code, 404, renamed.content)

        owner_rule = self._create(client=self.owner, event_type='hosting.deployment.failed').json()
        for method in ('get', 'patch', 'delete'):
            response = getattr(self.acme, method)(f'/api/v1/rules/{owner_rule["id"]}?company_id={COMPANY}')
            self.assertEqual(response.status_code, 404, (method, response.content))
        template = self.acme.get(f'/api/v1/templates/{owner_rule["template_id"]}')
        self.assertEqual(template.status_code, 404)

    def test_service_needs_an_explicit_allowed_company(self):
        other = self.acme.get('/api/v1/rules?company_id=6')
        self.assertEqual(other.status_code, 403)
        self.assertEqual(other.json()['error_code'], 'company_not_allowed')
        anywhere = _key(service='acme', companies=None)
        response = anywhere.get(f'/api/v1/rules?company_id={COMPANY}')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['error_code'], 'company_not_allowed')

    def test_service_edits_publishes_and_tests_the_copy_of_its_rule(self):
        rule = self._create().json()
        template_id = rule['template_id']
        self.assertEqual(self.acme.get(f'/api/v1/templates/{template_id}').status_code, 200)
        draft = self.acme.post(
            f'/api/v1/templates/{template_id}/versions',
            {'subject': 'Join {{ project_name }} today', 'document': _paragraph('Hello {{ project_name }}')},
            format='json',
        )
        self.assertEqual(draft.status_code, 201, draft.content)
        versions = self.acme.get(f'/api/v1/templates/{template_id}/versions')
        self.assertEqual(versions.status_code, 200)

        # A service key has no address of its own: it names the person it acts for.
        unnamed = self.acme.post(f'/api/v1/templates/{template_id}/send-test', {}, format='json')
        self.assertEqual(unnamed.status_code, 400)
        sent = self.acme.post(
            f'/api/v1/templates/{template_id}/send-test', {'to': 'operator@acme.com'}, format='json'
        )
        self.assertEqual(sent.status_code, 200, sent.content)
        self.assertEqual(fake_provider().sent[-1].to_email, 'operator@acme.com')

        published = self.acme.post(f'/api/v1/templates/{template_id}/versions/{draft.json()["number"]}/publish')
        self.assertEqual(published.status_code, 200, published.content)

    def test_service_reads_designs_and_link_hosts_but_changes_neither(self):
        listed = self.acme.get(f'/api/v1/library?company_id={COMPANY}')
        self.assertEqual(listed.status_code, 200, listed.content)
        library_id = self._library_id()
        self.assertEqual(self.acme.get(f'/api/v1/library/{library_id}?company_id={COMPANY}').status_code, 200)
        created = self.acme.post(f'/api/v1/library?company_id={COMPANY}', {'name': 'x'}, format='json')
        self.assertEqual(created.status_code, 401)
        removed = self.acme.delete(f'/api/v1/library/{library_id}?company_id={COMPANY}')
        self.assertEqual(removed.status_code, 401)

        hosts = self.acme.get(f'/api/v1/auth-link-hosts?company_id={COMPANY}')
        self.assertEqual(hosts.status_code, 200, hosts.content)
        changed = self.acme.put(f'/api/v1/auth-link-hosts?company_id={COMPANY}', {'hosts': []}, format='json')
        self.assertEqual(changed.status_code, 401)
