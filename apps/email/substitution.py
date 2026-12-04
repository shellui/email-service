"""Placeholder substitution. No logic, no Django or Jinja tags."""

from __future__ import annotations

import re
from html import escape, unescape
from urllib.parse import urlparse

TOKEN_RE = re.compile(
    r'\{\{\s*([a-zA-Z_][a-zA-Z0-9_.]*)\s*(?:\|\s*default\s*:\s*"([^"]*)"\s*)?\}\}'
)
# React Email writes the quotes of a default as `&quot;` in rendered HTML.
HTML_TOKEN_RE = re.compile(
    r'\{\{\s*([a-zA-Z_][a-zA-Z0-9_.]*)\s*'
    r'(?:\|\s*default\s*:\s*(?:"|&quot;|&#34;)((?:(?!&quot;|&#34;)[^"])*)(?:"|&quot;|&#34;)\s*)?\}\}'
)
TAG_RE = re.compile(r'\{%|%\}|\{#|#\}')

_ALLOWED_URL_SCHEMES = {'https', 'mailto', 'tel'}
_HREF_RE = re.compile(r"""(?i)\bhref\s*=\s*(?:"([^"]*)"|'([^']*)')""")


class SubstitutionError(Exception):
    def __init__(self, code: str, field: str):
        self.code = code
        self.field = field
        super().__init__(code)


def find_tokens(source: str) -> set[str]:
    return {match.group(1) for match in TOKEN_RE.finditer(source or '')}


def reject_template_tags(source: str) -> None:
    if TAG_RE.search(source or ''):
        raise SubstitutionError('template_tags_forbidden', 'document')


def escape_keeping_tokens(text: str) -> str:
    """HTML-escape literal text and leave ``{{ token }}`` placeholders intact."""
    parts: list[str] = []
    last = 0
    for match in TOKEN_RE.finditer(text or ''):
        parts.append(escape(text[last : match.start()], quote=True))
        parts.append(match.group(0))
        last = match.end()
    parts.append(escape((text or '')[last:], quote=True))
    return ''.join(parts)


def _lookup(variables: dict, token: str, default: str | None) -> tuple[str, bool]:
    if token in variables and variables[token] not in (None, ''):
        return str(variables[token]), True
    if default is not None:
        return default, True
    return '', False


def _validate_url(value: str, *, allow_http_localhost: bool, allowed_hosts: set[str] | None) -> str:
    parsed = urlparse(value.strip())
    scheme = (parsed.scheme or '').lower()
    host = (parsed.hostname or '').lower()
    if allowed_hosts is not None:
        from apps.email.link_hosts import canonical_host_or_none

        key = canonical_host_or_none(host)
        # DEBUG / local stack: http + non-default ports (Tailscale/LAN IP, localhost:8001).
        if (
            allow_http_localhost
            and scheme == 'http'
            and key
            and (host in {'localhost', '127.0.0.1'} or key in allowed_hosts)
        ):
            return value.strip()
        if scheme != 'https' or parsed.username or parsed.password or parsed.port is not None:
            raise SubstitutionError('variable_url_not_allowed', 'variables')
        if not key or key not in allowed_hosts:
            raise SubstitutionError('variable_url_not_allowed', 'variables')
        return value.strip()
    # Unrestricted URL tokens (for example system.assets_url from EMAIL_PUBLIC_URL).
    # In DEBUG, http is allowed for any host so LAN/Tailscale public URLs can render.
    if scheme == 'http' and allow_http_localhost:
        return value.strip()
    if scheme not in _ALLOWED_URL_SCHEMES:
        raise SubstitutionError('invalid_url_scheme', 'variables')
    return value.strip()


def _is_url_token(token: str, declared: set[str]) -> bool:
    return token in declared or (token.startswith('system.') and token.endswith('_url'))


def reject_unsafe_hrefs(
    source: str,
    variables: dict,
    *,
    url_tokens: dict[str, set[str] | None] | None = None,
    allow_http_localhost: bool = False,
    text_tokens_only: bool = False,
) -> None:
    """Every value placed in an ``href`` must use an allowed scheme.

    Declared URL tokens are checked by ``substitute``. A text token used as the
    link is checked here, in every lane. An empty result (a token with no value
    yet) is left for the render that has the value.

    ``text_tokens_only`` skips hrefs that contain only declared URL tokens, so a
    host allowlist failure stays a delivery failure instead of a request error.
    """
    declared = set(url_tokens or {})
    for match in _HREF_RE.finditer(source or ''):
        raw = match.group(1) if match.group(1) is not None else match.group(2) or ''
        if '{{' not in raw:
            continue
        if text_tokens_only and not any(not _is_url_token(token, declared) for token in find_tokens(raw)):
            continue
        rendered, _missing = substitute(
            raw,
            variables,
            html=True,
            url_tokens={token: None for token in declared} if text_tokens_only else url_tokens,
            allow_http_localhost=allow_http_localhost,
            _check_hrefs=False,
        )
        rendered = unescape(rendered).strip()
        if not rendered:
            continue
        _validate_url(rendered, allow_http_localhost=allow_http_localhost, allowed_hosts=None)


def substitute(
    source: str,
    variables: dict,
    *,
    html: bool,
    subject: bool = False,
    url_tokens: dict[str, set[str] | None] | None = None,
    allow_http_localhost: bool = False,
    _check_hrefs: bool = True,
) -> tuple[str, list[str]]:
    """
    Replace ``{{ token }}`` and ``{{ token|default:"x" }}``.

    Returns the rendered string and tokens that had neither a value nor a default.
    """
    url_tokens = url_tokens or {}
    if html and _check_hrefs:
        reject_unsafe_hrefs(
            source,
            variables,
            url_tokens=url_tokens,
            allow_http_localhost=allow_http_localhost,
        )
    missing: list[str] = []

    def replace(match: re.Match) -> str:
        token = match.group(1)
        default = match.group(2)
        if html and default is not None:
            default = unescape(default)
        value, present = _lookup(variables, token, default)
        if not present:
            missing.append(token)
            return ''
        if subject:
            value = value.replace('\r', '').replace('\n', '')
        if token in url_tokens or token.startswith('system.') and token.endswith('_url'):
            hosts = url_tokens.get(token)
            value = _validate_url(
                value,
                allow_http_localhost=allow_http_localhost,
                allowed_hosts=hosts,
            )
        if html:
            return escape(value, quote=True)
        return value

    rendered = (HTML_TOKEN_RE if html else TOKEN_RE).sub(replace, source or '')
    if subject:
        rendered = rendered.replace('\r', '').replace('\n', '')
    return rendered, missing
