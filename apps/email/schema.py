"""OpenAPI shapes for the email API. These serializers are documentation only."""

from __future__ import annotations

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter
from rest_framework import serializers
from shellui_django.mcp.fields import McpDestinationCharField, McpDestinationEmailField

from apps.authapi.mcp_fields import McpSecretCharField, McpSensitiveCharField, McpSensitiveJSONField
from apps.email.catalog import LANGUAGES, LANES, catalog_event_types, catalog_services, rule_event_types
from apps.email.models import EmailRule, Message, Suppression

COMPANY_QUERY = OpenApiParameter(
    name='company_id',
    type=OpenApiTypes.INT,
    location=OpenApiParameter.QUERY,
    required=False,
    description=(
        'Target company. Company owners omit this when the JWT already includes `company_id`. '
        'Shellui staff may set it to manage another company.'
    ),
)

MESSAGE_STATUS_QUERY = OpenApiParameter(
    'status',
    str,
    OpenApiParameter.QUERY,
    required=False,
    enum=list(Message.STATUSES),
    description='Message status to match.',
)

LANE_QUERY = OpenApiParameter(
    'lane',
    str,
    OpenApiParameter.QUERY,
    required=False,
    enum=list(LANES),
    description='Delivery lane: auth, transactional, or bulk.',
)

CATALOG_EVENT_QUERY = OpenApiParameter(
    'event_type',
    str,
    OpenApiParameter.QUERY,
    required=False,
    enum=list(catalog_event_types()),
    description='Catalog event id.',
)

TEMPLATE_EVENT_QUERY = OpenApiParameter(
    'event_type',
    str,
    OpenApiParameter.QUERY,
    required=False,
    enum=list(catalog_event_types()),
    description='Catalog event id. An unknown id returns event_unknown.',
)

SERVICE_QUERY = OpenApiParameter(
    'service',
    str,
    OpenApiParameter.QUERY,
    required=False,
    enum=list(catalog_services()),
    description='Catalog service that owns the event, such as hosting or email.',
)

STATS_FROM_QUERY = OpenApiParameter(
    'from',
    str,
    OpenApiParameter.QUERY,
    required=False,
    description='Start of the window, as an ISO date (YYYY-MM-DD).',
)

STATS_TO_QUERY = OpenApiParameter(
    'to',
    str,
    OpenApiParameter.QUERY,
    required=False,
    description='End of the window, inclusive, as an ISO date (YYYY-MM-DD).',
)

TEMPLATE_KEY_QUERY = OpenApiParameter(
    'template_key',
    str,
    OpenApiParameter.QUERY,
    required=False,
    description='Template key to match.',
)

MESSAGE_LIMIT_QUERY = OpenApiParameter(
    'limit',
    int,
    OpenApiParameter.QUERY,
    required=False,
    description='Maximum messages to return. Default 50, maximum 200.',
)


class ErrorSerializer(serializers.Serializer):
    error_code = serializers.CharField(
        help_text='Stable machine code (for example `validation_failed`, `not_found`, `forbidden`). Never a translated sentence.',
    )
    field_errors = serializers.DictField(
        child=serializers.ListField(child=serializers.CharField()),
        required=False,
        help_text='Optional map of field names to lists of stable error tokens (for example `required`, `invalid`).',
    )
    missing_variables = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        help_text='Template preview only: placeholder tokens that were not supplied.',
    )
    request_id = serializers.CharField(
        required=False,
        help_text='Echo of the `X-Request-ID` header when present.',
    )


class HealthSerializer(serializers.Serializer):
    status = serializers.CharField()
    version = serializers.CharField()


class RecipientSerializer(serializers.Serializer):
    email = serializers.EmailField()
    user_id = serializers.IntegerField(required=False)


class AcceptedMessageSerializer(serializers.Serializer):
    id = serializers.CharField()
    to = serializers.EmailField()
    status = serializers.CharField()
    lane = serializers.CharField()
    template_version = serializers.IntegerField(allow_null=True)
    language = serializers.CharField()
    expires_at = serializers.CharField(allow_null=True)


class SendRequestSerializer(serializers.Serializer):
    company_id = serializers.IntegerField()
    template_key = serializers.CharField()
    language = serializers.CharField(required=False)
    lane = serializers.CharField(required=False)
    ttl_seconds = serializers.IntegerField(required=False)
    idempotency_key = serializers.CharField(required=False, allow_blank=True)
    to = RecipientSerializer(many=True)
    variables = serializers.JSONField(required=False)


