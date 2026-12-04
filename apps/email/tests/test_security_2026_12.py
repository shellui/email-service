"""Regression tests for ES-2026-12-01 through ES-2026-12-06."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.authapi.principal import EmailPrincipal
from apps.email.crypto import email_hmac, encrypt_json
from apps.email.keys import issue_service_key
from apps.email.models import (
    Broadcast,
    BroadcastRecipient,
    CompanyProvider,
    EmailTemplate,
    Message,
    NewsletterList,
    NewsletterSubscriber,
)
from apps.email.newsletters import client_ip, rate_key_ip
from apps.email.tests.helpers import library_content, paragraphs
from apps.providers.registry import fake_provider

ROOT = Path(__file__).resolve().parents[3]
USES_RE = re.compile(r'uses:\s*[\'"]?([^\'"\s#]+)')
SHA_RE = re.compile(r'^[0-9a-f]{40}$')
WS_RE = re.compile(r'ws@(\d+)\.(\d+)\.(\d+)')


def _owner(company_id=40):
    client = APIClient()
    client.force_authenticate(
        user=EmailPrincipal(user_id=3, company_id=company_id, email='owner@acme.com', is_company_owner=True)
    )
    return client


class PrivacyEraseScopeTests(TestCase):
    def _rows(self, company_id, email='ada@victim.example'):
        message = Message.objects.create(
            company_id=company_id,
            service='identity',
            template_key=f't-{company_id}',
            language='en',
            lane='transactional',
            status=Message.STATUS_SENT,
            to_email=email,
            email_hmac=email_hmac(email),
            accepted_at=timezone.now(),
        )
        template = EmailTemplate.objects.create(
            template_key=f'nl-{company_id}',
            company_id=company_id,
            language='en',
            kind=EmailTemplate.KIND_NEWSLETTER_CONFIRMATION,
        )
        newsletter = NewsletterList.objects.create(
            company_id=company_id,
            name='News',
            public_key=f'pk{company_id}',
            confirmation_template=template,
        )
        subscriber = NewsletterSubscriber.objects.create(
            list=newsletter,
            email_hmac=email_hmac(email),
            email_masked='a***@victim.example',
            language='en',
        )
        broadcast_template = EmailTemplate.objects.create(
            template_key=f'bc-{company_id}',
            company_id=company_id,
            language='en',
            kind=EmailTemplate.KIND_BROADCAST,
        )
        broadcast = Broadcast.objects.create(company_id=company_id, name='Issue', template=broadcast_template)
        recipient = BroadcastRecipient.objects.create(
            broadcast=broadcast, email_hmac=email_hmac(email), language='en'
        )
        return message, subscriber, recipient

    def test_scoped_identity_key_cannot_erase_another_company(self):
        kept_message, kept_subscriber, kept_recipient = self._rows(2)
        own_message, own_subscriber, own_recipient = self._rows(1)
        raw, _client = issue_service_key(
            service='identity',
            allowed_lanes=['auth', 'transactional'],
            allowed_template_prefixes=['identity.'],
            allowed_company_ids=[1],
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Bearer {raw}')
        refused = client.post(
            '/api/v1/privacy/erase',
            {'company_id': 2, 'email': 'ada@victim.example'},
            format='json',
        )
        self.assertEqual(refused.status_code, 403, refused.content)
        self.assertEqual(refused.json()['error_code'], 'company_mismatch')
        for row in (kept_message, kept_subscriber, kept_recipient, own_message, own_subscriber, own_recipient):
            row.refresh_from_db()
        erased = client.post(
            '/api/v1/privacy/erase',
            {'company_id': 1, 'email': 'ada@victim.example'},
            format='json',
        )
        self.assertEqual(erased.status_code, 200, erased.content)
        self.assertFalse(Message.objects.filter(company_id=1).exists())
        self.assertFalse(NewsletterSubscriber.objects.filter(list__company_id=1).exists())
        self.assertFalse(BroadcastRecipient.objects.filter(broadcast__company_id=1).exists())
        self.assertTrue(Message.objects.filter(pk=kept_message.pk).exists())
        self.assertTrue(NewsletterSubscriber.objects.filter(pk=kept_subscriber.pk).exists())
        self.assertTrue(BroadcastRecipient.objects.filter(pk=kept_recipient.pk).exists())
        staff = APIClient()
        staff.force_authenticate(user=EmailPrincipal(user_id=1, company_id=None, email='s@shellui.com', is_staff=True))
        cleared = staff.post(
            '/api/v1/privacy/erase',
            {'company_id': 2, 'email': 'ada@victim.example'},
            format='json',
        )
        self.assertEqual(cleared.status_code, 200, cleared.content)
        self.assertFalse(Message.objects.filter(pk=kept_message.pk).exists())
        self.assertFalse(NewsletterSubscriber.objects.filter(pk=kept_subscriber.pk).exists())


class ClientIpAllowlistTests(TestCase):
    def _request(self, remote='10.0.0.2', **headers):
        return RequestFactory().post('/', REMOTE_ADDR=remote, **headers)

    def test_spoofed_forwarded_for_does_not_change_the_rate_limit_key(self):
        plain = rate_key_ip(client_ip(self._request()))
        spoofed = rate_key_ip(client_ip(self._request(HTTP_X_FORWARDED_FOR='198.51.100.9')))
        self.assertEqual(spoofed, plain)
        self.assertNotEqual(spoofed, rate_key_ip('198.51.100.9'))
        with override_settings(EMAIL_CLIENT_IP_TRUSTED_PROXY_IPS=['10.0.0.2'], EMAIL_CLIENT_IP_TRUSTED_PROXIES=1):
            request = self._request(HTTP_X_FORWARDED_FOR='6.6.6.6, 203.0.113.9')
            self.assertEqual(client_ip(request), '203.0.113.9')


@override_settings(
    EMAIL_DELIVER_SYNC=True,
    EMAIL_FALLBACK_PROVIDER='fake',
    EMAIL_ALLOW_FAKE_PROVIDER=True,
    EMAIL_PUBLIC_URL='https://mail.shellui.test',
    EMAIL_AUTH_LINK_HOSTS=['id.shellui.com'],
    DEBUG=True,
)
class HrefSchemeTests(TestCase):
    def setUp(self):
        fake_provider().sent.clear()
        self.owner = _owner()
        CompanyProvider.objects.create(
            company_id=40,
            provider='fake',
            from_email='ops@acme.com',
            from_name='Acme',
            credentials_ciphertext=encrypt_json({'marker': 'company'}, setting='EMAIL_CREDENTIALS_KEY'),
            configured=True,
        )
        self.email_key, _client = issue_service_key(
            service='email',
            allowed_lanes=['transactional'],
            allowed_template_prefixes=['email.'],
        )
        self.identity_key, _client = issue_service_key(
            service='identity',
            allowed_lanes=['auth'],
            allowed_template_prefixes=['identity.'],
        )

    def test_text_token_href_with_javascript_is_refused_and_not_queued(self):
        created = self.owner.post(
            '/api/v1/rules?company_id=40',
            {
                'event_type': 'email.newsletter.requested',
                'recipient_mode': 'static',
                'static_recipients': ['ada@example.org'],
                'content': library_content('barebone.text-only'),
            },
            format='json',
        )
        self.assertEqual(created.status_code, 201, created.content)
        template_id = created.json()['template_id']
        draft = self.owner.post(
            f'/api/v1/templates/{template_id}/versions',
            {'subject': 'Hello', 'document': paragraphs(('Open', '{{ first_name }}'))},
            format='json',
        )
        self.assertEqual(draft.status_code, 201, draft.content)
        published = self.owner.post(f'/api/v1/templates/{template_id}/versions/{draft.json()["number"]}/publish')
        self.assertEqual(published.status_code, 200, published.content)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.email_key}')
        sent = client.post(
            '/api/v1/events',
            {
                'company_id': 40,
                'service': 'email',
                'event_type': 'email.newsletter.requested',
                'payload': {'first_name': 'javascript:alert(1)', 'list_name': 'News'},
                'recipients': [{'email': 'ada@example.org'}],
            },
            format='json',
        )
        self.assertEqual(sent.status_code, 400, sent.content)
        self.assertEqual(sent.json()['error_code'], 'variable_url_not_allowed')
        self.assertFalse(Message.objects.exists())
        self.assertEqual(fake_provider().sent, [])

    def test_allowlisted_auth_https_link_still_sends(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.identity_key}')
        sent = client.post(
            '/api/v1/events',
            {
                'company_id': 40,
                'service': 'identity',
                'event_type': 'identity.auth.magic_link.requested',
                'payload': {
                    'company_name': 'Acme',
                    'magic_link_url': 'https://id.shellui.com/api/v1/magic-link/verify?token=example',
                },
                'recipients': [{'email': 'ada@example.org'}],
            },
            format='json',
        )
        self.assertEqual(sent.status_code, 202, sent.content)
        self.assertEqual(sent.json()['messages'][0]['status'], 'sent')
        self.assertIn('https://id.shellui.com/', fake_provider().sent[-1].html)


class DocsFrameTests(TestCase):
    def test_api_docs_are_not_frameable(self):
        client = APIClient()
        for path in ('/api/docs/', '/api/docs/redoc/'):
            response = client.get(path)
            self.assertEqual(response.status_code, 200, path)
            header = response.headers.get('X-Frame-Options', '')
            self.assertEqual(header, 'DENY', path)


class SupplyChainTests(TestCase):
    def test_workflows_pin_actions_and_check_gitleaks_checksum(self):
        workflows = list((ROOT / '.github' / 'workflows').glob('*.yml'))
        self.assertGreaterEqual(len(workflows), 3)
        for path in workflows:
            text = path.read_text(encoding='utf-8')
            self.assertNotIn('pull_request_target', text, path.name)
            for ref in USES_RE.findall(text):
                if ref.startswith('./'):
                    continue
                version = ref.rsplit('@', 1)[-1]
                self.assertRegex(version, SHA_RE, f'{path.name}: {ref}')
        ci = (ROOT / '.github' / 'workflows' / 'ci.yml').read_text(encoding='utf-8')
        self.assertIn('sha256sum -c', ci)
        self.assertNotRegex(ci, r'curl[^\n]*\|[^\n]*tar')

    def test_production_ws_is_patched_and_audit_is_clean(self):
        listed = subprocess.run(
            ['npm', 'ls', 'ws', '--omit=dev', '--all'],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(listed.returncode, 0, listed.stdout + listed.stderr)
        versions = [tuple(int(part) for part in match) for match in WS_RE.findall(listed.stdout)]
        self.assertTrue(versions, listed.stdout)
        for version in versions:
            self.assertGreaterEqual(version, (8, 23, 0), version)
        audit = subprocess.run(
            ['npm', 'audit', '--omit=dev'],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)
