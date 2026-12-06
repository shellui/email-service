"""A renderer process that cannot run is a server fault, and every refused call records its error_code."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

from django.test import TestCase, override_settings
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from rest_framework.test import APIClient
from shellui_django.telemetry import _reset_for_tests, setup_telemetry

from apps.email import rendering
from apps.email.keys import issue_service_key
from apps.email.service import SendError


def _completed(returncode: int, stderr: bytes = b'') -> SimpleNamespace:
    return SimpleNamespace(returncode=returncode, stdout=b'', stderr=stderr)


class RendererExitTests(TestCase):
    def test_a_node_binary_that_cannot_start_is_renderer_unavailable(self):
        stderr = b'node: error while loading shared libraries: libatomic.so.1: cannot open shared object file'
        for code in (126, 127):
            with self.subTest(returncode=code), mock.patch.object(
                rendering.subprocess, 'run', return_value=_completed(code, stderr)
            ):
                with self.assertLogs('apps.email.rendering', level='ERROR') as logs:
                    with self.assertRaises(SendError) as raised:
                        rendering._run_node([{'document': {}, 'head': '', 'preheader': ''}])
                self.assertEqual((raised.exception.status, raised.exception.code), (503, 'renderer_unavailable'))
                self.assertIn(f'returncode={code}', logs.output[0])
                self.assertIn('libatomic.so.1', logs.output[0])

    def test_a_document_the_renderer_refuses_stays_a_validation_error(self):
        with mock.patch.object(rendering.subprocess, 'run', return_value=_completed(1, b'bad node')):
            with self.assertLogs('apps.email.rendering', level='ERROR'):
                with self.assertRaises(SendError) as raised:
                    rendering._run_node([{'document': {}, 'head': '', 'preheader': ''}])
        self.assertEqual((raised.exception.status, raised.exception.code), (400, 'validation_failed'))
        self.assertEqual(raised.exception.field_errors, {'document': ['render_failed']})


@override_settings(DEBUG=True)
class RefusalSpanTests(TestCase):
    def setUp(self):
        self.span_exporter = InMemorySpanExporter()
        assert setup_telemetry(
            'email-service',
            service_version='test',
            environment='test',
            region='eu',
            span_exporter=self.span_exporter,
        )
        self.addCleanup(_reset_for_tests)

    def test_a_refused_send_records_its_error_code_and_field_names_only(self):
        raw, _client = issue_service_key(
            service='identity',
            allowed_lanes=['auth'],
            allowed_template_prefixes=['identity.'],
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Bearer {raw}')
        with self.assertLogs('apps.email.views', level='WARNING') as logs:
            response = client.post(
                '/api/v1/send',
                {
                    'company_id': 6,
                    'template_key': 'identity.auth.magic_link.requested',
                    'to': [],
                    'variables': {'company_name': 'Acme'},
                },
                format='json',
            )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()['error_code'], 'validation_failed')
        self.assertIn('error_code=validation_failed', logs.output[0])
        self.assertIn('fields=to', logs.output[0])
        self.assertNotIn('Acme', logs.output[0])
        server = next(
            span
            for span in self.span_exporter.get_finished_spans()
            if span.attributes.get('http.route', span.name).endswith('api/v1/send') or span.name.endswith('api/v1/send')
        )
        attributes = dict(server.attributes)
        self.assertEqual(attributes['shellui.error_code'], 'validation_failed')
        self.assertEqual(attributes['shellui.error_fields'], 'to')