class SendResponseSerializer(serializers.Serializer):
    idempotent_replay = serializers.BooleanField()
    request_id = serializers.CharField(required=False)
    messages = AcceptedMessageSerializer(many=True)


class BatchItemSerializer(serializers.Serializer):
    to = RecipientSerializer()
    variables = serializers.JSONField(required=False)


class BatchRequestSerializer(serializers.Serializer):
    company_id = serializers.IntegerField()
    template_key = serializers.CharField()
    language = serializers.CharField(required=False)
    lane = serializers.CharField(required=False)
    ttl_seconds = serializers.IntegerField(required=False)
    idempotency_key = serializers.CharField(required=False, allow_blank=True)
    items = BatchItemSerializer(many=True)


class BatchAcceptedSerializer(serializers.Serializer):
    index = serializers.IntegerField()
    id = serializers.CharField()
    status = serializers.CharField()


class BatchRejectedSerializer(serializers.Serializer):
    index = serializers.IntegerField()
    error_code = serializers.CharField()


class BatchResponseSerializer(serializers.Serializer):
    idempotent_replay = serializers.BooleanField()
    request_id = serializers.CharField(required=False)
    accepted = BatchAcceptedSerializer(many=True)
    rejected = BatchRejectedSerializer(many=True)


class EventRecipientSerializer(serializers.Serializer):
    email = serializers.EmailField()
    user_id = serializers.IntegerField(required=False)


class EventRequestSerializer(serializers.Serializer):
    company_id = serializers.IntegerField()
    service = serializers.CharField(required=False)
    event_type = serializers.CharField()
    idempotency_key = serializers.CharField(required=False, allow_blank=True)
    payload = serializers.JSONField(required=False)
    recipients = EventRecipientSerializer(many=True, required=False)


class EventResponseSerializer(serializers.Serializer):
    idempotent_replay = serializers.BooleanField()
    rule_enabled = serializers.BooleanField()
    skipped_reason = serializers.CharField(required=False)
    request_id = serializers.CharField(required=False)
    messages = AcceptedMessageSerializer(many=True)


class MessageEventSerializer(serializers.Serializer):
    type = serializers.CharField()
    at = serializers.CharField()


class MessageDetailSerializer(serializers.Serializer):
    id = serializers.CharField()
    company_id = serializers.IntegerField()
    service = serializers.CharField()
    template_key = serializers.CharField()
    lane = serializers.CharField()
    status = serializers.CharField()
    provider = serializers.CharField(allow_blank=True)
    accepted_at = serializers.CharField()
    expires_at = serializers.CharField(allow_null=True)
    events = MessageEventSerializer(many=True)


class MessageListItemSerializer(serializers.Serializer):
    id = serializers.CharField()
    template_key = serializers.CharField()
    lane = serializers.CharField()
    status = serializers.CharField()
    to = McpSensitiveCharField()
    accepted_at = serializers.CharField()


class MessageListSerializer(serializers.Serializer):
    company_id = serializers.IntegerField()
    messages = MessageListItemSerializer(many=True)


class MessageCancelSerializer(serializers.Serializer):
    id = serializers.CharField()
    status = serializers.CharField()


class CatalogVariableSerializer(serializers.Serializer):
    token = serializers.CharField()
    type = serializers.CharField()
    required = serializers.BooleanField()
    description = serializers.CharField()
    example = serializers.JSONField(required=False)
    is_url = serializers.BooleanField()
    sensitive = serializers.BooleanField(required=False)
    allowed_hosts_setting = serializers.CharField(required=False)


class CatalogLanguageSerializer(serializers.Serializer):
    subject = serializers.CharField()
    preheader = serializers.CharField()


class CatalogEventSerializer(serializers.Serializer):
    service = serializers.CharField()
    event_type = serializers.CharField()
    template_key = serializers.CharField()
    label = serializers.CharField()
    lane_class = serializers.CharField()
    default_lane = serializers.CharField()
    default_enabled = serializers.BooleanField()
    category = serializers.CharField()
    default_ttl_seconds = serializers.IntegerField(allow_null=True)
    variables = CatalogVariableSerializer(many=True)
    link_token = serializers.CharField(allow_null=True)
    default_template = serializers.CharField()
    rules_allowed = serializers.BooleanField()
    suggested = serializers.DictField(child=CatalogLanguageSerializer())


class CatalogSerializer(serializers.Serializer):
    auth_link_hosts = serializers.ListField(child=serializers.CharField())
    events = CatalogEventSerializer(many=True)


