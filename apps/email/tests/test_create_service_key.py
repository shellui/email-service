"""create_service_key requires an explicit company scope."""

from __future__ import annotations

from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from apps.email.models import ServiceClient


def run(*args: str) -> tuple[str, str]:
    out, err = StringIO(), StringIO()
    call_command('create_service_key', *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


class CreateServiceKeyTests(TestCase):
    def test_scoped_key(self):
        out, err = run('--service', 'saas', '--name', 'saas-production', '--prefixes', 'saas.', '--allowed-company', '1')
        row = ServiceClient.objects.get(service='saas')
        self.assertEqual(row.allowed_company_ids, [1])
        self.assertEqual(row.name, 'saas-production')
        self.assertEqual(row.allowed_template_prefixes, ['saas.'])
        self.assertNotIn('every company', err)
        self.assertIn('esk_', out.splitlines()[-1])

    def test_repeated_flag_deduplicates(self):
        run('--service', 'saas', '--allowed-company', '1', '--allowed-company', '2', '--allowed-company', '1')
        self.assertEqual(ServiceClient.objects.get(service='saas').allowed_company_ids, [1, 2])

    def test_refuses_without_scope(self):
        with self.assertRaisesMessage(CommandError, '--allowed-company <id>'):
            run('--service', 'saas')
        self.assertFalse(ServiceClient.objects.exists())

    def test_all_companies_warns(self):
        _out, err = run('--service', 'identity', '--all-companies')
        self.assertIsNone(ServiceClient.objects.get(service='identity').allowed_company_ids)
        self.assertIn('Warning: this key can address every company.', err)

    def test_both_flags_are_refused(self):
        with self.assertRaisesMessage(CommandError, 'not both'):
            run('--service', 'saas', '--allowed-company', '1', '--all-companies')
        self.assertFalse(ServiceClient.objects.exists())

    def test_invalid_ids_are_refused(self):
        for value in ('0', '-3'):
            with self.subTest(value=value), self.assertRaisesMessage(CommandError, 'positive integer'):
                run('--service', 'saas', '--allowed-company', value)
        with self.assertRaises(CommandError):
            run('--service', 'saas', '--allowed-company', 'abc')
        self.assertFalse(ServiceClient.objects.exists())
