# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/)
and this project adheres to [Semantic Versioning](https://semver.org/).

<!---
## [x.y.z] - yyyy-mm-dd

### ✨ Feature - for new features
### 🛠 Improvements - for general improvements
### 🚨 Changed - for changes in existing functionality
### ⚠️ Deprecated - for soon-to-be removed features
### 📚 Documentation - for documentation update
### 🗑 Removed - for removed features
### 🐛 Bug Fixes - for any bug fixes
### 🔒 Security - in case of vulnerabilities
### 🏗 Chore - for tidying code

See for sample https://raw.githubusercontent.com/favoloso/conventional-changelog-emoji/master/CHANGELOG.md
-->

## [Unreleased]

### 🐛 Bug Fixes

- With `DEBUG=true`, `/api/v1/send`, `/api/v1/send/batch` and `/api/v1/events` accept a `localhost` address, so the dev stack can send a sign-in link to its seeded `dev@localhost` account. Production still refuses it.

### 🔒 Security

- The npm override pins `ws` 8.23.4, which fixes four denial of service issues (GHSA-rx28-c24h-x234, GHSA-w7p6-25gg-jppr, GHSA-8862-65x6-997w, GHSA-25qv-j4h4-x525).

## [0.14.0] - 2026-12-29

### 🔒 Security

- Public newsletter sign-ups can be paused with `EMAIL_NEWSLETTER_PUBLIC_SUBSCRIBE_ENABLED=false`. `POST /api/v1/public/newsletters/{public_key}/subscribe` then returns `503 newsletter_subscriptions_paused` and does not create a subscriber, queue a message, or call the provider. A pending address asking for another confirmation email is refused the same way. Confirmation and unsubscribe links keep working.
- Django 6.1.4 fixes CVE-2026-124827, CVE-2026-132092, CVE-2026-115868, CVE-2026-125673, CVE-2026-119642, CVE-2026-127929, and CVE-2026-132809. `shellui-django` 0.10.3 still pins Django 6.1.3, so this service overrides that pin until the library release catches up.
- npm overrides pin `parse5` 8.1.1, `hast-util-from-html` 2.1.0, and `domutils` 4.1.2 so `npm audit --omit=dev` is clean.
- Public newsletter sign-up caps confirmation emails per UTC day: `EMAIL_NEWSLETTER_LIST_PER_DAY` (default 50) per list and `EMAIL_NEWSLETTER_GLOBAL_PER_DAY` (default 200) across every list. Over either cap the form returns `429 rate_limited` and does not create a subscriber, queue a message, or call the provider. A limit of `0` means no cap.
- Public newsletter sign-up also caps each IP at `EMAIL_NEWSLETTER_IP_PER_DAY` (default 10) per UTC day, in addition to the hourly cap. `0` means no cap.
- When a list has `allowed_origins`, a public sign-up with no `Origin` header returns `403 origin_required`. Lists with an empty `allowed_origins` still accept a request without `Origin`.
- A public sign-up for an address that is already pending on that list no longer sends another confirmation email. The answer stays `202 {"status": "pending"}`.
- Public newsletter sign-up counts the per-list hourly cap and the daily confirmation budgets only after Turnstile succeeds. A request that fails Turnstile still counts toward the per-IP caps, and it does not use the shared list budget.

## [0.13.1] - 2026-12-11

### 🔒 Security

- A scoped service key can send at most `EMAIL_SERVICE_TEST_SEND_DAILY_LIMIT` template tests per UTC day (default 50). The next `POST /api/v1/templates/{id}/send-test` returns `429 rate_limited`. The log stores a masked recipient (`j***@example.com`), the service client id, and the template id.
- A service key can read or change a rule only when the stored `service` and the catalog event `owner_service` are both that key's service. A stale `service` value leaves that other event closed.
- Tests confirm a key scoped to one company cannot read, edit, or test-send a template that belongs to another company (`403 company_not_allowed`).

## [0.13.0] - 2026-12-10

### ✨ Feature

- **Rules managed by a service:** A service key with an explicit company list can now list, create, change and delete the email rules of the events it declared, and edit, publish and test their copies. It also reads the design library and the allowed link hosts. It never reaches another service's rules or copies (`404`), and a key that allows every company gets `403 company_not_allowed`. `send-test` from a key needs `to`. saas-service uses this to serve the Shellui dashboard email editor. See [Email rules](docs/rules.md#rules-managed-by-a-service).

### 🛠 Improvements

- `GET /api/v1/service-clients` (staff only) now returns `allowed_company_ids` for each key, so staff can check a key's company scope without opening Django admin. `null` means every company, a list means those companies, and an empty list means none. The list still never returns the key or its hash.

### 🔒 Security

- `create_service_key` needs an explicit company scope. Pass `--allowed-company <id>` (repeatable) to limit the key to those companies, or `--all-companies` to allow every company. Without either flag, the command refuses to create a key and prints how to choose. With `--all-companies`, it warns on stderr that the key covers every company, and the key stays the last line on stdout. Keys created before this change keep their scope.

## [0.12.0] - 2026-12-10

### ✨ Feature

- A service with its own service key declares its events with `PUT /api/v1/catalog/declared`, so email-service keeps no list of that service's events. Each event names its key (under the service's own name and the key's template prefixes), a label, its variables, and a suggested email per language (`en` required, `fr` optional): subject, preheader, heading, one paragraph, and a button to the first required `url` variable, with an optional image (`image_token`, such as a logo) above the heading. Declared events are always on the transactional lane. They appear in `GET /api/v1/catalog`, take email rules and company copies, and send with `POST /api/v1/send` or `POST /api/v1/events` like a built-in event. Built-in services (identity, storage, hosting, email) cannot declare events.
- A send with no company copy for a declared event uses its suggested email. A rule on a declared event may omit `content.library_id`, and its copy then starts from that suggested email instead of a library design.
- An email copy may use one of its event's `url` variables as an image source (`{{ project_logo_url }}`). The send still refuses a value that is not `https`.

## [0.11.5] - 2026-12-06

### 🐛 Bug Fixes

- The Docker image installs `libatomic1`, which the Node binary copied into the Python image needs. Without it `renderer/compose.mjs` exited with code 127, so a `POST /api/v1/send` for a company with no published copy of an auth event answered `400 validation_failed` (`document: render_failed`). The build now runs `node --version` so a missing library fails the build.
- A renderer process that cannot start (exit 126 or 127) answers `503 renderer_unavailable`, not `400 validation_failed`. The exit code and the first 300 characters of stderr are logged.

### 🛠 Improvements

- Every refused API call records `shellui.error_code` (and `shellui.error_fields`, field names only) on its span and logs `api_refused`.

## [0.11.4] - 2026-12-04

### 🔒 Security

- Privacy erase honors a service key's company scope.
- The sign-up rate limit ignores a forwarding header unless the peer is on an explicit proxy list.
- Substituted link targets must use an allowed scheme before a message is queued.
- API docs send `X-Frame-Options: DENY`.
- `shellui-django` 0.10.3: admin SSO logs out the Shellui admin session in the browser when identity returns `access_denied` or the code exchange returns `invalid_grant`. `POST /admin/sso/backchannel/` deletes the recorded admin sessions for every verified logout token and leaves the user row unchanged, unless the reason is `staff_revoked`, which also sets `is_active`, `is_staff`, and `is_superuser` to false. Turning the row back on does not revive a deleted session. A person turned off that way stays inactive until a local operator sets `is_active` to true. That person then signs in again. Run `migrate`: `0002_adminssosession` adds `shellui_admin_sso_adminssosession`.

## [0.11.3] - 2026-12-02

### 🛠 Improvements

- `shellui-django` 0.10.2: the admin **Connect with Shellui** button shows the official Shellui S mark to the left of the label, in the light and dark Django admin themes. No migration.

## [0.11.2] - 2026-12-01

### 🛠 Improvements

- `shellui-django` 0.10.1: the Django admin sign-in checks `azp` against the client ID whenever the `id_token` carries it, also with a single string `aud`. No migration.

## [0.11.1] - 2026-11-30

### 🐛 Bug Fixes

- Celery Beat used the default PersistentScheduler, which writes a shelve/dbm file under `/tmp`. On Python 3.14 that file is `dbm.sqlite3`, and Beat can crash with `locking protocol` while the worker stays up, so the container stayed healthy after scheduled jobs had stopped. Beat now uses the in-memory scheduler (`celery.beat.Scheduler`) and runs as its own supervised process. If Beat exits, the entrypoint stops the other processes and the container exits, so Coolify restarts it. A restart starts a fresh schedule from the job definitions: last-run times are not kept, so a job whose tick fell during downtime waits until the next interval instead of running twice. If a child ignores SIGTERM, the entrypoint SIGKILLs it after 30 seconds so `docker stop` does not hang. In worker mode the entrypoint writes a marker file so the image healthcheck can pass without an HTTP server (modelled on identity-service 0.13.4). Local compose sets `stop_grace_period: 45s` on the service containers so `docker compose stop` outlasts the 30-second entrypoint grace.

## [0.11.0] - 2026-11-30

### ✨ Feature

- Django admin offers **Connect with Shellui**: staff sign in with their Shellui identity account, password and authenticator code, and the username and password form stays below for `createsuperuser` accounts. Off until `ADMIN_SSO_CLIENT_ID` and `ADMIN_SSO_CLIENT_SECRET` are set, see [Configuration](docs/configuration.md). New table `shellui_admin_sso_adminssolink` (additive migration). Needs `shellui-django` 0.10.0.

## [0.10.0] - 2026-11-28

### 🚨 Changed

- Request fields that name a destination are marked `x-mcp-destination` in the OpenAPI schema and the MCP tool schemas: `to`, `static_recipients`, `audience.emails`, subscriber `email`, `from_email`, `bulk_from_email`, `sending_domain`, `credentials.host`, `hosts`, `allowed_origins`, `confirmed_redirect_url` and the action rule `url`. The gateway reads the marker to show those values first and in full on the approval prompt. No request or response changes. Needs `shellui-django` 0.9.0.
- The contract test fails when a new write-tool argument named like a destination (`*url`, `*uri`, `*host`, `*email`, `*domain`, `*origin`, `redirect*`, `callback*`) is neither marked `x-mcp-destination` nor on a short allow-list, and the tools now declare `destinations_declared` so the approval prompt does not warn about them. No request or response changes. The suppression `email` is allow-listed: it is the address to stop sending to.
- `shellui-django` 0.9.0 with Django 6.1.3, Django REST framework 3.18.3 and drf-spectacular 0.30.0. The shellui-django pins are exact, so these move together.
- gunicorn 27.0.1. A request whose `Transfer-Encoding` does not end with `chunked` (for example `identity` alone) now gets HTTP 400. No gunicorn setting changed.
- Django 6.1 requires PostgreSQL 15 or newer, and drops 14. Check the database of any deployment before upgrading.
- drf-spectacular 0.30 describes blank URL and slug fields as `oneOf` (the field's format or an empty string) in the OpenAPI schema. Generated clients and the published schema see that change. The API itself does not change.

### 🔒 Security

- Django 6.1.3 includes the Django security releases of October and November 2026, among them a fix for memory use when parsing large multipart uploads.

### 🏗 Chore

- Node.js 26, the current LTS, for the image build stage and CI.
- GitHub Actions: actions/checkout v7, actions/setup-node v7, astral-sh/setup-uv v10.4.0, docker/build-push-action v7, docker/login-action v4, docker/metadata-action v6, docker/setup-buildx-action v4, docker/setup-qemu-action v4, peter-evans/dockerhub-description v5.0.0.
- Python dependencies: python-dotenv 1.2.4, psycopg 3.3.9, sentry-sdk 2.77.0, cryptography 50.0.2, requests 2.34.2, redis 8.2.0, celery 5.7.0.
- npm dependencies: @react-email/editor 1.8.12, @react-email/render 2.3.1, react 19.3.1, react-dom 19.3.1, react-email 6.11.17, @tailwindcss/cli 4.3.5, tailwindcss 4.3.5.
- CI runs `manage.py makemigrations --check --dry-run`, so a model change without a migration fails the build.
- CI pins Python 3.14.10 and uv 0.13.10, and the Dockerfile copies the same uv, so CI and the image run the same interpreter and the same tool.

## [0.9.3] - 2026-11-25

### 🛠 Improvements

- Newsletter confirm and unsubscribe pages use the same Shellui header, card, and dark-mode layout as Identity, via `shellui-django` 0.7.2.

## [0.9.2] - 2026-11-25

### 🐛 Bug Fixes

- Scope the Celery default queue, worker hostname, and `SCHEDULER_LOCK_PREFIX` (`<scope>:scheduler`) by `OTEL_SERVICE_NAME` (defaulting to `email-service`). Separate deployments or regions sharing a Redis broker no longer consume each other's scheduled tasks or skip runs on shared locks.

## [0.9.1] - 2026-11-24

### 🐛 Bug Fixes

- Traces no longer carry a one span trace for every idle lane worker poll, gauge callback, or heartbeat. shellui-django 0.7.1 drops database and Redis calls made outside a span. Requests, Celery tasks, and `email.send` with its provider call are traced as before.

## [0.9.0] - 2026-11-24

### ✨ Feature

- OpenTelemetry traces, metrics, and log correlation via `shellui-django[otel]==0.7.0`. `service.name` defaults to `email-service`. Export stays off until `OTEL_EXPORTER_OTLP_ENDPOINT` is set. Gunicorn, the Celery worker and beat, and `manage.py run_email_worker` (auth, transactional, and bulk) all call the setup. A message keeps the W3C `traceparent` of the request that queued it, so the provider send (Resend, Amazon SES, or SMTP) stays on that trace. Span attributes are lane, template id, provider, and status. Recipient addresses and message content are not recorded. Logs still carry `X-Request-ID` and now include `trace_id` and `span_id`.

### 🚨 Changed

- Prometheus gauges are now OpenTelemetry instruments with the same meaning. Names drop a trailing `_total` and use `.` instead of `_`. Queue depth, age, 24 hour send latency, provider errors, auth TTL expiries, fallback sent and refused, and the scheduled-job and lane-worker series are observable instruments read from the database and Redis. One process publishes each export. `company_id` is not a metric attribute. Per-company counts stay on `GET /api/v1/stats`.

### 🗑 Removed

- `GET /api/v1/metrics` and `GET /api/v1/metrics/all` (breaking). The `prometheus-client` dependency is gone. The `pat_agm` claim (`access_global_metrics`) is no longer read. No database column was dropped.

### 🛠 Improvements

- Shellui MCP on `shellui-django` 0.7.0 still verifies the bearer with this service's Identity JWKS check and the local HS256 fallback, and runs tools as the company owner on that token.

### 📚 Documentation

- `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_HEADERS`, `OTEL_EXPORTER_OTLP_PROTOCOL`, `OTEL_SERVICE_NAME`, and `OTEL_RESOURCE_ATTRIBUTES` are in the env example, Compose, and [Metrics](docs/metrics.md).

## [0.8.0] - 2026-11-18

### ✨ Feature

- Shellui MCP for company-owner tools at `POST /mcp`, with `GET /.well-known/oauth-protected-resource`. Agents use an Identity JWT whose audience is `{EMAIL_PUBLIC_URL}/mcp`. See [docs/mcp.md](docs/mcp.md).
- OpenAPI descriptions and `x-mcp` markers so agents can discover email tools. Only operations registered with `mcp_tool` are exposed.
- Template render-preview is available to MCP agents.
- MCP calls to Identity (revocation, approvals, and delegated authority) need `EMAIL_SERVICE_SIGNING_KEY` or `EMAIL_SERVICE_SIGNING_KEY_FILE`, and `EMAIL_SERVICE_ISSUER`. Without them, MCP fails closed and agents are refused. Mail delivery does not read these variables. The public key is at `GET /.well-known/jwks.json`.

### 🛠 Improvements

- MCP tool names match the ai-service gateway (`email_<verb>_<noun>`). OpenAPI operation ids stay `api_v1_*`.
- `tools/list` keeps registry metadata the ai-service gateway reads.
- Tool arguments are flat, with enums for fixed values. Method, path, and the request URL are not inputs.
- Deletes, sends, secret rotations, and other hard-to-undo tools always ask for a fresh approval.
- Delegated agents get live authority from identity-service. email-service does not create a second approval row for them.
- Production verifies admin JWTs from a cached `IDENTITY_JWKS_URL`, or from `{IDENTITY_SERVICE_URL}/.well-known/jwks.json`, when keys are not pinned.
- With `DEBUG=true`, templates allow http URLs for allowed hosts, including Tailscale and localhost.

### 🚨 Changed

- Docker Compose maps host port `8004` by default (was `8003`). The container still listens on `8000`. With `DEBUG=true` and no identity URL set, the default origin is `http://localhost:8001` (was `http://localhost:8000`).
- Dependabot version updates now open against develop.

### 📚 Documentation

- Docker Hub overview in `DOCKERHUB.md`. After the image push, the publish workflow updates that overview when the repository secrets `DOCKERHUB_DESCRIPTION_USERNAME` and `DOCKERHUB_DESCRIPTION_TOKEN` are set. Use a personal Docker Hub access token for those two secrets. Organization tokens are rejected. Image push still uses `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`. If the description secrets are unset, the overview step is skipped and the image push still succeeds.
- Local runs are documented against the Shellui dev stack in [docs/devstack.md](docs/devstack.md), including the dev service keys and the auth lane for identity's dev key.

### 🗑 Removed

- email-service no longer posts tool-call logs to identity-service. The ai-service gateway records `tools/call`. Token checks, revocation, and approvals still call identity-service. A direct `POST /mcp` does not write a call log.

### 🐛 Bug Fixes

- After an approval is consumed for the same agent, company, tool, and arguments, that call runs once and is not consumed again.
- `email_export_newsletter_subscribers` returns the CSV body. Read-safe mode still masks addresses in that text.
- Newsletter create requires a name. Webhook create and rotate results mask the signing secret.
- MCP revocation lists are verified with keys from `IDENTITY_JWKS_URL` when no JWKS is pinned.
- ReDoc renders without waiting for the Shellui SDK, so the API docs page is not blank.
- `POST /mcp` caches the OpenAPI schema under a lock, so overlapping calls do not return 500.

### 🏗 Chore

- Depend on `shellui-django[mcp]==0.5.1` from PyPI, and sign internal MCP assertions with this service's RS256 key.
- The Docker dev target registers the Shellui dev-stack service keys on start.
- The docs build fetches identity, storage, and hosting docs so links outside email still resolve.

## [0.7.1] - 2026-11-01

### 🐛 Bug Fixes

- Access log: every response carries `X-Request-ID`, access lines never include request headers, and a logging error no longer prints request headers or tokens to stderr.

## [0.7.0] - 2026-11-01

### ✨ Feature

- Company deletion: identity-service flags a deleted company and a Celery job purges all its email data every 60 seconds.

## [0.6.0] - 2026-10-27

### 🐛 Bug Fixes

- **API docs:** ReDoc and Swagger UI load again, served from the service's static files instead of a CDN.
- **Newsletter CORS:** The public sign-up endpoint answers CORS for any website, so browsers show the real `404` or `403` instead of a CORS error.
- **Email background:** The design's page color fills the whole email, and links without their own color use the text color instead of blue.

## [0.5.0] - 2026-10-26

### ✨ Feature

- **Email and webhooks rules:** Newsletter sign-up, confirm and unsubscribe events trigger webhooks and email rules, both filterable by list.
- **Newsletter metadata:** Sign-ups accept an optional `metadata` object, for example for demo requests.

### 🔒 Security

- **Security hardening:** Company-scoped Resend webhooks, verified SMTP TLS, redacted tokens in access logs, protected subscriber metadata and safer client IP handling.

## [0.4.0] - 2026-10-25

### ✨ Feature

- **Amazon SES:** Companies can send through the SES API, which works in regions without SMTP such as Zurich.
- **Fallback provider:** Opt-in `EMAIL_FALLBACK_PROVIDER` (Resend or SES, off by default) sends capped sign-in mail for projects without a provider.

## [0.3.0] - 2026-10-24

### ✨ Feature

- **Health check:** The image has a Docker `HEALTHCHECK` on `/health/live`, with no database or Redis check.
- **Docker Hub:** A published GitHub release pushes a multi-arch image to `shellui/email-service`.
- **generate_env:** `manage.py generate_env` prints the production env with a fresh `SECRET_KEY` and mail keys.

### 🛠 Improvements

- **Errors:** Error pages use the Shellui design, and API errors always return JSON.

### 🐛 Bug Fixes

- **Container stop:** a SIGTERM reaches each child process once, not twice.

### 🔒 Security

- `SECRET_KEY` shorter than 50 characters or a placeholder is refused when `DEBUG=false`.
- `certifi` 2026.10.19 fixes PYSEC-2026-4320.
- `djangorestframework` 3.18.2 fixes CVE-2026-114136, CVE-2026-114137 and CVE-2026-114138.
- **Service keys:** an empty `allowed_company_ids` list allows no company. Only an unset value allows every company.
- **JWT keys:** a token `kid` that is not in the JWKS is rejected, including when the set has one key.
- **Admin cookies:** Secure cookies are named `__Host-sessionid` and `__Host-csrftoken`, set no Domain, and the CSRF cookie is HttpOnly.

### 🏗 Chore

- `.env.example` is generated from `config/env_registry.py` and lists only the required settings.

## [0.2.0] - 2026-10-12

### ✨ Feature

- **Scheduled jobs:** staff read health and recorded runs at `GET /api/v1/scheduled-jobs`, with Prometheus series on `GET /api/v1/metrics/all`.
- **Lane worker heartbeats:** each lane worker reports its last poll on `GET /api/v1/scheduled-jobs`, and a lane goes stale after 60s.
- **Auth link hosts:** a company adds hostnames for auth mail with `PUT /api/v1/auth-link-hosts` or Allowed link hosts in Django admin, in addition to identity application domains and `EMAIL_AUTH_LINK_HOSTS`, and any other host is refused.

### 📚 Documentation

- **Handbook:** the guides in `docs/` are the product handbook, published at [docs.shellui.com/email](https://docs.shellui.com/email).

## [0.1.0] - 2026-10-06

### ✨ Feature

- **Direct send:** `POST /api/v1/send` and `/send/batch` deliver mail the caller must send (identity magic links, invitations, and the staff notice) on the auth lane, with TTL, idempotency, and hard-bounce suppression.
- **Event mail:** `POST /api/v1/events` queues one message per enabled company email rule, from a catalog of suggested identity, storage, and hosting events with English and French subjects. See [docs/events.md](docs/events.md).
- **Email rules:** several rules per event, each sending its own editable copy of a library design, and a built-in rule for auth-lane events that cannot be deleted or disabled. See [docs/rules.md](docs/rules.md).
- **Template library:** 40 React Email designs in five sets (Barebone, Matte, Protocol, Arcane, Studio) plus company templates, edited as React Email editor JSON and composed to HTML and text on save. See [docs/library.md](docs/library.md).
- **Translations:** one layout per template with a subject, preheader, and text per language; each send uses the recipient's language and falls back block by block. See [docs/templates.md](docs/templates.md).
- **Themes:** a library design can be repainted with the colors of a Shellui theme.
- **Self-hosted assets:** library images and fonts are served by email-service from `EMAIL_PUBLIC_URL`, so sent mail loads nothing from third parties.
- **Broadcasts:** one email to an identity audience filtered by groups, role, access, and activity, each recipient in their own language, through Resend Broadcasts or the bulk lane. See [docs/broadcasts.md](docs/broadcasts.md).
- **Newsletters:** public sign-up lists with double opt-in, rate limits, a honeypot, optional Cloudflare Turnstile, CSV import and export, and per-list unsubscribe. See [docs/newsletters.md](docs/newsletters.md).
- **Providers:** Resend (default) and SMTP, with per-company credentials encrypted at rest, masked responses, a test send, and a platform fallback for Shellui's own mail. See [docs/providers.md](docs/providers.md).
- **Delivery lanes:** separate auth, transactional, and bulk queues, each sent by its own worker (`run_email_worker --lane`). See [docs/lanes.md](docs/lanes.md).
- **All-in-one container:** the image applies migrations, then runs gunicorn, the three lane workers, and a Celery scheduler (`retry_webhooks` and `sweep_email_queue` every minute, `purge_expired_data` hourly, Redis-locked across replicas), each switchable off or movable to a `worker` container. See [docs/scheduled-jobs.md](docs/scheduled-jobs.md).
- **Job and worker monitoring:** every scheduled job run is recorded with its counts and a sanitized error, writes a staff-only `email.scheduled_job.succeeded` or `.failed` event, and feeds per-job health (`GET /api/v1/scheduled-jobs`) and Prometheus metrics, with a heartbeat per lane worker. See [docs/scheduled-jobs.md](docs/scheduled-jobs.md#monitoring).
- **Provider webhooks:** Resend delivery, bounce, complaint, and unsubscribe events update message status and the suppression list.
- **Shellui Actions:** outbound webhooks for `email.message.*`, unsubscribes, and newsletter events. See [docs/actions.md](docs/actions.md).
- **Admin API:** rules, templates, library, stats, suppressions, and privacy erase, documented in OpenAPI at `/api/docs/`.
- **Metrics:** Prometheus gauges for queue depth and age, send latency, provider errors, and auth TTL expiries at `GET /api/v1/metrics`. See [docs/metrics.md](docs/metrics.md).

### 🔒 Security

- **Sign-in links go only to the requester:** auth-lane mail takes exactly one recipient on `/send`, `/send/batch`, and `/events`, and companies cannot add rules or static recipients on auth-lane events.
- **No link leaks through designs:** auth-lane copies accept link variables in link targets only (`400 auth_link_misplaced`), and direct sends check the copy again at send time.
- **Staff notice:** staff accounts get the built-in `identity.auth.magic_link.staff_blocked` notice instead of a magic link, with Shellui's own copy that companies cannot edit.
- **Encryption at rest:** provider credentials and variables are encrypted with Fernet keys, and addresses are hashed with an HMAC pepper.
- **Sentry scrubbing:** error events never include request bodies, frame locals, or query strings.

### 📚 Documentation

- **Integration contract:** [docs/integration.md](docs/integration.md) describes the API other Shellui services call, with guides for configuration, security, and the Resend setup required before going live.
- **Docs site:** the guides in `docs/` are published at [docs.shellui.com/email](https://docs.shellui.com/email) by [shellui/shellui](https://github.com/shellui/shellui), and CI builds them and fails on broken links.