class DeclaredVariableSerializer(serializers.Serializer):
    token = serializers.RegexField(r'^[a-z][a-z0-9_]{0,63}$')
    type = serializers.ChoiceField(choices=('string', 'number', 'url'), required=False, default='string')
    required = serializers.BooleanField(required=False, default=False)
    example = serializers.CharField(required=False, allow_blank=True, max_length=200)


class DeclaredCopySerializer(serializers.Serializer):
    subject = serializers.CharField(max_length=200)
    preheader = serializers.CharField(required=False, allow_blank=True, max_length=200)
    heading = serializers.CharField(max_length=200)
    paragraph = serializers.CharField(max_length=1000)
    button = serializers.CharField(required=False, allow_blank=True, max_length=60)


class DeclaredEventSerializer(serializers.Serializer):
    key = serializers.CharField(
        max_length=128, help_text="`<service>.<noun>.<verb>`, under the key's own service and template prefixes."
    )
    label = serializers.CharField(max_length=120, help_text='Name shown to editors.')
    description = serializers.CharField(required=False, allow_blank=True, max_length=300)
    variables = DeclaredVariableSerializer(many=True, required=False)
    image_token = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text='A declared `url` variable shown as an image above the heading, such as a logo.',
    )
    languages = serializers.DictField(
        child=DeclaredCopySerializer(),
        help_text='Suggested email per language (`en` required, `fr` optional): a heading, one paragraph, '
        'and a button to the first required `url` variable.',
    )


class DeclaredCatalogRequestSerializer(serializers.Serializer):
    events = DeclaredEventSerializer(many=True, help_text='Up to 50 events. Each key is added or replaced.')


class DeclaredCatalogResponseSerializer(serializers.Serializer):
    service = serializers.CharField()
    events = serializers.ListField(child=serializers.CharField())


class LibrarySetSerializer(serializers.Serializer):
    key = serializers.CharField()
    name = serializers.CharField()


class LibrarySummarySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    key = serializers.CharField()
    set = serializers.CharField(allow_blank=True)
    name = serializers.CharField()
    built_in = serializers.BooleanField()
    company_id = serializers.IntegerField(allow_null=True)
    subject = serializers.CharField(allow_blank=True)
    preheader = serializers.CharField(allow_blank=True)
    updated_at = serializers.CharField(allow_null=True)
    html = serializers.CharField(allow_blank=True)


class LibraryListSerializer(serializers.Serializer):
    sets = LibrarySetSerializer(many=True)
    templates = LibrarySummarySerializer(many=True)


class LibraryVariableSerializer(serializers.Serializer):
    token = serializers.CharField()
    type = serializers.CharField()
    required = serializers.BooleanField()
    example = serializers.CharField()
    is_url = serializers.BooleanField()


THEME_HELP = (
    'Colors that repaint a library design: {name, label, colors: {role: "#rrggbb"}}. '
    'Roles: background, foreground, card, muted, muted_foreground, primary, primary_foreground, border. '
    '{} keeps the design\'s own colors.'
)


class LibraryDetailSerializer(LibrarySummarySerializer):
    document = serializers.JSONField()
    theme = serializers.JSONField(help_text=THEME_HELP + ' Copies made from this template start with it.')
    text = serializers.CharField(allow_blank=True)
    head = serializers.CharField(allow_blank=True)
    variables = LibraryVariableSerializer(many=True)


class LibraryWriteSerializer(serializers.Serializer):
    name = serializers.CharField(required=False)
    source_id = serializers.IntegerField(required=False, help_text='Library template to duplicate. Create only.')
    subject = serializers.CharField(required=False, allow_blank=True)
    preheader = serializers.CharField(required=False, allow_blank=True)
    document = serializers.JSONField(required=False)
    theme = serializers.JSONField(required=False, help_text=THEME_HELP + ' A duplicate keeps its source\'s when omitted.')


class TemplateSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    template_key = serializers.CharField()
    name = serializers.CharField(allow_blank=True)
    event_type = serializers.CharField(allow_blank=True)
    kind = serializers.ChoiceField(choices=['event', 'broadcast'], help_text='broadcast: the content of a broadcast.')
    language = serializers.CharField()
    company_id = serializers.IntegerField()
    active_version = serializers.IntegerField(allow_null=True)
    source_key = serializers.CharField(allow_blank=True)
    set = serializers.CharField(allow_blank=True)
    head = serializers.CharField(allow_blank=True)


