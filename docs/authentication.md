---
title: Service keys
sidebar_label: Service keys
description: esk_ service keys for identity, storage, and hosting, and the identity JWT used by the admin API.
---

# Service keys

Two credentials share `Authorization: Bearer`. Sibling services use an `esk_` key. The admin app uses an identity-service JWT.

Issue the key in email-service, then set `EMAIL_SERVICE_API_KEY` on the caller. storage-service and hosting-service also need `EMAIL_SERVICE_ALLOW_PRIVATE=true` when `EMAIL_SERVICE_URL` is a private or loopback address. See [Configuration](configuration.md).

## Key format

Prefix `esk_`, then `token_urlsafe(32)`. Stored as a 12-character prefix and a SHA-256 hash.

A key carries:

- `service` (for example `identity`)
- `allowed_lanes`
- `allowed_template_prefixes` (a template key must start with one of them)
- `allowed_company_ids`, optional. Leave it unset to allow every company. An empty list allows none.

Issue a key as staff:

`POST /api/v1/service-clients`

or:

```bash
uv run python manage.py create_service_key --service identity --lanes auth,transactional --prefixes identity. --all-companies
```

`create_service_key` needs an explicit company scope. Repeat `--allowed-company <id>` to limit the key to those companies, or pass `--all-companies` to allow every company. Without either flag, the command refuses to create a key. With `--all-companies`, it prints a warning that the key covers every company.

The command and the POST response print the key once. Callers set `EMAIL_SERVICE_API_KEY`.

`GET /api/v1/service-clients` (staff only) lists every key with its `key_prefix`, lanes, template prefixes, and `allowed_company_ids`. `null` means the key addresses every company, a list means those companies, and an empty list means none. The list never returns the key or its hash.

A POST that omits `allowed_company_ids` allows every company. In Django admin, a new key starts as an empty list, which allows none. Type `null` in that field to allow every company. An empty list stored before this change is migrated to `null`, so those keys keep the scope they already had.

Recommended scopes: identity `auth` and `transactional` with prefix `identity.`; storage and hosting `transactional` with prefixes `storage.` and `hosting.`.

## Identity JWTs

Admin routes verify RS256 tokens with the same JWKS client as storage-service and hosting-service.

| Setting | Role |
| --- | --- |
| `IDENTITY_JWKS` or `IDENTITY_JWKS_FILE` | Pinned public keys. Preferred when the container cannot reach identity-service. |
| `IDENTITY_SERVICE_URL` | identity-service base URL. JWKS is `{url}/.well-known/jwks.json` when no document is pinned. |
| `IDENTITY_JWKS_URL` | Explicit JWKS fetch URL when no document is pinned. |
| `IDENTITY_ISSUER` | Required when `DEBUG=false`. Match identity `JWT_ISSUER`. |
| `IDENTITY_AUDIENCE` | Required when `DEBUG=false`. Match identity `JWT_AUDIENCE`. |
| `JWT_HS256_FALLBACK_SECRET` | Local only, when identity is in `DEBUG` with HS256. |

The token `kid` must name a key in the JWKS. A missing or unknown `kid` is rejected, including when the document has one key. During rotation, leave the previous key in the document until tokens signed with it expire.

The principal needs `is_staff` or `is_company_owner`. If the token has `company_id`, it must equal the requested company unless the caller is staff. A mismatch is `403 company_mismatch`.

## Health

`GET /api/v1/health` does not require a credential.
