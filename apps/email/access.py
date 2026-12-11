"""Admin scope: staff, or the company owner whose token company_id matches."""

from __future__ import annotations

from apps.authapi.mcp_agent import resolve_company_id_for_request
from apps.authapi.service_auth import ServicePrincipal
from apps.email.service import SendError


def require_admin(request, company_id, *, allow_platform: bool = False):
    user = request.user
    if not user or not getattr(user, 'is_authenticated', False) or isinstance(user, ServicePrincipal):
        raise SendError(401, 'unauthorized')
    if allow_platform and company_id is None:
        if not getattr(user, 'is_staff', False):
            raise SendError(403, 'forbidden')
        return user
    if company_id is None:
        raise SendError(400, 'validation_failed', {'company_id': ['required']})
    token_company = getattr(user, 'company_id', None)
    if getattr(user, 'is_staff', False):
        return user
    if token_company is None:
        raise SendError(403, 'forbidden')
    if int(token_company) != int(company_id):
        raise SendError(403, 'company_mismatch')
    if getattr(user, 'is_company_owner', False):
        return user
    raise SendError(403, 'forbidden')


def require_manager(request, company_id):
    """
    Admin scope, or a service key for a company on its explicit company list.

    A service key manages only rules and templates of the events it declared. Callers
    check that ownership with ``require_owned_by`` on the stored service and again
    on the catalog event's ``owner_service`` once they hold the row. A key without
    an explicit company list never manages anything.
    """
    user = request.user
    if not isinstance(user, ServicePrincipal):
        return require_admin(request, company_id)
    if company_id is None:
        raise SendError(400, 'validation_failed', {'company_id': ['required']})
    if user.allowed_company_ids is None or not user.allows_company(company_id):
        raise SendError(403, 'company_not_allowed')
    return user


def require_owned_by(user, owner_service: str | None) -> None:
    """A service key reaches only its own events. Anything else looks absent."""
    if isinstance(user, ServicePrincipal) and owner_service != user.service:
        raise SendError(404, 'not_found')


def is_service(user) -> bool:
    return isinstance(user, ServicePrincipal)


def require_staff(request):
    user = request.user
    if not user or not getattr(user, 'is_authenticated', False) or isinstance(user, ServicePrincipal):
        raise SendError(401, 'unauthorized')
    if not getattr(user, 'is_staff', False):
        raise SendError(403, 'forbidden')
    return user


def company_from_request(request, *, allow_null: bool = False) -> int | None:
    return resolve_company_id_for_request(request, allow_null=allow_null)