class TemplateListSerializer(serializers.Serializer):
    templates = TemplateSummarySerializer(many=True)


class TemplateVersionSerializer(serializers.Serializer):
    number = serializers.IntegerField()
    state = serializers.CharField()
    subject = serializers.CharField()
    preheader = serializers.CharField(allow_blank=True)
    document = serializers.JSONField()
    translations = serializers.JSONField(
        help_text='Other languages: {lang: {subject, preheader, blocks: {textId: {content, source}}}}. Same layout as document.',
    )
    theme = serializers.JSONField(help_text=THEME_HELP)
    published_at = serializers.CharField(allow_null=True)


class TemplateVersionListSerializer(serializers.Serializer):
    versions = TemplateVersionSerializer(many=True)


class TemplateVersionCreateRequestSerializer(serializers.Serializer):
    subject = serializers.CharField(required=False)
    preheader = serializers.CharField(required=False, allow_blank=True)
    document = serializers.JSONField(required=False)
    translations = serializers.JSONField(
        required=False,
        help_text='Other languages of the copy. Kept from the latest version when omitted; a start over keeps their subjects only.',
    )
    theme = serializers.JSONField(
        required=False,
        help_text=THEME_HELP + ' Kept from the latest version when omitted. A start over takes the library template\'s, if it has one.',
    )
    library_id = serializers.IntegerField(
        required=False,
        help_text='Start over from this library template. Subject and preheader stay unless sent.',
    )


class TemplateVersionCreateResponseSerializer(serializers.Serializer):
    number = serializers.IntegerField()
    state = serializers.CharField()


class TemplatePublishResponseSerializer(serializers.Serializer):
    number = serializers.IntegerField()
    state = serializers.CharField()
    checksum = serializers.CharField()


class TemplateTestSendRequestSerializer(serializers.Serializer):
    to = McpDestinationEmailField(required=False)
    subject = serializers.CharField(required=False)
    preheader = serializers.CharField(required=False, allow_blank=True)
    document = serializers.JSONField(required=False)
    theme = serializers.JSONField(required=False, help_text=THEME_HELP + ' Used with document.')


class TemplateRenderPreviewRequestSerializer(serializers.Serializer):
    number = serializers.IntegerField(
        required=False,
        help_text='Version number. Default: newest draft, else the active published version.',
    )
    subject = serializers.CharField(required=False)
    preheader = serializers.CharField(required=False, allow_blank=True)
    document = serializers.JSONField(
        required=False,
        help_text='Unsaved editor JSON. When sent, `subject` is required unless the version supplies it.',
    )
    theme = serializers.JSONField(required=False, help_text=THEME_HELP + ' Used with `document`.')
    variables = serializers.JSONField(
        required=False,
        help_text='Placeholder map for `{{ token }}` values. Omitted keys use catalog examples where available.',
    )


class TemplateRenderPreviewResponseSerializer(serializers.Serializer):
    subject = serializers.CharField()
    html = serializers.CharField()
    text = serializers.CharField()
    missing_variables = serializers.ListField(child=serializers.CharField())


class TestSendResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    provider = serializers.CharField()
    provider_message_id = serializers.CharField(allow_blank=True, required=False)


class EmailRuleContentSerializer(serializers.Serializer):
    library_id = serializers.IntegerField(
        required=False,
        help_text='Library template the event copy starts from. A declared event may omit it to start from its suggested email.',
    )
    theme = serializers.JSONField(
        required=False,
        help_text=THEME_HELP + ' Used when the library template has none.',
    )


class EmailRuleSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    service = serializers.CharField()
    event_type = serializers.CharField()
    enabled = serializers.BooleanField()
    recipient_mode = serializers.CharField()
    static_recipients = serializers.ListField(child=serializers.CharField())
    language = serializers.CharField(allow_blank=True)
    template_id = serializers.IntegerField()
    built_in = serializers.BooleanField()
    newsletter_id = serializers.IntegerField(allow_null=True)
    created_at = serializers.CharField()
    updated_at = serializers.CharField()


class EmailRuleListSerializer(serializers.Serializer):
    company_id = serializers.IntegerField()
    rules = EmailRuleSerializer(many=True)


