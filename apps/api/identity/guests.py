"""Identity-owned fictional guest credentials. Never accept caller actor IDs."""
from dataclasses import dataclass, field
from datetime import timedelta
import hashlib
import re
import secrets

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from .contracts import ActorContext, AccessDenied, AuthenticationRequired, Capability
from .guest_safety import isolated_storefront
from .models import GuestIdentity, GuestSession, GuestAttemptWindow

GUEST_CAPABILITIES = frozenset((Capability.WEB_PAY, Capability.WEB_QUOTE, Capability.WEB_CREATE, Capability.WEB_READ, Capability.WEB_RECOVER))
GUEST_SECONDS = 3600


@dataclass(frozen=True)
class GuestCredential:
    token: str = field(repr=False)


class GuestLimited(AccessDenied):
    pass


def _digest(credential):
    if not isinstance(credential, GuestCredential) or not isinstance(credential.token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", credential.token):
        raise AuthenticationRequired("Guest authentication required")
    return hashlib.sha256(credential.token.encode()).hexdigest()


@isolated_storefront
def guest_owner(*, principal):
    row = GuestSession.objects.select_related("owner").filter(pk=_digest(principal)).first()
    now = timezone.now()
    if row is None or row.invalidated_at is not None or row.expires_at <= now or row.owner.invalidated_at is not None or row.owner.expires_at <= now:
        raise AuthenticationRequired("Guest authentication required")
    return row.owner


def authorize_guest(*, principal, capability):
    if capability not in GUEST_CAPABILITIES:
        raise AccessDenied("Guest capability denied")
    owner = guest_owner(principal=principal)
    return ActorContext(actor_id="guest:" + str(owner.pk))


@transaction.atomic
def _window(scope, limit):
    key = salted_hmac("mira.storefront.resource", scope, algorithm="sha256").hexdigest()
    try:
        row = GuestAttemptWindow.objects.select_for_update().get(pk=key)
    except GuestAttemptWindow.DoesNotExist:
        try:
            with transaction.atomic():
                GuestAttemptWindow.objects.create(key=key, attempts=1, expires_at=timezone.now() + timedelta(seconds=60))
            return
        except IntegrityError:
            row = GuestAttemptWindow.objects.select_for_update().get(pk=key)
    now = timezone.now()
    if row.expires_at <= now:
        row.attempts = 1
        row.expires_at = now + timedelta(seconds=60)
    elif row.attempts >= limit:
        raise GuestLimited("Fictional guest budget exhausted")
    else:
        row.attempts += 1
    row.save(update_fields=["attempts", "expires_at"])


@isolated_storefront
@transaction.atomic
def create_guest(*, source):
    if not isinstance(source, str) or source not in {"127.0.0.1", "::1"}:
        raise AccessDenied("Loopback guest creation required")
    _window("session:global", 30)
    _window("session:source:" + source, 10)
    owner = GuestIdentity.objects.create(expires_at=timezone.now() + timedelta(seconds=GUEST_SECONDS))
    return _new_session(owner)


def _new_session(owner):
    token = secrets.token_urlsafe(32)
    GuestSession.objects.create(token_sha256=_digest(GuestCredential(token)), owner=owner, expires_at=owner.expires_at)
    return GuestCredential(token), owner


@isolated_storefront
@transaction.atomic
def rotate_guest(*, principal):
    owner = guest_owner(principal=principal)
    current = GuestSession.objects.select_for_update().get(pk=_digest(principal))
    if current.invalidated_at is not None:
        raise AuthenticationRequired("Guest session changed")
    current.invalidated_at = timezone.now()
    current.save(update_fields=["invalidated_at"])
    return _new_session(owner)


@isolated_storefront
@transaction.atomic
def invalidate_guest(*, principal):
    owner = guest_owner(principal=principal)
    GuestIdentity.objects.filter(pk=owner.pk, invalidated_at__isnull=True).update(invalidated_at=timezone.now())
    GuestSession.objects.filter(owner=owner, invalidated_at__isnull=True).update(invalidated_at=timezone.now())


@isolated_storefront
def reserve_guest_attempt(*, principal, action):
    owner = guest_owner(principal=principal)
    if action not in {"quote", "create", "payment"}:
        raise AccessDenied("Unsupported guest write")
    _window(action + ":" + str(owner.pk), 20 if action == "quote" else 10)


@isolated_storefront
def verify_guest_reference(*, owner_id):
    # A noncredential integrity check for owner references, never authorization.
    return GuestIdentity.objects.filter(pk=owner_id).exists()


@isolated_storefront
def reserve_surface_read(*, surface):
    if surface not in {'catalog', 'session'}:
        raise AccessDenied('Unsupported guest surface')
    _window('read:' + surface, 240 if surface == 'catalog' else 120)
