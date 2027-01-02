from django.test import SimpleTestCase, override_settings

from apps.email.service import SendError, _normalize_recipient


class LocalhostRecipientTests(SimpleTestCase):
    @override_settings(DEBUG=True)
    def test_the_dev_stack_can_send_to_its_seeded_account(self):
        self.assertEqual(_normalize_recipient({'email': 'dev@localhost'}, 0)['email'], 'dev@localhost')

    @override_settings(DEBUG=False)
    def test_production_refuses_localhost(self):
        with self.assertRaises(SendError) as raised:
            _normalize_recipient({'email': 'dev@localhost'}, 0)
        self.assertEqual(raised.exception.code, 'recipient_invalid')

    @override_settings(DEBUG=True)
    def test_debug_still_refuses_other_bare_names(self):
        for email in ('dev@intranet', 'dev@', '@localhost', 'a b@localhost', 'a@b@localhost'):
            with self.subTest(email=email), self.assertRaises(SendError):
                _normalize_recipient({'email': email}, 0)