class EmailRuleWriteSerializer(serializers.Serializer):
    service = serializers.ChoiceField(
        choices=catalog_services(),
        required=False,
        help_text='Owner service for event_type. Omit to use the catalog service. A mismatch returns event_unknown.',
    )
    event_type = serializers.ChoiceField(
        choices=rule_event_types(),
        help_text='Catalog event id. Auth-lane events are rejected.',
    )
    enabled = serializers.BooleanField(required=False)
    recipient_mode = serializers.ChoiceField(
        choices=EmailRule.MODES,
        required=False,
        help_text='hints uses addresses on the event. static uses static_recipients.',
    )
    static_recipients = serializers.ListField(child=McpDestinationCharField(), required=False)
    language = serializers.ChoiceField(
        choices=LANGUAGES,
        required=False,
        help_text='en or fr. Omit to use the catalog default.',
    )
    newsletter_id = serializers.IntegerField(
        required=False, allow_null=True, help_text='`email.newsletter.*` rules only: one newsletter list, or null for every list.'
    )
    content = EmailRuleContentSerializer(help_text='Template the rule sends. `library_id` is required except on a declared event.')


class EmailRulePatchSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(required=False)
    recipient_mode = serializers.ChoiceField(
        choices=EmailRule.MODES,
        required=False,
        help_text='hints uses addresses on the event. static uses static_recipients.',
    )
    static_recipients = serializers.ListField(child=McpDestinationCharField(), required=False)
    language = serializers.ChoiceField(
        choices=LANGUAGES,
        required=False,
        help_text='en or fr. Omit to leave the saved language.',
    )
    newsletter_id = serializers.IntegerField(
        required=False, allow_null=True, help_text='`email.newsletter.*` rules only: one newsletter list, or null for every list.'
    )


class ProviderCredentialsSerializer(serializers.Serializer):
    api_key = McpSecretCharField(required=False)
    host = McpDestinationCharField(required=False)
    port = serializers.IntegerField(required=False)
    username = serializers.CharField(required=False, allow_blank=True)
    password = McpSecretCharField(required=False)
    use_tls = serializers.BooleanField(required=False)
    use_ssl = serializers.BooleanField(required=False)
    access_key_id = serializers.CharField(required=False, help_text='Amazon SES access key id.')
    secret_access_key = McpSecretCharField(required=False, help_text='Amazon SES secret access key. Write-only.')
    region = serializers.CharField(required=False, help_text='Amazon SES region. Defaults to eu-central-2.')
    configuration_set = serializers.CharField(required=False, allow_blank=True, help_text='Optional Amazon SES configuration set.')


class ProviderSerializer(serializers.Serializer):
    company_id = serializers.IntegerField()
    configured = serializers.BooleanField()
    provider = serializers.CharField(allow_null=True)
    from_email = serializers.CharField()
    from_name = serializers.CharField(allow_blank=True)
    sending_domain = serializers.CharField(allow_blank=True)
    bulk_from_email = serializers.CharField(allow_blank=True)
    credentials_hint = McpSensitiveCharField(allow_blank=True)
    webhook_configured = serializers.BooleanField()
    webhook_hint = McpSensitiveCharField(allow_blank=True)
    fallback_provider = serializers.CharField()
    fallback_configured = serializers.BooleanField()
    smtp_allowed = serializers.BooleanField()
    auth_link_hosts = serializers.ListField(child=serializers.CharField())


class AuthLinkHostsSerializer(serializers.Serializer):
    company_id = serializers.IntegerField()
    hosts = serializers.ListField(child=serializers.CharField())
    application_hosts = serializers.ListField(child=serializers.CharField())
    platform_hosts = serializers.ListField(child=serializers.CharField())
    auth_link_hosts = serializers.ListField(child=serializers.CharField())


class AuthLinkHostsWriteSerializer(serializers.Serializer):
    hosts = serializers.ListField(child=McpDestinationCharField(), allow_empty=True)


class ProviderWriteSerializer(serializers.Serializer):
    provider = serializers.ChoiceField(
        choices=['resend', 'ses', 'smtp'],
        help_text='Sending provider: resend, ses, or smtp.',
    )
    from_email = McpDestinationEmailField()
    from_name = serializers.CharField(required=False, allow_blank=True)
    sending_domain = McpDestinationCharField(required=False, allow_blank=True)
    bulk_from_email = McpDestinationCharField(required=False, allow_blank=True)
    credentials = ProviderCredentialsSerializer(required=False)
    webhook_secret = McpSecretCharField(required=False, allow_blank=True)


class ProviderTestSendRequestSerializer(serializers.Serializer):
    to = McpDestinationEmailField(required=False)


