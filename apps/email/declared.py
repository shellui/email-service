"""Events a service declares for itself, so email-service holds no list of that service's events.

A service key calls ``PUT /api/v1/catalog/declared`` with its events. Each one then
behaves like a built-in catalog event: rules, company copies, ``/send`` and ``/events``.
A declared event is always on the transactional lane, and a service can only declare
keys under its own name and its key's template prefixes.
"""

from __future__ import annotations

import re

from django.db import transaction

from apps.email.catalog import LANE_TRANSACTIONAL, LANGUAGES, catalog_services, definition_map
from apps.email.builtin_auth import simple_document
from apps.email.models import DeclaredEvent
from apps.email.rendering import document_tokens
from apps.email.rules import available_tokens
from apps.email.service import SendError
from apps.email.substitution import SubstitutionError

MAX_EVENTS = 50
_KEY = re.compile(r'^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*){2,4}$')
_TOKEN = re.compile(r'^[a-z][a-z0-9_]{0,63}$')
_TYPES = ('string', 'number', 'url')
_TEXT_LIMITS = {'subject': 200, 'preheader': 200, 'heading': 200, 'paragraph': 1000, 'button': 60}


def _text(raw, limit: int, *, required: bool) -> str:
    value = raw.strip() if isinstance(raw, str) else ''
    if (required and not value) or len(value) > limit or (raw is not None and not isinstance(raw, str)):
        raise ValueError
    return value


def _variables(raw) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > 30:
        raise ValueError
    rows, seen = [], set()
    for item in raw:
        token = item.get('token') if isinstance(item, dict) else None
        kind = item.get('type', 'string') if isinstance(item, dict) else None
        if not isinstance(token, str) or not _TOKEN.match(token) or token in seen or kind not in _TYPES:
            raise ValueError
        seen.add(token)
        example = item.get('example', '')
        if not isinstance(example, (str, int)) or isinstance(example, bool) or len(str(example)) > 200:
            raise ValueError
        rows.append(
            {
                'token': token,
                'type': kind,
                'required': item.get('required') is True,
                'description': f'email.var.{token}',
                'example': example,
                'is_url': kind == 'url',
            }
        )
    return rows


def _languages(raw) -> dict[str, dict]:
    if not isinstance(raw, dict) or 'en' not in raw or set(raw) - set(LANGUAGES):
        raise ValueError
    packs = {}
    for language, pack in raw.items():
        if not isinstance(pack, dict):
            raise ValueError
        packs[language] = {
            field: _text(pack.get(field), limit, required=field in {'subject', 'heading', 'paragraph'})
            for field, limit in _TEXT_LIMITS.items()
        }
    return packs


def clean_event(service: str, raw) -> dict:
    """One declared event as a catalog definition. Raises ``ValueError`` on any bad field."""
    if not isinstance(raw, dict):
        raise ValueError
    key = raw.get('key')
    if not isinstance(key, str) or not _KEY.match(key) or not key.startswith(f'{service}.'):
        raise ValueError
    variables = _variables(raw.get('variables', []))
    link_token = next((item['token'] for item in variables if item['type'] == 'url' and item['required']), '')
    image_token = raw.get('image_token') or ''
    if image_token and not any(item['token'] == image_token and item['type'] == 'url' for item in variables):
        raise ValueError
    definition = {
        'key': key,
        'event_type': key,
        'label': _text(raw.get('label'), 120, required=True),
        'description': _text(raw.get('description'), 300, required=False),
        'owner_service': service,
        'lane_class': LANE_TRANSACTIONAL,
        'default_lane': LANE_TRANSACTIONAL,
        'category': LANE_TRANSACTIONAL,
        'default_enabled': False,
        'default_ttl_seconds': None,
        'variables': variables,
        'languages': _languages(raw.get('languages')),
        'link_token': link_token,
        'image_token': image_token,
        'default_template': 'barebone.text-only',
        'company_editable': True,
        'declared': True,
    }
    allowed = available_tokens(definition)
    for pack in definition['languages'].values():
        try:
            used = document_tokens(
                simple_document(pack, link_token, image_token=image_token), pack['subject'], pack['preheader']
            )
        except SubstitutionError:
            raise ValueError from None
        if {token for token in used if not token.startswith('system.')} - allowed:
            raise ValueError
    return definition


def declare(principal, data) -> list[str]:
    """Store the caller's events. Keys it no longer sends are kept, so their rules still resolve."""
    service = principal.service
    if service in catalog_services():
        # Built-in services keep their events in apps.email.catalog.
        raise SendError(403, 'forbidden')
    if not principal.allows_lane(LANE_TRANSACTIONAL):
        raise SendError(403, 'lane_not_allowed')
    events = data.get('events') if isinstance(data, dict) else None
    if not isinstance(events, list) or not events or len(events) > MAX_EVENTS:
        raise SendError(400, 'validation_failed', {'events': ['invalid']})
    cleaned = []
    for index, raw in enumerate(events):
        try:
            definition = clean_event(service, raw)
        except ValueError:
            raise SendError(400, 'validation_failed', {f'events.{index}': ['invalid']}) from None
        if definition['key'] in definition_map() or not principal.allows_template(definition['key']):
            raise SendError(403, 'forbidden', {f'events.{index}': ['key_not_allowed']})
        cleaned.append(definition)
    if len({row['key'] for row in cleaned}) != len(cleaned):
        raise SendError(400, 'validation_failed', {'events': ['duplicate_key']})
    with transaction.atomic():
        for definition in cleaned:
            DeclaredEvent.objects.update_or_create(
                key=definition['key'],
                defaults={'service': service, 'definition': definition},
            )
    return [row['key'] for row in cleaned]
