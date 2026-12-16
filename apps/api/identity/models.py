import uuid
from django.db import models


class LoginAttemptWindow(models.Model):
    """Expiring abuse budget, not an authentication or business audit record."""

    key = models.CharField(primary_key=True, max_length=64, db_collation="C")
    attempts = models.PositiveIntegerField()
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=models.Q(attempts__gte=1, attempts__lte=30), name="identity_login_attempts_bounded"),
        ]


class GuestIdentity(models.Model):
    class Meta:
        default_permissions = ()

    """Fictional commercial owner, never a staff account or customer PII."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    invalidated_at = models.DateTimeField(null=True)


class GuestSession(models.Model):
    class Meta:
        default_permissions = ()

    token_sha256 = models.CharField(primary_key=True, max_length=64, editable=False)
    owner = models.ForeignKey(GuestIdentity, on_delete=models.PROTECT, related_name="sessions")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    invalidated_at = models.DateTimeField(null=True)


class GuestAttemptWindow(models.Model):
    key = models.CharField(primary_key=True, max_length=64)
    attempts = models.PositiveIntegerField()
    expires_at = models.DateTimeField()

    class Meta:
        default_permissions = ()
        constraints = [models.CheckConstraint(condition=models.Q(attempts__gte=1, attempts__lte=1000), name="identity_guest_attempts_bound")]