class CountSerializer(serializers.Serializer):
    sent = serializers.IntegerField()
    delivered = serializers.IntegerField()
    bounced = serializers.IntegerField()
    complained = serializers.IntegerField()
    expired = serializers.IntegerField()
    failed = serializers.IntegerField()
    queued = serializers.IntegerField()
    suppressed = serializers.IntegerField()
    cancelled = serializers.IntegerField()


class SkippedSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    no_recipients = serializers.IntegerField()
    rule_disabled = serializers.IntegerField()
    no_rule = serializers.IntegerField()


class StatsDaySerializer(CountSerializer):
    day = serializers.CharField()


class StatsSerializer(serializers.Serializer):
    company_id = serializers.IntegerField()
    to = serializers.CharField()
    totals = CountSerializer()
    skipped = SkippedSerializer()
    by_lane = serializers.DictField(child=CountSerializer())
    by_event = serializers.DictField(child=CountSerializer())
    by_day = StatsDaySerializer(many=True)


StatsSerializer._declared_fields['from'] = serializers.CharField()


class SuppressionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    email_masked = serializers.CharField()
    reason = serializers.CharField()
    lanes = serializers.ListField(child=serializers.CharField())
    expires_at = serializers.CharField(allow_null=True)


class SuppressionListSerializer(serializers.Serializer):
    suppressions = SuppressionSerializer(many=True)


class SuppressionCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()
    reason = serializers.ChoiceField(
        choices=Suppression.REASONS,
        required=False,
        help_text='Why the address is blocked. Default manual.',
    )
    lanes = serializers.ListField(
        child=serializers.ChoiceField(choices=LANES, help_text='One delivery lane: auth, transactional, or bulk.'),
        required=False,
        help_text='Lanes to block. Omit or send an empty list to block every lane.',
    )


class SuppressionCreatedSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    email_masked = serializers.CharField()
    reason = serializers.CharField()


class LaneStateSerializer(serializers.Serializer):
    lane = serializers.CharField()
    paused = serializers.BooleanField()


class PrivacyEraseRequestSerializer(serializers.Serializer):
    company_id = serializers.IntegerField()
    email = serializers.EmailField()


class PrivacyEraseResponseSerializer(serializers.Serializer):
    deleted_messages = serializers.IntegerField()
    email_masked = serializers.CharField()


class WebhookAckSerializer(serializers.Serializer):
    status = serializers.CharField()


class WebhookEventSerializer(serializers.Serializer):
    type = serializers.CharField(required=False)
    data = serializers.JSONField(required=False)


class ServiceClientSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    service = serializers.CharField()
    name = serializers.CharField()
    key_prefix = serializers.CharField()
    allowed_lanes = serializers.ListField(child=serializers.CharField())
    allowed_template_prefixes = serializers.ListField(child=serializers.CharField())
    allowed_company_ids = serializers.ListField(
        child=serializers.IntegerField(),
        allow_null=True,
        help_text='Company ids this key may address. null allows every company. An empty list allows none.',
    )
    active = serializers.BooleanField()
    last_used_at = serializers.CharField(allow_null=True)


class ServiceClientListSerializer(serializers.Serializer):
    clients = ServiceClientSerializer(many=True)


class ServiceClientCreateSerializer(serializers.Serializer):
    service = serializers.CharField()
    name = serializers.CharField(required=False)
    allowed_lanes = serializers.ListField(child=serializers.CharField(), required=False)
    allowed_template_prefixes = serializers.ListField(child=serializers.CharField(), required=False)
    allowed_company_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        help_text=(
            'Company ids this key may address. Omit the field to allow every company. '
            'An empty list allows none.'
        ),
    )


class ServiceClientCreatedSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    service = serializers.CharField()
    key = McpSecretCharField()
    key_prefix = serializers.CharField()


class BroadcastAudienceSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(
        choices=['filter', 'pick', 'newsletter'],
        help_text='filter: members matching every filter. pick: chosen users and addresses. newsletter: confirmed subscribers of list_id.',
    )
    list_id = serializers.IntegerField(required=False, help_text='Newsletter list, for mode newsletter.')
    group_ids = serializers.ListField(child=serializers.IntegerField(), required=False)
    roles = serializers.ListField(
        child=serializers.ChoiceField(
            choices=['owner', 'staff', 'member'],
            help_text='Company role: owner, staff, or member.',
        ),
        required=False,
        help_text='Company roles to match.',
    )
    access = serializers.ChoiceField(
        choices=['enabled', 'disabled', 'any'],
        required=False,
        help_text='Account access to match: enabled, disabled, or any.',
    )
    joined_after = serializers.CharField(required=False, allow_blank=True, help_text='ISO date.')
    joined_before = serializers.CharField(required=False, allow_blank=True, help_text='ISO date, inclusive.')
    seen_after = serializers.CharField(required=False, allow_blank=True, help_text='ISO date.')
    seen_before = serializers.CharField(required=False, allow_blank=True, help_text='ISO date, inclusive. Never-seen users match.')
    user_ids = serializers.ListField(child=serializers.IntegerField(), required=False)
    emails = serializers.ListField(child=McpDestinationCharField(), required=False, help_text='Addresses outside the directory. They get the main language.')


class BroadcastCountsSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    pending = serializers.IntegerField()
    skipped_unsubscribed = serializers.IntegerField()
    skipped_suppressed = serializers.IntegerField()
    queued = serializers.IntegerField()
    sent = serializers.IntegerField()
    delivered = serializers.IntegerField()
    bounced = serializers.IntegerField()
    complained = serializers.IntegerField()
    failed = serializers.IntegerField()


class BroadcastSenderSerializer(serializers.Serializer):
    from_email = serializers.CharField(allow_blank=True)
    from_name = serializers.CharField(allow_blank=True)
    delivery = serializers.CharField(allow_blank=True, help_text='resend or bulk_lane. Empty when there is no bulk sender.')
    error_code = serializers.CharField(allow_blank=True)


class BroadcastSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    state = serializers.ChoiceField(choices=['draft', 'queued', 'preparing', 'sending', 'sent', 'failed'])
    delivery = serializers.CharField(allow_blank=True)
    from_email = serializers.CharField(allow_blank=True)
    template_id = serializers.IntegerField()
    template_version = serializers.IntegerField(allow_null=True)
    language = serializers.CharField()
    audience = BroadcastAudienceSerializer()
    counts = BroadcastCountsSerializer(allow_null=True)
    last_error_code = serializers.CharField(allow_blank=True)
    created_at = serializers.CharField()
    updated_at = serializers.CharField()
    sent_at = serializers.CharField(allow_null=True)
    sender = BroadcastSenderSerializer(required=False)


class BroadcastListSerializer(serializers.Serializer):
    broadcasts = BroadcastSerializer(many=True)


class BroadcastCreateSerializer(serializers.Serializer):
    name = serializers.CharField()
    source_key = serializers.CharField(help_text='Library template to start from.')
    language = serializers.ChoiceField(
        choices=LANGUAGES,
        required=False,
        help_text='Main language of the content, en or fr. Default en.',
    )
    audience = BroadcastAudienceSerializer(required=False)


class BroadcastPatchSerializer(serializers.Serializer):
    name = serializers.CharField(required=False)
    audience = BroadcastAudienceSerializer(required=False)


class BroadcastPreviewRequestSerializer(serializers.Serializer):
    audience = BroadcastAudienceSerializer(required=False, help_text='Defaults to the saved audience.')


class BroadcastPreviewSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    sendable = serializers.IntegerField()
    unsubscribed = serializers.IntegerField()
    suppressed = serializers.IntegerField()
    languages = serializers.DictField(child=serializers.IntegerField(), help_text='Recipients per send language.')
    samples = serializers.ListField(child=serializers.CharField(), help_text='A few masked addresses.')


class NewsletterCountsSerializer(serializers.Serializer):
    pending = serializers.IntegerField()
    confirmed = serializers.IntegerField()
    unsubscribed = serializers.IntegerField()


class NewsletterSenderSerializer(serializers.Serializer):
    from_email = serializers.CharField(allow_blank=True, help_text='From address of the confirmation email.')
    error_code = serializers.CharField(allow_blank=True, help_text='Why confirmation emails cannot be sent. Empty when they can.')


class NewsletterSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    description = serializers.CharField(allow_blank=True)
    public_key = serializers.CharField(help_text='Public key used in the sign-up URL. Not a secret.')
    default_language = serializers.CharField()
    allowed_origins = serializers.ListField(
        child=serializers.CharField(), help_text='Websites allowed to post the form. Empty means any.'
    )
    confirmed_redirect_url = serializers.CharField(allow_blank=True)
    turnstile_site_key = serializers.CharField(allow_blank=True)
    turnstile_configured = serializers.BooleanField()
    confirmation_template_id = serializers.IntegerField()
    subscribe_url = serializers.CharField()
    counts = NewsletterCountsSerializer()
    created_at = serializers.CharField()
    updated_at = serializers.CharField()
    sender = NewsletterSenderSerializer(required=False)


