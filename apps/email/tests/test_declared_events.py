"""Events a service declares for itself with PUT /api/v1/catalog/declared."""

from __future__ import annotations

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.authapi.principal import EmailPrincipal
from apps.email.catalog import get_definition
from apps.email.keys import issue_service_key
from apps.email.models import DeclaredEvent, Message
from apps.providers.registry import fake_provider

EVENT = {
    'key': 'acme.project.invited',
    'label': 'Project invitation',
    'variables': [
        {'token': 'project_name', 'required': True, 'example': 'Atlas'},
        {'token': 'invitation_url', 'type': 'url', 'required': True, 'example': 'https://acme.example/'},
        {'token': 'logo_url', 'type': 'url', 'example': 'https://acme.example/logo.png'},
    ],
    'image_token': 'logo_url',
    'languages': {
        'en': {
            'subject': 'Join {{ project_name }}',
            'heading': 'You are invited to {{ project_name }}',
            'paragraph': 'Sign in with this address to accept.',
            'button': 'Open',
        },
        'fr': {
            'subject': 'Rejoignez {{ project_name }}',
            'heading': 'Invitation à {{ project_name }}',
            'paragraph': 'Connectez-vous avec cette adresse pour accepter.',
            'button': 'Ouvrir',
        },
    },
}


def _service(service='acme', prefixes=('acme.',), lanes=('transactional',)):
    raw, _row = issue_service_key(
        service=service, allowed_lanes=list(lanes), allowed_template_prefixes=list(prefixes)
    )
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {raw}')
    return client


def _owner(company_id):
    client = APIClient()
    client.force_authenticate(
        user=EmailPrincipal(user_id=3, company_id=company_id, email='owner@acme.com', is_company_owner=True)
    )
    return client


@override_settings(
    EMAIL_DELIVER_SYNC=True,
    EMAIL_FALLBACK_PROVIDER='fake',
    EMAIL_ALLOW_FAKE_PROVIDER=True,
    EMAIL_PLATFORM_COMPANY_IDS=[5],
    DEBUG=True,
)
class DeclaredEventTests(TestCase):
    def setUp(self):
        fake_provider().sent.clear()
        fake_provider().fail_code = ''
        fake_provider().raise_on_send = None
        self.acme = _service()

    def _declare(self, client=None, events=None):
        return (client or self.acme).put('/api/v1/catalog/declared', {'events': events or [EVENT]}, format='json')

    def _send(self, language='en', logo=''):
        return self.acme.post(
            '/api/v1/send',
            {
                'company_id': 5,
                'template_key': 'acme.project.invited',
                'language': language,
                'to': [{'email': 'greg@example.org'}],
                'variables': {'project_name': 'Atlas', 'invitation_url': 'https://acme.example/', 'logo_url': logo},
            },
            format='json',
        )

    def test_declared_event_is_a_transactional_catalog_event(self):
        response = self._declare()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {'service': 'acme', 'events': ['acme.project.invited']})
        definition = get_definition('acme.project.invited')
        self.assertEqual(definition['lane_class'], 'transactional')
        self.assertEqual(definition['owner_service'], 'acme')
        self.assertEqual(definition['link_token'], 'invitation_url')
        events = _owner(5).get('/api/v1/catalog').json()['events']
        row = next(item for item in events if item['event_type'] == 'acme.project.invited')
        self.assertEqual(row['service'], 'acme')
        self.assertTrue(row['rules_allowed'])
        self.assertEqual(row['suggested']['fr']['subject'], 'Rejoignez {{ project_name }}')

    def test_declaring_again_replaces_the_definition(self):
        self._declare()
        changed = {**EVENT, 'label': 'Invitation'}
        self.assertEqual(self._declare(events=[changed]).status_code, 200)
        self.assertEqual(DeclaredEvent.objects.count(), 1)
        self.assertEqual(get_definition('acme.project.invited')['label'], 'Invitation')

    def test_send_without_a_company_copy_uses_the_suggested_email(self):
        self._declare()
        response = self._send('fr', logo='https://cdn.acme.example/atlas.png')
        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(Message.objects.count(), 1)
        sent = fake_provider().sent[-1]
        self.assertEqual(sent.subject, 'Rejoignez Atlas')
        self.assertIn('Invitation à Atlas', sent.html)
        self.assertIn('https://acme.example/', sent.html)
        self.assertIn('src="https://cdn.acme.example/atlas.png"', sent.html)
        self.assertEqual(self._send('en').status_code, 202)
        self.assertNotIn('<img', fake_provider().sent[-1].html)

    def test_rule_without_library_starts_from_the_suggested_email(self):
        self._declare()
        owner = _owner(5)
        created = owner.post(
            '/api/v1/rules?company_id=5',
            {'service': 'acme', 'event_type': 'acme.project.invited', 'content': {}},
            format='json',
        )
        self.assertEqual(created.status_code, 201, created.content)
        template = owner.get(f'/api/v1/templates/{created.json()["template_id"]}?company_id=5')
        self.assertEqual(template.status_code, 200, template.content)
        self.assertEqual(self._send(logo='https://cdn.acme.example/atlas.png').status_code, 202)
        html = fake_provider().sent[-1].html
        self.assertIn('You are invited to Atlas', html)
        self.assertIn('src="https://cdn.acme.example/atlas.png"', html)
        before = len(fake_provider().sent)
        unsafe = self._send(logo='javascript:alert(1)')
        self.assertEqual(unsafe.json()['messages'][0]['status'], 'failed')
        self.assertEqual(len(fake_provider().sent), before)

    def test_built_in_events_still_need_a_library_design(self):
        created = _owner(5).post(
            '/api/v1/rules?company_id=5',
            {'event_type': 'hosting.deployment.failed', 'content': {}},
            format='json',
        )
        self.assertEqual(created.status_code, 400)
        self.assertEqual(created.json()['field_errors'], {'content': ['library_id_required']})

    def test_refusals(self):
        cases = [
            ({**EVENT, 'key': 'other.project.invited'}, 400),
            ({**EVENT, 'key': 'acme.invited'}, 400),
            ({**EVENT, 'languages': {'fr': EVENT['languages']['fr']}}, 400),
            ({**EVENT, 'languages': {'en': {**EVENT['languages']['en'], 'paragraph': 'Hi {{ secret }}'}}}, 400),
            ({**EVENT, 'languages': {'en': {**EVENT['languages']['en'], 'heading': '{% if x %}'}}}, 400),
            ({**EVENT, 'variables': [{'token': 'Bad-Token'}]}, 400),
            ({**EVENT, 'image_token': 'project_name'}, 400),
        ]
        for event, status in cases:
            with self.subTest(event=event):
                self.assertEqual(self._declare(events=[event]).status_code, status)
        self.assertEqual(self._declare(events=[EVENT, EVENT]).status_code, 400)
        narrow = _service(prefixes=('acme.billing.',))
        self.assertEqual(self._declare(narrow).status_code, 403)
        built_in = _service(service='hosting', prefixes=('hosting.',))
        self.assertEqual(self._declare(built_in, [{**EVENT, 'key': 'hosting.app.created'}]).status_code, 403)
        auth_only = _service(lanes=('auth',))
        self.assertEqual(self._declare(auth_only).status_code, 403)
        self.assertEqual(_owner(5).put('/api/v1/catalog/declared', {'events': [EVENT]}, format='json').status_code, 401)
        self.assertFalse(DeclaredEvent.objects.exists())
