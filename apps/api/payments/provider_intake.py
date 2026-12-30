"""Durable authenticated change signal + job + Audit before a successful ACK."""
from uuid import uuid5

from django.db import transaction
from django.utils import timezone
from audit import application as audit
from identity.contracts import ActorContext
from orders.safety import isolated_orders
from .contracts import PaymentConflictError, PaymentValidationError
from .models import ProviderReceipt, ProviderJob, ProviderApplication
from .webhook_auth import authenticate


def intake_actor(receipt):
    return ActorContext(actor_id="webhook:mercadopago:" + receipt.application + ":" + receipt.receiver)


@isolated_orders
def receive(*, context, headers, query, body):
    signal = authenticate(context=context, headers=headers, query=query, body=body, now=timezone.now())
    fresh = signal.pop("fresh")
    identity = {k: signal[k] for k in ["provider", "mode", "receiver", "application", "notification_key"]}
    conflict = False
    # Refuse caller transactions/ATOMIC_REQUESTS: the return must follow commit.
    with transaction.atomic(durable=True):
        # Separate two-key namespace: never the shared one-key Inventory gate.
        # Intake holds no Inventory/business locks and serializes this event only.
        from django.db import connection
        from .contracts import fingerprint
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s,%s)", [0x4D5043,int(fingerprint(identity)[:7],16)])
        prior = ProviderReceipt.objects.filter(**identity).first()
        if prior:
            same = all(getattr(prior, k) == signal[k] for k in ["resource_id", "reference", "topic", "action", "payload_sha256", "profile"])
            if not same:
                # Preserve the first incompatible fingerprint; further variants
                # do not grow an unbounded conflict log from one signed replay.
                evidence_id = uuid5(prior.pk, "identity-conflict")
                _, created = ProviderApplication.objects.get_or_create(pk=evidence_id, defaults={
                    "receipt": prior, "kind": "EXCEPTION", "reason": "RECEIPT_IDENTITY_CONFLICT",
                    "evidence_sha256": signal["payload_sha256"]})
                if created:
                    audit.record_provider_intake(actor=intake_actor(prior), event_id=evidence_id,
                        receipt_id=prior.pk, action="provider.conflict", evidence_sha256=signal["payload_sha256"])
                conflict = True
            receipt = prior
        else:
            if not fresh:
                raise PaymentValidationError("Unknown old notification requires reviewed recovery")
            receipt = ProviderReceipt.objects.create(**signal)
            supported=receipt.topic=="order" and receipt.action in {"order.created","order.updated","order.processed","order.canceled","order.action_required","order.processing"}
            ProviderJob.objects.create(receipt=receipt,state="READY" if supported else "REVIEW",
                reason="" if supported else "UNSUPPORTED_NOTIFICATION")
            audit.record_provider_intake(actor=intake_actor(receipt), event_id=receipt.pk,
                receipt_id=receipt.pk, action="provider.received", evidence_sha256=receipt.payload_sha256)
    if conflict:
        raise PaymentConflictError("Notification identity conflict retained for review")
    return receipt.pk