class NewsletterListSerializer(serializers.Serializer):
    newsletters = NewsletterSerializer(many=True)


class NewsletterWriteSerializer(serializers.Serializer):
    name = serializers.CharField(required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    default_language = serializers.ChoiceField(
        choices=LANGUAGES,
        required=False,
        help_text='en or fr. Default en.',
    )
    allowed_origins = serializers.ListField(child=McpDestinationCharField(), required=False)
    confirmed_redirect_url = McpDestinationCharField(required=False, allow_blank=True)
    turnstile_site_key = serializers.CharField(required=False, allow_blank=True)
    turnstile_secret = McpSecretCharField(
        required=False,
        allow_blank=True,
        help_text='Write only. Empty clears it.',
    )


class NewsletterCreateSerializer(serializers.Serializer):
    """Create requires ``name``. Updates use ``NewsletterWriteSerializer``, where it stays optional."""

    name = serializers.CharField()
    description = serializers.CharField(required=False, allow_blank=True)
    default_language = serializers.ChoiceField(
        choices=LANGUAGES,
        required=False,
        help_text='en or fr. Default en.',
    )
    allowed_origins = serializers.ListField(child=McpDestinationCharField(), required=False)
    confirmed_redirect_url = McpDestinationCharField(required=False, allow_blank=True)
    turnstile_site_key = serializers.CharField(required=False, allow_blank=True)
    turnstile_secret = McpSecretCharField(
        required=False,
        allow_blank=True,
        help_text='Write only. Empty clears it.',
    )


class NewsletterSubscriberSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    email = McpSensitiveCharField(help_text='Masked once the address is cleared after unsubscribing.')
    first_name = serializers.CharField(allow_blank=True)
    metadata = serializers.DictField(child=serializers.CharField(allow_blank=True), help_text='Extra details sent with the sign-up. Untrusted text.')
    language = serializers.CharField()
    status = serializers.ChoiceField(choices=['pending', 'confirmed', 'unsubscribed'])
    source = serializers.ChoiceField(choices=['form', 'admin', 'import'])
    created_at = serializers.CharField()
    confirmed_at = serializers.CharField(allow_null=True)
    unsubscribed_at = serializers.CharField(allow_null=True)


class NewsletterSubscriberPageSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    page = serializers.IntegerField()
    page_size = serializers.IntegerField()
    results = NewsletterSubscriberSerializer(many=True)


class NewsletterSubscriberCreateSerializer(serializers.Serializer):
    email = McpDestinationEmailField()
    first_name = serializers.CharField(required=False, allow_blank=True)
    language = serializers.ChoiceField(
        choices=LANGUAGES,
        required=False,
        help_text='en or fr. Omit to use the list default.',
    )
    mode = serializers.ChoiceField(
        choices=['confirm', 'consented'],
        required=False,
        help_text='confirm (default) sends the confirmation email. consented adds the address as confirmed.',
    )


class NewsletterSubscriberAddedSerializer(serializers.Serializer):
    outcome = serializers.ChoiceField(choices=['sent', 'existing', 'throttled', 'suppressed', 'added'])
    subscriber = NewsletterSubscriberSerializer()


class NewsletterImportRequestSerializer(serializers.Serializer):
    csv = serializers.CharField(help_text='CSV text with an email column, and optional first_name and language.')
    mode = serializers.ChoiceField(
        choices=['confirm', 'consented'],
        required=False,
        help_text='confirm (default) emails each new address. consented marks them confirmed without mail.',
    )


class NewsletterImportSerializer(serializers.Serializer):
    added = serializers.IntegerField()
    existing = serializers.IntegerField()
    invalid = serializers.IntegerField()
    skipped_unsubscribed = serializers.IntegerField()
    skipped_suppressed = serializers.IntegerField()


class NewsletterSubscribeRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()
    language = serializers.CharField(required=False, allow_blank=True)
    first_name = serializers.CharField(required=False, allow_blank=True)
    metadata = serializers.DictField(
        child=serializers.CharField(allow_blank=True, max_length=2000),
        required=False,
        help_text='Optional flat map of extra details. Keys match ^[a-z][a-z0-9_]{0,31}$, at most 10 keys, 8 KB in total.',
    )
    website = serializers.CharField(required=False, allow_blank=True, help_text='Honeypot. Leave empty.')
    turnstile_token = serializers.CharField(required=False, allow_blank=True)


class NewsletterSubscribeResponseSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=['pending'])
