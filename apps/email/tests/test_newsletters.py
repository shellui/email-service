"""Newsletters: public double opt-in sign-up, per-list unsubscribe, admin API, and sending to a list."""

from __future__ import annotations

import re
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.actions.models import EventLog
from apps.authapi.principal import EmailPrincipal
from apps.email import newsletters
from apps.email.broadcasts import apply_contact_unsubscribe
from apps.email.crypto import email_hmac, encrypt_json
from apps.email.models import (
    CompanyProvider,
    EmailTemplate,
    Message,
    NewsletterSubscriber,
    Suppression,
    Unsubscribe,
)
from apps.email.unsubscribe import unsubscribe_token
from apps.providers.registry import fake_provider

COMPANY = 60
CONFIRM_RE = re.compile(r'/n/confirm/([A-Za-z0-9_-]+)')


def _owner(company_id=COMPANY):
    client = APIClient()
    client.force_authenticate(
        user=EmailPrincipal(user_id=7, company_id=company_id, email='owner@acme.com', is_company_owner=True)
    )
    client.credentials(HTTP_AUTHORIZATION='Bearer owner-jwt')
    return client


@override_settings(
    EMAIL_DELIVER_SYNC=True,
    EMAIL_ALLOW_FAKE_PROVIDER=True,
    PUBLIC_BASE_URL='https://mail.shellui.test',
    EMAIL_PUBLIC_URL='https://mail.shellui.test',
    DEBUG=True,
)
class NewsletterTests(TestCase):
    def setUp(self):
        cache.clear()
        fake_provider().sent.clear()
        self.owner = _owner()
        self.public = APIClient()
        self.provider = CompanyProvider.objects.create(
            company_id=COMPANY,
            provider='fake',
            from_email='hello@acme.com',
            bulk_from_email='news@news.acme.com',
            from_name='Acme',
            credentials_ciphertext=encrypt_json({'marker': 'company'}, setting='EMAIL_CREDENTIALS_KEY'),
            configured=True,
        )

    def _create(self, **extra):
        response = self.owner.post('/api/v1/newsletters', {'name': 'Product news', **extra}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def _subscribe(self, newsletter, email='ada@example.org', **extra):
        headers = extra.pop('headers', {})
        return self.public.post(
            f'/api/v1/public/newsletters/{newsletter["public_key"]}/subscribe',
            {'email': email, **extra},
            format='json',
            **headers,
        )

    def _token(self, email='ada@example.org'):
        messages = [message for message in fake_provider().sent if message.to_email == email]
        self.assertTrue(messages, f'no confirmation sent to {email}')
        match = CONFIRM_RE.search(messages[-1].html)
        self.assertIsNotNone(match)
        return match.group(1)

    def _confirmed(self, newsletter, email):
        self.assertEqual(self._subscribe(newsletter, email).status_code, 202)
        self.assertEqual(self.public.post(f'/n/confirm/{self._token(email)}').status_code, 200)

    def test_a_new_list_has_its_own_confirmation_email(self):
        newsletter = self._create(allowed_origins=['https://shellui.com/'])
        self.assertTrue(newsletter['public_key'].startswith('nl_'))
        self.assertEqual(newsletter['allowed_origins'], ['https://shellui.com'])
        self.assertEqual(newsletter['counts'], {'pending': 0, 'confirmed': 0, 'unsubscribed': 0})
        self.assertEqual(newsletter['sender'], {'from_email': 'hello@acme.com', 'error_code': ''})
        self.assertEqual(
            newsletter['subscribe_url'],
            f'https://mail.shellui.test/api/v1/public/newsletters/{newsletter["public_key"]}/subscribe',
        )
        template = EmailTemplate.objects.get(pk=newsletter['confirmation_template_id'])
        self.assertEqual(template.kind, EmailTemplate.KIND_NEWSLETTER_CONFIRMATION)
        self.assertTrue(template.active_version)
        listed = self.owner.get('/api/v1/templates').json()['templates']
        self.assertNotIn(template.pk, [row['id'] for row in listed])

    def test_sign_up_sends_a_confirmation_in_the_visitor_language(self):
        newsletter = self._create()
        response = self._subscribe(newsletter, headers={'HTTP_ACCEPT_LANGUAGE': 'fr-FR,fr;q=0.9'})
        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(response.json(), {'status': 'pending'})
        [message] = fake_provider().sent
        self.assertEqual(message.subject, 'Confirmez votre inscription à Product news')
        self.assertEqual(message.from_email, 'hello@acme.com')
        self.assertIn('https://mail.shellui.test/n/confirm/', message.html)
        self.assertIn("Confirmer l'inscription", message.text)
        self.assertIn('Merci de vous être inscrit à Product news.', message.text)
        self.assertNotIn('unsubscribe', message.html.lower())
        row = NewsletterSubscriber.objects.get()
        self.assertEqual((row.status, row.language, row.source), ('pending', 'fr', 'form'))

    def test_the_answer_does_not_tell_who_is_subscribed(self):
        newsletter = self._create()
        self._confirmed(newsletter, 'ada@example.org')
        sent = len(fake_provider().sent)
        again = self._subscribe(newsletter, 'ada@example.org')
        self.assertEqual((again.status_code, again.json()), (202, {'status': 'pending'}))
        self.assertEqual(len(fake_provider().sent), sent)

    def test_sign_up_stores_metadata_and_a_public_post_cannot_rewrite_a_confirmed_row(self):
        newsletter = self._create()
        meta = {'project': 'Zebulon', 'message': 'Line one\n<b>two</b>'}
        with self.assertNoLogs('apps', level='INFO'):
            self.assertEqual(self._subscribe(newsletter, metadata=meta).status_code, 202)
        row = NewsletterSubscriber.objects.get()
        self.assertEqual(row.metadata, meta)
        [message] = fake_provider().sent
        self.assertNotIn('Zebulon', message.html + message.text)
        self.public.post(f'/n/confirm/{self._token()}')
        self.assertEqual(self._subscribe(newsletter, metadata={'project': 'Forged'}).status_code, 202)
        row.refresh_from_db()
        self.assertEqual(row.metadata, meta)
        self._subscribe(newsletter)
        row.refresh_from_db()
        self.assertEqual(row.metadata, meta)
        base = f'/api/v1/newsletters/{newsletter["id"]}'
        self.assertEqual(self.owner.get(f'{base}/subscribers').json()['results'][0]['metadata'], meta)
        self.assertIn('""project"": ""Zebulon""', self.owner.get(f'{base}/subscribers.csv').content.decode())

    def test_throttled_pending_sign_up_keeps_its_metadata(self):
        newsletter = self._create()
        self._subscribe(newsletter, metadata={'project': 'First'})
        self.assertEqual(self._subscribe(newsletter, metadata={'project': 'Second'}).status_code, 202)
        self.assertEqual(NewsletterSubscriber.objects.get().metadata, {'project': 'First'})

    @mock.patch('apps.actions.ssrf.validate_webhook_url', side_effect=lambda url, **kw: url)
    def test_newsletter_events_reach_filtered_webhooks_and_email_rules(self, _validate):
        from apps.actions.models import ActionOutbox
        from apps.email import rules
        from apps.email.tests.helpers import library_content

        walk = self._create(name='Walkthrough')
        other = self._create(name='Other')
        made = self.owner.post(
            '/api/v1/actions/rules',
            {'name': 'Hook', 'event_type': 'email.newsletter.requested', 'url': 'https://hooks.example.com/x', 'newsletter_id': walk['id']},
            format='json',
        )
        self.assertEqual(made.status_code, 201, made.content)
        self.assertEqual(made.json()['config']['newsletter_id'], walk['id'])
        bad = self.owner.post(
            '/api/v1/actions/rules',
            {'name': 'Hook', 'event_type': 'email.newsletter.requested', 'url': 'https://hooks.example.com/x', 'newsletter_id': 999999},
            format='json',
        )
        self.assertEqual(bad.json()['field_errors'], {'newsletter_id': ['not_found']})
        rules.create_rule(
            COMPANY,
            {
                'event_type': 'email.newsletter.requested',
                'recipient_mode': 'static',
                'static_recipients': ['team@acme.com'],
                'content': library_content(),
            },
        )
        with self.captureOnCommitCallbacks(execute=True):
            self._subscribe(walk, metadata={'project': 'Zebulon'})
        with self.captureOnCommitCallbacks(execute=True):
            self._subscribe(other, 'bea@example.org')
        [outbox] = ActionOutbox.objects.all()
        data = outbox.envelope['data']
        self.assertEqual((data['list_id'], data['email'], data['metadata']), (walk['id'], 'ada@example.org', {'project': 'Zebulon'}))
        self.assertNotIn('/n/confirm/', str(outbox.envelope))
        team = [m for m in fake_provider().sent if m.to_email == 'team@acme.com']
        self.assertEqual(len(team), 2)
        self.assertNotIn('/n/confirm/', team[0].html + team[0].text)

    def test_email_rules_can_be_bound_to_one_newsletter_and_use_the_transactional_lane(self):
        from apps.email import rules
        from apps.email.models import Message
        from apps.email.tests.helpers import library_content

        walk = self._create(name='Book a walkthrough')
        other = self._create(name='Other')

        def rule(to, **extra):
            return rules.create_rule(
                COMPANY,
                {
                    'event_type': 'email.newsletter.requested',
                    'recipient_mode': 'static',
                    'static_recipients': [to],
                    'content': library_content(),
                    **extra,
                },
            )

        bound = rule('sales@acme.com', newsletter_id=walk['id'])
        rule('team@acme.com')
        self.assertEqual(rules.rule_payload(bound)['newsletter_id'], walk['id'])
        with self.captureOnCommitCallbacks(execute=True):
            self._subscribe(walk)
        with self.captureOnCommitCallbacks(execute=True):
            self._subscribe(other, 'bea@example.org')
        sent = [m.to_email for m in fake_provider().sent]
        self.assertEqual(sent.count('sales@acme.com'), 1)
        self.assertEqual(sent.count('team@acme.com'), 2)
        # Rule notifications and the double opt-in confirmation never wait behind bulk sends.
        self.assertEqual(set(Message.objects.values_list('lane', flat=True)), {'transactional'})

        response = self.owner.patch(f'/api/v1/rules/{bound.pk}', {'newsletter_id': None}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(response.json()['newsletter_id'])
        with self.assertRaises(rules.SendError) as missing:
            rule('x@acme.com', newsletter_id=999999)
        self.assertEqual(missing.exception.field_errors, {'newsletter_id': ['not_found']})
        with self.assertRaises(rules.SendError) as wrong_event:
            rules.create_rule(
                COMPANY,
                {'event_type': 'storage.object.deleted', 'newsletter_id': walk['id'], 'content': library_content()},
            )
        self.assertEqual(wrong_event.exception.field_errors, {'newsletter_id': ['not_newsletter_event']})

    @mock.patch('apps.actions.ssrf.validate_webhook_url', side_effect=lambda url, **kw: url)
    def test_newsletter_filter_is_rejected_on_other_events(self, _validate):
        from django.core.exceptions import ValidationError

        from apps.actions.models import ActionRule
        from apps.email.models import EmailRule

        walk = self._create(name='Request a demo')
        bad = self.owner.post(
            '/api/v1/actions/rules',
            {'name': 'Hook', 'event_type': 'email.message.bounced', 'url': 'https://hooks.example.com/x', 'newsletter_id': walk['id']},
            format='json',
        )
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json()['field_errors'], {'newsletter_id': ['not_newsletter_event']})
        made = self.owner.post(
            '/api/v1/actions/rules',
            {'name': 'Hook', 'event_type': 'email.message.bounced', 'url': 'https://hooks.example.com/x'},
            format='json',
        )
        patched = self.owner.patch(f"/api/v1/actions/rules/{made.json()['id']}", {'newsletter_id': walk['id']}, format='json')
        self.assertEqual(patched.json()['field_errors'], {'newsletter_id': ['not_newsletter_event']})
        # Model clean, used by Django admin.
        hook = ActionRule(company_id=COMPANY, name='h', event_type='email.message.bounced', config={'newsletter_id': walk['id']})
        with self.assertRaises(ValidationError):
            hook.clean()
        hook.event_type = 'email.newsletter.confirmed'
        hook.clean()
        rule = EmailRule(company_id=COMPANY, service='storage', event_type='email.message.bounced', newsletter_id=walk['id'])
        with self.assertRaises(ValidationError):
            rule.clean()
        rule.event_type = 'email.newsletter.requested'
        rule.clean()

    @mock.patch('apps.actions.ssrf.validate_webhook_url', side_effect=lambda url, **kw: url)
    def test_newsletter_webhooks_wait_for_commit_and_never_carry_tokens(self, _validate):
        from apps.actions.models import ActionOutbox

        newsletter = self._create()
        for event in ('email.newsletter.requested', 'email.newsletter.confirmed', 'email.newsletter.unsubscribed'):
            self.owner.post(
                '/api/v1/actions/rules',
                {'name': event, 'event_type': event, 'url': 'https://hooks.example.com/x'},
                format='json',
            )
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self._subscribe(newsletter)
        self.assertFalse(ActionOutbox.objects.exists())
        for callback in callbacks:
            callback()
        self.assertEqual(ActionOutbox.objects.count(), 1)
        token = self._token()
        with self.captureOnCommitCallbacks(execute=True):
            self.public.post(f'/n/confirm/{token}')
        events = {o.event_type: o.envelope for o in ActionOutbox.objects.all()}
        self.assertIn('email.newsletter.confirmed', events)
        for envelope in events.values():
            text = str(envelope)
            self.assertNotIn(token, text)
            self.assertNotIn('/n/confirm/', text)
            self.assertNotIn('confirm_url', text)
            self.assertNotIn('token', envelope['data'])

    def test_invalid_metadata_is_rejected(self):
        newsletter = self._create()
        cases = {
            'metadata_invalid': ['x'],
            'metadata_key_invalid': {'Project': 'x'},
            'metadata_value_invalid': {'project': 3},
            'metadata_value_too_long': {'message': 'x' * 2001},
            'metadata_too_many_keys': {f'k{i}': 'x' for i in range(11)},
            'metadata_too_large': {f'k{i}': 'x' * 1000 for i in range(9)},
        }
        for code, value in cases.items():
            response = self._subscribe(newsletter, metadata=value)
            self.assertEqual(response.status_code, 400, code)
            self.assertEqual(response.json()['field_errors']['metadata'], [code])
        self.assertFalse(NewsletterSubscriber.objects.exists())

    def test_the_honeypot_answers_like_a_sign_up(self):
        newsletter = self._create()
        response = self._subscribe(newsletter, website='https://spam.example')
        self.assertEqual(response.status_code, 202)
        self.assertFalse(NewsletterSubscriber.objects.exists())
        self.assertEqual(fake_provider().sent, [])

    @override_settings(EMAIL_NEWSLETTER_PUBLIC_SUBSCRIBE_ENABLED=False)
    def test_paused_public_subscribe_returns_503_without_side_effects(self):
        from apps.email.models import Message

        newsletter = self._create()
        response = self._subscribe(newsletter)
        self.assertEqual(response.status_code, 503, response.content)
        self.assertEqual(response.json()['error_code'], 'newsletter_subscriptions_paused')
        self.assertEqual(set(response.json()) - {'request_id'}, {'error_code'})
        self.assertFalse(NewsletterSubscriber.objects.exists())
        self.assertFalse(Message.objects.exists())
        self.assertEqual(fake_provider().sent, [])

    @override_settings(EMAIL_NEWSLETTER_PUBLIC_SUBSCRIBE_ENABLED=False)
    def test_paused_public_subscribe_refuses_a_pending_resend(self):
        from apps.email.models import Message

        newsletter = self._create()
        with override_settings(EMAIL_NEWSLETTER_PUBLIC_SUBSCRIBE_ENABLED=True):
            self.assertEqual(self._subscribe(newsletter).status_code, 202)
        sent = len(fake_provider().sent)
        queued = Message.objects.count()
        response = self._subscribe(newsletter)
        self.assertEqual(response.status_code, 503, response.content)
        self.assertEqual(response.json()['error_code'], 'newsletter_subscriptions_paused')
        self.assertEqual(NewsletterSubscriber.objects.count(), 1)
        self.assertEqual(NewsletterSubscriber.objects.get().status, 'pending')
        self.assertEqual(Message.objects.count(), queued)
        self.assertEqual(len(fake_provider().sent), sent)

    @override_settings(EMAIL_NEWSLETTER_PUBLIC_SUBSCRIBE_ENABLED=True)
    def test_public_subscribe_stays_open_when_the_switch_is_on(self):
        newsletter = self._create()
        response = self._subscribe(newsletter)
        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(response.json(), {'status': 'pending'})
        self.assertEqual(NewsletterSubscriber.objects.get().status, 'pending')
        self.assertEqual(len(fake_provider().sent), 1)

    def test_confirm_and_unsubscribe_still_work_when_public_subscribe_is_paused(self):
        newsletter = self._create()
        self.assertEqual(self._subscribe(newsletter).status_code, 202)
        token = self._token()
        with override_settings(EMAIL_NEWSLETTER_PUBLIC_SUBSCRIBE_ENABLED=False):
            with self.captureOnCommitCallbacks(execute=True):
                done = self.public.post(f'/n/confirm/{token}')
            self.assertEqual(done.status_code, 200, done.content)
            self.assertEqual(NewsletterSubscriber.objects.get().status, 'confirmed')
            unsub = unsubscribe_token(
                COMPANY, 'ada@example.org', newsletters.unsubscribe_category(newsletter['id'])
            )
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.public.post(f'/u/{unsub}').status_code, 200)
            self.assertEqual(NewsletterSubscriber.objects.get().status, 'unsubscribed')

    @override_settings(EMAIL_NEWSLETTER_IP_PER_HOUR=2)
    def test_sign_ups_are_rate_limited_per_ip(self):
        newsletter = self._create()
        for index in range(2):
            self.assertEqual(self._subscribe(newsletter, f'p{index}@example.org').status_code, 202)
        fake_provider().sent.clear()
        Message.objects.all().delete()
        self._assert_subscribe_rejected(self._subscribe(newsletter, 'blocked@example.org'), 429, 'rate_limited')

    def _assert_subscribe_rejected(self, response, status, error_code):
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(response.json()['error_code'], error_code)
        self.assertFalse(NewsletterSubscriber.objects.filter(email_hmac=email_hmac('blocked@example.org')).exists())
        self.assertFalse(Message.objects.filter(event_type='newsletter_confirmation').exists())
        self.assertEqual(fake_provider().sent, [])

    @override_settings(EMAIL_NEWSLETTER_IP_PER_HOUR=100, EMAIL_NEWSLETTER_IP_PER_DAY=2)
    def test_sign_ups_are_rate_limited_per_ip_per_day(self):
        newsletter = self._create()
        for index in range(2):
            self.assertEqual(self._subscribe(newsletter, f'p{index}@example.org').status_code, 202)
        fake_provider().sent.clear()
        Message.objects.all().delete()
        self._assert_subscribe_rejected(self._subscribe(newsletter, 'blocked@example.org'), 429, 'rate_limited')

    @override_settings(
        EMAIL_NEWSLETTER_IP_PER_HOUR=100,
        EMAIL_NEWSLETTER_IP_PER_DAY=100,
        EMAIL_NEWSLETTER_LIST_PER_DAY=2,
        EMAIL_NEWSLETTER_GLOBAL_PER_DAY=100,
    )
    def test_public_confirmations_are_capped_per_list_per_day(self):
        newsletter = self._create()
        for index in range(2):
            self.assertEqual(self._subscribe(newsletter, f'p{index}@example.org').status_code, 202)
        self.assertEqual(NewsletterSubscriber.objects.count(), 2)
        self.assertEqual(len(fake_provider().sent), 2)
        fake_provider().sent.clear()
        Message.objects.all().delete()
        self._assert_subscribe_rejected(self._subscribe(newsletter, 'blocked@example.org'), 429, 'rate_limited')
        self.assertEqual(NewsletterSubscriber.objects.count(), 2)

    @override_settings(
        EMAIL_NEWSLETTER_IP_PER_HOUR=100,
        EMAIL_NEWSLETTER_IP_PER_DAY=100,
        EMAIL_NEWSLETTER_LIST_PER_DAY=100,
        EMAIL_NEWSLETTER_GLOBAL_PER_DAY=2,
    )
    def test_public_confirmations_are_capped_globally_per_day(self):
        first = self._create()
        second = self._create(name='Changelog')
        self.assertEqual(self._subscribe(first, 'a@example.org').status_code, 202)
        self.assertEqual(self._subscribe(second, 'b@example.org').status_code, 202)
        fake_provider().sent.clear()
        Message.objects.all().delete()
        self._assert_subscribe_rejected(self._subscribe(first, 'blocked@example.org'), 429, 'rate_limited')
        self.assertEqual(NewsletterSubscriber.objects.count(), 2)

    @override_settings(
        EMAIL_NEWSLETTER_IP_PER_HOUR=100,
        EMAIL_NEWSLETTER_IP_PER_DAY=100,
        EMAIL_NEWSLETTER_LIST_PER_DAY=1,
        EMAIL_NEWSLETTER_GLOBAL_PER_DAY=1,
    )
    def test_pending_and_confirmed_sign_ups_do_not_spend_the_daily_budget(self):
        newsletter = self._create()
        self.assertEqual(self._subscribe(newsletter, 'ada@example.org').status_code, 202)
        pending = self._subscribe(newsletter, 'ada@example.org')
        self.assertEqual((pending.status_code, pending.json()), (202, {'status': 'pending'}))
        self.public.post(f'/n/confirm/{self._token()}')
        confirmed = self._subscribe(newsletter, 'ada@example.org')
        self.assertEqual((confirmed.status_code, confirmed.json()), (202, {'status': 'pending'}))
        self.assertEqual(len(fake_provider().sent), 1)
        fake_provider().sent.clear()
        Message.objects.filter(event_type='newsletter_confirmation').delete()
        self._assert_subscribe_rejected(self._subscribe(newsletter, 'blocked@example.org'), 429, 'rate_limited')

    @override_settings(
        EMAIL_NEWSLETTER_IP_PER_HOUR=100,
        EMAIL_NEWSLETTER_IP_PER_DAY=0,
        EMAIL_NEWSLETTER_LIST_PER_DAY=0,
        EMAIL_NEWSLETTER_GLOBAL_PER_DAY=0,
        EMAIL_NEWSLETTER_LIST_PER_HOUR=100,
    )
    def test_zero_daily_caps_are_unlimited(self):
        newsletter = self._create()
        for index in range(3):
            self.assertEqual(self._subscribe(newsletter, f'z{index}@example.org').status_code, 202)
        self.assertEqual(len(fake_provider().sent), 3)

    def test_a_pending_address_is_not_mailed_again(self):
        newsletter = self._create()
        first = self._subscribe(newsletter)
        self.assertEqual((first.status_code, first.json()), (202, {'status': 'pending'}))
        NewsletterSubscriber.objects.update(confirm_sent_at=timezone.now() - timedelta(minutes=11))
        again = self._subscribe(newsletter)
        self.assertEqual((again.status_code, again.json()), (202, {'status': 'pending'}))
        self.assertEqual(len(fake_provider().sent), 1)
        self.assertEqual(Message.objects.filter(event_type='newsletter_confirmation').count(), 1)

    @override_settings(CORS_ALLOW_ALL_ORIGINS=False)
    def test_allowed_origins_and_cors(self):
        newsletter = self._create(allowed_origins=['https://shellui.com'])
        url = f'/api/v1/public/newsletters/{newsletter["public_key"]}/subscribe'
        preflight = self.public.options(
            url,
            HTTP_ORIGIN='https://shellui.com',
            HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST',
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS='content-type',
        )
        self.assertEqual(preflight['Access-Control-Allow-Origin'], 'https://shellui.com')
        allowed = self._subscribe(newsletter, headers={'HTTP_ORIGIN': 'https://shellui.com'})
        self.assertEqual(allowed.status_code, 202)
        self.assertEqual(allowed['Access-Control-Allow-Origin'], 'https://shellui.com')
        blocked = self._subscribe(newsletter, 'bea@example.org', headers={'HTTP_ORIGIN': 'https://evil.example'})
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(blocked.json()['error_code'], 'origin_not_allowed')
        self.assertEqual(blocked['Access-Control-Allow-Origin'], 'https://evil.example')
        self.assertNotIn('Access-Control-Allow-Credentials', blocked)
        sent_before = len(fake_provider().sent)
        missing = self._subscribe(newsletter, 'blocked@example.org')
        self.assertEqual(missing.status_code, 403)
        self.assertEqual(missing.json()['error_code'], 'origin_required')
        self.assertFalse(NewsletterSubscriber.objects.filter(email_hmac=email_hmac('blocked@example.org')).exists())
        self.assertEqual(len(fake_provider().sent), sent_before)
        self.assertFalse(Message.objects.filter(to_email='blocked@example.org').exists())
        open_list = self._create(name='Open')
        self.assertEqual(self._subscribe(open_list, 'open@example.org').status_code, 202)
        missing_url = '/api/v1/public/newsletters/nl_nope/subscribe'
        preflight = self.public.options(
            missing_url, HTTP_ORIGIN='http://localhost:3000', HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST'
        )
        self.assertEqual(preflight.status_code, 200)
        self.assertEqual(preflight['Access-Control-Allow-Origin'], 'http://localhost:3000')
        missing = self.public.post(
            missing_url, {'email': 'a@b.co'}, format='json', HTTP_ORIGIN='http://localhost:3000'
        )
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()['error_code'], 'newsletter_not_found')
        self.assertEqual(missing['Access-Control-Allow-Origin'], 'http://localhost:3000')
        closed = self.public.options(
            '/api/v1/newsletters', HTTP_ORIGIN='https://evil.example', HTTP_ACCESS_CONTROL_REQUEST_METHOD='GET'
        )
        self.assertNotIn('Access-Control-Allow-Origin', closed)

    def test_turnstile_is_checked_when_configured(self):
        newsletter = self._create()
        self.owner.patch(
            f'/api/v1/newsletters/{newsletter["id"]}',
            {'turnstile_site_key': '0x4AAA', 'turnstile_secret': 'secret'},
            format='json',
        )
        detail = self.owner.get(f'/api/v1/newsletters/{newsletter["id"]}').json()
        self.assertTrue(detail['turnstile_configured'])
        self.assertNotIn('turnstile_secret', detail)
        self.assertEqual(self._subscribe(newsletter).json()['error_code'], 'turnstile_failed')
        verdict = mock.Mock(status_code=200)
        verdict.json.return_value = {'success': True}
        with mock.patch('apps.email.newsletters.requests.post', return_value=verdict) as post:
            response = self._subscribe(newsletter, turnstile_token='tok')
        self.assertEqual(response.status_code, 202)
        self.assertEqual(post.call_args.kwargs['data']['secret'], 'secret')

    @override_settings(
        EMAIL_NEWSLETTER_IP_PER_HOUR=100,
        EMAIL_NEWSLETTER_IP_PER_DAY=100,
        EMAIL_NEWSLETTER_LIST_PER_HOUR=1,
        EMAIL_NEWSLETTER_LIST_PER_DAY=1,
        EMAIL_NEWSLETTER_GLOBAL_PER_DAY=1,
    )
    def test_failed_turnstile_does_not_consume_the_list_cap(self):
        newsletter = self._create()
        self.owner.patch(
            f'/api/v1/newsletters/{newsletter["id"]}',
            {'turnstile_site_key': '0x4AAA', 'turnstile_secret': 'secret'},
            format='json',
        )
        for index in range(3):
            failed = self._subscribe(newsletter, f'bot{index}@example.org')
            self.assertEqual(failed.status_code, 400, failed.content)
            self.assertEqual(failed.json()['error_code'], 'turnstile_failed')
        self.assertFalse(NewsletterSubscriber.objects.exists())
        self.assertEqual(fake_provider().sent, [])
        verdict = mock.Mock(status_code=200)
        verdict.json.return_value = {'success': True}
        with mock.patch('apps.email.newsletters.requests.post', return_value=verdict):
            allowed = self._subscribe(newsletter, 'ada@example.org', turnstile_token='tok')
            self.assertEqual(allowed.status_code, 202, allowed.content)
            blocked = self._subscribe(newsletter, 'bea@example.org', turnstile_token='tok')
        self.assertEqual(blocked.status_code, 429, blocked.content)
        self.assertEqual(blocked.json()['error_code'], 'rate_limited')
        self.assertEqual(NewsletterSubscriber.objects.count(), 1)

    def test_opening_the_link_does_not_confirm_but_the_button_does(self):
        newsletter = self._create()
        self._subscribe(newsletter)
        token = self._token()
        page = self.public.get(f'/n/confirm/{token}')
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Confirm subscription')
        self.assertEqual(NewsletterSubscriber.objects.get().status, 'pending')
        with self.captureOnCommitCallbacks(execute=True):
            done = self.public.post(f'/n/confirm/{token}')
        self.assertContains(done, 'You are subscribed')
        row = NewsletterSubscriber.objects.get()
        self.assertEqual(row.status, 'confirmed')
        self.assertIsNotNone(row.confirmed_at)
        self.assertTrue(EventLog.objects.filter(event_type='email.newsletter.confirmed').exists())
        self.assertEqual(self.public.get('/n/confirm/not-a-token').status_code, 404)

    def test_confirmation_redirects_to_the_website(self):
        newsletter = self._create(confirmed_redirect_url='https://shellui.com/newsletter/confirmed/')
        self._subscribe(newsletter)
        response = self.public.post(f'/n/confirm/{self._token()}')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], 'https://shellui.com/newsletter/confirmed/')

    @override_settings(EMAIL_NEWSLETTER_CONFIRM_HOURS=1)
    def test_confirmation_links_expire(self):
        newsletter = self._create()
        self._subscribe(newsletter)
        token = self._token()
        NewsletterSubscriber.objects.update(confirm_sent_at=timezone.now() - timedelta(hours=2))
        self.assertEqual(self.public.post(f'/n/confirm/{token}').status_code, 404)
        self.assertEqual(NewsletterSubscriber.objects.get().status, 'pending')

    def test_unsubscribe_link_leaves_one_list_only(self):
        first = self._create()
        second = self._create(name='Changelog')
        self._confirmed(first, 'ada@example.org')
        self._confirmed(second, 'ada@example.org')
        token = unsubscribe_token(COMPANY, 'ada@example.org', newsletters.unsubscribe_category(first['id']))
        page = self.public.get(f'/u/{token}')
        self.assertContains(page, 'Stop receiving Product news.')
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.public.post(f'/u/{token}').status_code, 200)
        statuses = dict(NewsletterSubscriber.objects.values_list('list_id', 'status'))
        self.assertEqual(statuses, {first['id']: 'unsubscribed', second['id']: 'confirmed'})
        self.assertFalse(Unsubscribe.objects.exists())
        self.assertTrue(EventLog.objects.filter(event_type='email.newsletter.unsubscribed').exists())
        foreign = unsubscribe_token(COMPANY + 1, 'ada@example.org', newsletters.unsubscribe_category(second['id']))
        self.assertEqual(self.public.post(f'/u/{foreign}').status_code, 404)

    def test_company_wide_unsubscribes_reach_every_list(self):
        newsletter = self._create()
        self._confirmed(newsletter, 'ada@example.org')
        self._confirmed(newsletter, 'bea@example.org')
        self.public.post(f'/u/{unsubscribe_token(COMPANY, "ada@example.org", "bulk")}')
        self.assertTrue(apply_contact_unsubscribe([COMPANY], {'email': 'bea@example.org', 'unsubscribed': True}))
        self.assertEqual(
            set(NewsletterSubscriber.objects.values_list('status', flat=True)),
            {NewsletterSubscriber.STATUS_UNSUBSCRIBED},
        )

    def test_signing_up_again_after_leaving_needs_a_new_confirmation(self):
        newsletter = self._create()
        self._confirmed(newsletter, 'ada@example.org')
        row = NewsletterSubscriber.objects.get()
        newsletters.unsubscribe_subscriber(row, source='test')
        self._subscribe(newsletter)
        row.refresh_from_db()
        self.assertEqual(row.status, 'pending')

    def test_send_a_broadcast_to_confirmed_subscribers(self):
        newsletter = self._create()
        self._confirmed(newsletter, 'ada@example.org')
        self._confirmed(newsletter, 'bea@example.org')
        self._subscribe(newsletter, 'pending@example.org')
        Unsubscribe.objects.create(
            company_id=COMPANY, email_hmac=email_hmac('bea@example.org'), category='bulk', source='link'
        )
        fake_provider().sent.clear()
        audience = {'mode': 'newsletter', 'list_id': newsletter['id']}
        created = self.owner.post(
            '/api/v1/broadcasts',
            {'name': 'Issue 1', 'source_key': 'barebone.product-update', 'audience': audience},
            format='json',
        )
        self.assertEqual(created.status_code, 201, created.content)
        broadcast = created.json()
        self.assertEqual(broadcast['audience']['list_id'], newsletter['id'])
        with mock.patch('apps.email.broadcasts.requests.get') as identity:
            preview = self.owner.post(f'/api/v1/broadcasts/{broadcast["id"]}/preview', {}, format='json').json()
            sent = self.owner.post(f'/api/v1/broadcasts/{broadcast["id"]}/send')
        identity.assert_not_called()
        self.assertEqual((preview['total'], preview['sendable']), (2, 2))
        self.assertEqual(sent.status_code, 202, sent.content)
        messages = {message.to_email: message for message in fake_provider().sent}
        self.assertEqual(set(messages), {'ada@example.org', 'bea@example.org'})
        link = messages['ada@example.org'].headers['List-Unsubscribe']
        token = re.search(r'/u/([^>]+)>', link).group(1)
        self.assertIn(f'.list-{newsletter["id"]}.', token)

    def test_a_broadcast_cannot_use_another_company_list(self):
        foreign = newsletters.create_list(COMPANY + 1, {'name': 'Theirs'}, None)
        response = self.owner.post(
            '/api/v1/broadcasts',
            {
                'name': 'Nope',
                'source_key': 'barebone.product-update',
                'audience': {'mode': 'newsletter', 'list_id': foreign.pk},
            },
            format='json',
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('audience.list_id', response.json()['field_errors'])

    def test_admin_adds_imports_and_exports_subscribers(self):
        newsletter = self._create()
        base = f'/api/v1/newsletters/{newsletter["id"]}'
        added = self.owner.post(f'{base}/subscribers', {'email': 'ada@example.org', 'mode': 'consented'}, format='json')
        self.assertEqual(added.status_code, 201, added.content)
        self.assertEqual(added.json()['outcome'], 'added')
        self.assertEqual(added.json()['subscriber']['status'], 'confirmed')
        invited = self.owner.post(f'{base}/subscribers', {'email': 'bea@example.org'}, format='json')
        self.assertEqual(invited.json()['outcome'], 'sent')
        Suppression.objects.create(
            company_id=COMPANY,
            email_hmac=email_hmac('bounced@example.org'),
            email_masked='b***@example.org',
            reason=Suppression.REASON_HARD_BOUNCE,
            lanes=[],
        )
        csv_text = 'email,first_name,language\ncarl@example.org,=cmd(),fr\nnope\nada@example.org,,\nbounced@example.org,,\n'
        imported = self.owner.post(f'{base}/subscribers/import', {'csv': csv_text, 'mode': 'consented'}, format='json')
        self.assertEqual(
            imported.json(),
            {'added': 1, 'existing': 1, 'invalid': 1, 'skipped_unsubscribed': 0, 'skipped_suppressed': 1},
        )
        page = self.owner.get(f'{base}/subscribers?status=confirmed').json()
        self.assertEqual(page['count'], 2)
        export = self.owner.get(f'{base}/subscribers.csv')
        self.assertEqual(export.status_code, 200)
        self.assertEqual(export['Content-Type'], 'text/csv; charset=utf-8')
        body = export.content.decode()
        self.assertIn('carl@example.org,\'=cmd(),fr,confirmed,import', body)
        sid = page['results'][0]['id']
        self.assertEqual(self.owner.delete(f'{base}/subscribers/{sid}').status_code, 204)
        self.assertEqual(self.owner.delete(f'{base}/subscribers/{sid}').status_code, 404)

    def test_consented_add_respects_an_unsubscribe(self):
        newsletter = self._create()
        self._confirmed(newsletter, 'ada@example.org')
        newsletters.unsubscribe_subscriber(NewsletterSubscriber.objects.get(), source='test')
        response = self.owner.post(
            f'/api/v1/newsletters/{newsletter["id"]}/subscribers',
            {'email': 'ada@example.org', 'mode': 'consented'},
            format='json',
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['error_code'], 'subscriber_unsubscribed')

    def test_rotating_the_key_retires_the_old_form(self):
        newsletter = self._create()
        rotated = self.owner.post(f'/api/v1/newsletters/{newsletter["id"]}/rotate-key').json()
        self.assertNotEqual(rotated['public_key'], newsletter['public_key'])
        self.assertEqual(self._subscribe(newsletter).status_code, 404)
        self.assertEqual(self._subscribe(rotated).status_code, 202)

    def test_other_companies_cannot_see_a_list(self):
        newsletter = self._create()
        other = _owner(COMPANY + 1)
        self.assertEqual(other.get(f'/api/v1/newsletters/{newsletter["id"]}').status_code, 403)
        self.assertEqual(other.get(f'/api/v1/newsletters/{newsletter["id"]}/subscribers.csv').status_code, 403)
        self.assertEqual(other.get('/api/v1/newsletters').json()['newsletters'], [])
        self.assertEqual(APIClient().get('/api/v1/newsletters').status_code, 401)

    def test_deleting_a_list_removes_its_confirmation_email(self):
        newsletter = self._create()
        self._subscribe(newsletter)
        self.assertEqual(self.owner.delete(f'/api/v1/newsletters/{newsletter["id"]}').status_code, 204)
        self.assertFalse(EmailTemplate.objects.filter(pk=newsletter['confirmation_template_id']).exists())
        self.assertFalse(NewsletterSubscriber.objects.exists())

    def test_without_a_sender_the_form_is_unavailable(self):
        self.provider.delete()
        newsletter = self._create()
        self.assertNotEqual(newsletter['sender']['error_code'], '')
        response = self._subscribe(newsletter)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['error_code'], 'newsletter_unavailable')

    @override_settings(EMAIL_NEWSLETTER_PENDING_DAYS=7)
    def test_purge_drops_stale_sign_ups_and_forgets_people_who_left(self):
        newsletter = self._create()
        self._subscribe(newsletter, 'stale@example.org')
        self._confirmed(newsletter, 'left@example.org')
        newsletters.unsubscribe_subscriber(
            NewsletterSubscriber.objects.get(email_hmac=email_hmac('left@example.org')), source='test'
        )
        old = timezone.now() - timedelta(days=8)
        NewsletterSubscriber.objects.filter(email_hmac=email_hmac('stale@example.org')).update(confirm_sent_at=old)
        NewsletterSubscriber.objects.filter(email_hmac=email_hmac('left@example.org')).update(unsubscribed_at=old)
        call_command('purge_expired_data', stdout=mock.Mock())
        self.assertFalse(NewsletterSubscriber.objects.filter(email_hmac=email_hmac('stale@example.org')).exists())
        left = NewsletterSubscriber.objects.get(email_hmac=email_hmac('left@example.org'))
        self.assertEqual(left.email_ciphertext, '')
        self.assertEqual(left.status, 'unsubscribed')

    def test_privacy_erase_removes_subscribers(self):
        newsletter = self._create()
        self._subscribe(newsletter)
        staff = APIClient()
        staff.force_authenticate(user=EmailPrincipal(user_id=1, company_id=None, email='s@shellui.com', is_staff=True))
        response = staff.post(
            '/api/v1/privacy/erase', {'company_id': COMPANY, 'email': 'ada@example.org'}, format='json'
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(NewsletterSubscriber.objects.exists())
