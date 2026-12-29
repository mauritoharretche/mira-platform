"""Bounded PostgreSQL executor; fictional GET only, never dispatch/create.

Claim transactions hold only job rows. Business transactions take the existing
Inventory gate, Orders subject, Payments rows, then job rows; no I/O under locks.
"""
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID,uuid4,uuid5
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from audit import application as audit
from inventory.locking import lock_inventory
from inventory import paid
from inventory.contracts import StockConflictError
from orders import provider as orders
from orders.contracts import OrderConflictError
from orders.safety import isolated_orders
from . import provider_service as service
from .application import _event
from .contracts import PaymentConflictError,PaymentValidationError,fingerprint
from .models import (ProviderReceipt,ProviderJob,ProviderAttempt,ProviderResource,
    ProviderFetch,ProviderApplication,ProviderObservation)
from .provider_intake import intake_actor
from .providers.mercadopago import MercadoPagoOrders
from .webhook_auth import WebhookContext

LEASE_SECONDS=60
MAX_GETS=5
BACKOFF=(10,30,90,180,300)


@dataclass(frozen=True)
class Claim:
    job_id: UUID
    token: UUID
    fence: int


def _current(job,claim):
    return job.state=="CLAIMED" and job.token==claim.token and job.fence==claim.fence and job.lease_until>timezone.now()


def _release(job,state,reason=""):
    job.state,job.reason,job.token,job.lease_until=state,reason,None,None
    job.save(update_fields=["state","reason","token","lease_until","due_at"])


def _retry(job,reason):
    job.due_at=timezone.now()+timedelta(seconds=BACKOFF[min(job.attempts-1,4)])
    _release(job,"REVIEW" if job.attempts>=MAX_GETS else "RETRY",reason)


@isolated_orders
def claim_next():
    now=timezone.now()
    with transaction.atomic(durable=True):
        job=ProviderJob.objects.select_for_update(skip_locked=True).filter(
            Q(state__in=["READY","RETRY"],due_at__lte=now)|Q(state="CLAIMED",lease_until__lte=now)).order_by("due_at","id").first()
        if job is None:return None
        if job.attempts>=MAX_GETS:
            _release(job,"REVIEW","GET_BUDGET_EXHAUSTED")
            return None
        if (job.state=="CLAIMED" and job.observation_generation is not None
                and not ProviderFetch.objects.filter(job=job,fence=job.fence).exists()):
            # No durable answer survives for a previously prepared GET. Do not
            # let a later unpaid answer silently prove that history was empty.
            _exception(job.receipt,"UNJOURNALED_PREVIOUS_GET")
        job.state="CLAIMED"
        job.token=uuid4()
        job.fence+=1;job.attempts+=1
        job.lease_until=now+timedelta(seconds=LEASE_SECONDS)
        job.observation_generation=None
        job.save(update_fields=["state","token","fence","attempts","lease_until","observation_generation"])
        return Claim(job.pk,job.token,job.fence)


def _correlate(receipt):
    scope=dict(binding__provider=receipt.provider,binding__mode=receipt.mode,
        binding__receiver=receipt.receiver,binding__application=receipt.application)
    known=ProviderResource.objects.filter(provider=receipt.provider,mode=receipt.mode,
        receiver=receipt.receiver,kind="ORDER",external_id=receipt.resource_id).first()
    candidates=ProviderAttempt.objects.filter(**scope)
    if known:return candidates.filter(pk=known.attempt_id).first()
    return candidates.filter(external_reference=receipt.reference).first() if receipt.reference else None


def _exception(receipt,reason,*,attempt=None,fetch=None,fence=0):
    identity=uuid5(receipt.pk,reason+":"+(str(fetch.pk) if fetch else "intake"))
    row,created=ProviderApplication.objects.get_or_create(pk=identity,defaults=dict(
        receipt=receipt,intent=attempt.binding.intent if attempt else None,attempt=attempt,fetch=fetch,
        kind="EXCEPTION",reason=reason,fence=fence,evidence_sha256=fetch.snapshot_sha256 if fetch else receipt.payload_sha256))
    if created:
        audit.record_provider_intake(actor=intake_actor(receipt),event_id=identity,receipt_id=receipt.pk,
            action="provider.exception",evidence_sha256=row.evidence_sha256)
        if attempt:
            _event(service.require_payment_integration(
                principal=service._integration(attempt.binding),binding_id=attempt.binding_id,
                order_id=attempt.binding.intent.order_id,owner_actor_id=attempt.binding.intent.actor_id,
                provider=attempt.binding.provider,mode=attempt.binding.mode,receiver=attempt.binding.receiver,
                application=attempt.binding.application),attempt.binding.intent,"reconciliation.recorded",
                attempt.command,{"exception_id":str(identity),"reason":reason,"initiator_actor_id":attempt.binding.intent.actor_id})
    return row


def _journal_observations(attempt):
    # A crash/Audit failure may have left durable fetched evidence unprojected.
    # Replay every original generation before considering a newer result.
    for entry in ProviderFetch.objects.filter(attempt=attempt).order_by("generation"):
        v=entry.snapshot
        service._record(attempt.pk,entry.generation,v["outcome"],v["observation"],v["reason"])


def _prepare_get(claim,context,*,resolved=None,after_probe=False):
    job=ProviderJob.objects.select_related("receipt").get(pk=claim.job_id)
    receipt=job.receipt
    if not audit.provider_receipt_authenticated(receipt_id=receipt.pk,actor=intake_actor(receipt),evidence_sha256=receipt.payload_sha256):
        raise PaymentConflictError("No durable authenticated intake attribution")
    if (type(context) is not WebhookContext or (receipt.provider,receipt.mode,receipt.receiver,receipt.application)!=
            (context.terms.provider,context.terms.mode,context.terms.receiver,context.terms.application)):
        raise PaymentValidationError("Configured reconciliation context mismatch")
    attempt=resolved if resolved is not None else _correlate(receipt)
    if attempt is None:
        with transaction.atomic(durable=True):
            job=ProviderJob.objects.select_for_update().get(pk=claim.job_id)
            if _current(job,claim):_retry(job,"UNCORRELATED_RESOURCE")
        return None
    _recover_quarantine(attempt)
    with transaction.atomic(durable=True):
        lock_inventory()
        orders.subject(principal=service._integration(attempt.binding))
        attempt=service._attempt(attempt.pk,lock=True)
        job=ProviderJob.objects.select_for_update().get(pk=claim.job_id)
        if not _current(job,claim):
            if not after_probe:return None
            # A verified late probe is still economic evidence. Reserve a local
            # generation for its immutable fact, without changing the new claim.
            attempt.generation+=1;attempt.save(update_fields=['generation'])
            return service._context(attempt),receipt.resource_id,attempt.pk,attempt.generation
        if job.attempt_id and job.attempt_id!=attempt.pk:
            _exception(receipt,"CORRELATION_CONFLICT",attempt=attempt)
            _release(job,"REVIEW","CORRELATION_CONFLICT");return None
        if attempt.command.state=="QUEUED":
            _retry(job,"UNSENT_COMMAND");return None
        if not after_probe:_journal_observations(attempt)
        attempt.refresh_from_db();attempt.generation+=1;attempt.save(update_fields=["generation"])
        job.attempt,job.observation_generation=attempt,attempt.generation
        job.save(update_fields=["attempt","observation_generation"])
        return service._context(attempt),receipt.resource_id,attempt.pk,attempt.generation


def _store_fetch(claim,attempt_id,generation,result):
    value=dict(outcome=result.outcome.value,observation=result.observation,reason=result.reason)
    digest=fingerprint(value)
    with transaction.atomic(durable=True):
        row,_=ProviderFetch.objects.get_or_create(job_id=claim.job_id,fence=claim.fence,defaults=dict(
            attempt_id=attempt_id,token=claim.token,generation=generation,snapshot=value,snapshot_sha256=digest))
        if row.snapshot_sha256!=digest:raise PaymentConflictError("Claim already journaled different evidence")
        # This immutable, scoped GET journal precedes business/Audit projection.
        # Its binding/claim identifies the executor; transactional PaymentEvent/
        # Audit is added by _journal_observations. An Audit outage must not erase
        # an otherwise persistable fetched amount before that projection.
    _recover_quarantine(row.attempt)
    return row.pk


@isolated_orders
def apply_fetch(*,claim,fetch_id):
    entry=ProviderFetch.objects.select_related("attempt__binding__intent","job__receipt").get(pk=fetch_id)
    attempt=entry.attempt;scope=service._integration(attempt.binding);receipt=entry.job.receipt
    _recover_quarantine(attempt)
    with transaction.atomic(durable=True):
        lock_inventory()
        subject=orders.subject(principal=scope)
        if (subject['amount_ars']!=format(attempt.binding.intent.amount_ars,'.2f')
                or fingerprint(subject['snapshot'])!=attempt.binding.intent.snapshot_sha256):
            raise PaymentConflictError("Immutable reconciliation commercial snapshot differs")
        attempt=service._attempt(attempt.pk,lock=True)
        job=ProviderJob.objects.select_for_update().get(pk=claim.job_id)
        if entry.job_id!=job.pk or entry.token!=claim.token or entry.fence!=claim.fence:
            raise PaymentConflictError("Fetched evidence and claim differ")
        _journal_observations(attempt)
        attempt.refresh_from_db();attempt=service._attempt(attempt.pk,lock=True)
        existing=ProviderApplication.objects.filter(intent=attempt.binding.intent,kind="APPLIED").first()
        if not _current(job,claim) or attempt.generation!=entry.generation:
            exception=_exception(receipt,"STALE_WORKER_EVIDENCE",attempt=attempt,fetch=entry,fence=claim.fence)
            observed=entry.snapshot['observation']
            other_capture=(existing is not None and existing.attempt_id!=attempt.pk
                and observed is not None and observed['paid_ars']!='0.00')
            if (existing is not None and (attempt.knowledge=='REVIEW'
                    or service._unresolved_resource_conflict(attempt.binding) or other_capture)):
                # No stale forward financial authority. Quarantine a derived
                # view if durable contradictory evidence is now visible under
                # the current Inventory gate; never erase the capture or money.
                orders.block_reconciled_funding(principal=scope,intent_id=attempt.binding.intent_id,event_id=exception.pk)
            return "STALE"
        value=entry.snapshot;observation=value["observation"]
        conflicts=ProviderApplication.objects.filter(receipt__provider=receipt.provider,
            receipt__mode=receipt.mode,receipt__receiver=receipt.receiver,receipt__application=receipt.application,
            receipt__resource_id=receipt.resource_id,kind="EXCEPTION").exclude(reason="STALE_WORKER_EVIDENCE").exists()
        if observation is None:
            if value['reason'] in {'UNVERIFIED_LOOKUP_RESPONSE','UNVERIFIED_DISCOVERY_RESPONSE','AMBIGUOUS_OR_INCOMPLETE_SEARCH'}:
                _exception(receipt,'UNVERIFIED_RESOURCE',attempt=attempt,fetch=entry,fence=claim.fence)
                _release(job,'REVIEW','UNVERIFIED_RESOURCE');return 'REVIEW'
            _retry(job,"GET_NOT_VERIFIED");return "RETRY"
        if (observation["resource_id"]!=receipt.resource_id or service._unresolved_resource_conflict(attempt.binding)
                or conflicts or attempt.knowledge=="REVIEW"):
            exception=_exception(receipt,"CONTRADICTORY_EVIDENCE",attempt=attempt,fetch=entry,fence=claim.fence)
            if existing:
                orders.block_reconciled_funding(principal=scope,intent_id=attempt.binding.intent_id,event_id=exception.pk)
            _release(job,"REVIEW","CONTRADICTORY_EVIDENCE");return "REVIEW"
        others=attempt.binding.attempts.exclude(pk=attempt.pk)
        # A previous GET journal may not yet have its business/Audit projection.
        # Inspect immutable facts across attempts, not only their latest view.
        other_money=(others.exclude(knowledge="CLOSED_UNPAID").exists()
            or ProviderObservation.objects.filter(attempt__in=others,
                snapshot__observation__paid_ars__isnull=False).exclude(snapshot__observation__paid_ars="0.00").exists()
            or ProviderFetch.objects.filter(attempt__in=others,
                snapshot__observation__paid_ars__isnull=False).exclude(snapshot__observation__paid_ars="0.00").exists())
        if other_money:
            exception=_exception(receipt,"MULTIPLE_ECONOMIC_ATTEMPTS",attempt=attempt,fetch=entry,fence=claim.fence)
            if existing:
                orders.block_reconciled_funding(principal=scope,intent_id=attempt.binding.intent_id,event_id=exception.pk)
            _release(job,"REVIEW","MULTIPLE_ECONOMIC_ATTEMPTS");return "REVIEW"
        if existing:
            if observation['knowledge']!='CAPTURE_OBSERVED':
                exception=_exception(receipt,"CAPTURE_CONTRADICTION",attempt=attempt,fetch=entry,fence=claim.fence)
                orders.block_reconciled_funding(principal=scope,intent_id=attempt.binding.intent_id,event_id=exception.pk)
                _release(job,'REVIEW','CAPTURE_CONTRADICTION');return 'REVIEW'
            _release(job,"DONE");return "DONE"
        if observation["knowledge"]!="CAPTURE_OBSERVED":
            if observation["knowledge"]=="CLOSED_UNPAID" and not service._observed_money(attempt.binding):
                _release(job,"DONE");return "DONE"
            if observation["knowledge"]=="PENDING" and not service._observed_money(attempt.binding):
                _retry(job,"PENDING_PROVIDER");return "RETRY"
            _exception(receipt,"UNRESOLVED_ECONOMIC_EVIDENCE",attempt=attempt,fetch=entry,fence=claim.fence)
            _release(job,"REVIEW","UNRESOLVED_ECONOMIC_EVIDENCE");return "REVIEW"
        if not subject["eligible"]:
            _exception(receipt,"ORIGINAL_ALLOCATION_INELIGIBLE",attempt=attempt,fetch=entry,fence=claim.fence)
            _release(job,"REVIEW","ECONOMIC_EXCEPTION");return "REVIEW"
        proof_id=uuid5(attempt.binding.intent_id,"fictional-reconciled-capture")
        actor=service.require_payment_integration(principal=scope,binding_id=scope.binding_id,
            order_id=scope.order_id,owner_actor_id=scope.owner_actor_id,provider=scope.provider,
            mode=scope.mode,receiver=scope.receiver,application=scope.application)
        try:
            with transaction.atomic():
                commitment=paid.commit_paid_allocation(principal=scope,reservation_id=UUID(subject["reservation_id"]),evidence_id=proof_id)
        except StockConflictError:
            _exception(receipt,"ORIGINAL_ALLOCATION_INELIGIBLE",attempt=attempt,fetch=entry,fence=claim.fence)
            _release(job,"REVIEW","ECONOMIC_EXCEPTION");return "REVIEW"
        event=_event(actor,attempt.binding.intent,"evidence.applied",attempt.command,
            {"fetch_id":str(entry.pk),"proof_id":str(proof_id),"provenance":"FICTIONAL_RECONCILED_GET","initiator_actor_id":scope.owner_actor_id})
        ProviderApplication.objects.create(id=proof_id,receipt=receipt,intent=attempt.binding.intent,
            attempt=attempt,fetch=entry,kind="APPLIED",reason="FULL_VERIFIED_CAPTURE",fence=claim.fence,
            event_id=event.pk,paid_commitment_id=commitment,evidence_sha256=entry.snapshot_sha256)
        command=attempt.command
        command.state="CAPTURED";command.revision=max(command.revision+1,entry.generation)
        command.save(update_fields=["state","revision"])
        orders.apply_reconciled_capture(principal=scope,intent_id=attempt.binding.intent_id,event_id=event.pk,evidence_id=proof_id)
        _release(job,"DONE");return "DONE"


@isolated_orders
def process_claim(*,claim,context,port):
    service._before_io()
    if type(claim) is not Claim or type(context) is not WebhookContext or type(port) is not MercadoPagoOrders or port.transport.terms!=context.terms:
        raise PaymentValidationError("Reviewed fictional GET adapter required")
    job=ProviderJob.objects.select_related('receipt').get(pk=claim.job_id)
    if not audit.provider_receipt_authenticated(receipt_id=job.receipt_id,
            actor=intake_actor(job.receipt),evidence_sha256=job.receipt.payload_sha256):
        raise PaymentConflictError('No durable authenticated intake attribution')
    if (job.receipt.provider,job.receipt.mode,job.receipt.receiver,job.receipt.application)!=(
            context.terms.provider,context.terms.mode,context.terms.receiver,context.terms.application):
        raise PaymentValidationError('Discovery context differs from authenticated intake')
    known_attempt=_resource_attempt(job.receipt)
    if known_attempt is None:
        # No amount/time/owner inference and no arbitrary URL. This GET does not
        # change a financial projection; exact persistent correlation comes next.
        probe=port.discover(context.terms,job.receipt.resource_id)
        if probe.outcome.value!='Observed':
            _discovery_review(claim,probe.reason,retry=probe.reason=='READ_UNAVAILABLE')
            return 'DEFERRED'
        candidates=list(_reference_candidates(job.receipt,probe.reference)[:2])
        if len(candidates)!=1:
            _discovery_review(claim,'UNRESOLVED_DISCOVERED_REFERENCE');return 'DEFERRED'
        attempt=candidates[0]
        known=ProviderResource.objects.filter(provider=job.receipt.provider,mode=job.receipt.mode,
            receiver=job.receipt.receiver,kind='ORDER',external_id=job.receipt.resource_id).first()
        result=port.verify_discovery(probe,service._context(attempt))
        if result.observation is None:
            _discovery_review(claim,'UNVERIFIED_DISCOVERED_RESOURCE');return 'DEFERRED'
        prepared=_prepare_get(claim,context,resolved=attempt,after_probe=True)
        if prepared is None:return 'DEFERRED'
        checkout,resource,attempt_id,generation=prepared
        if known is not None and known.attempt_id!=attempt.pk:
            # Exact correlation and complete normalization precede retention.
            # This branch has negative authority only, never apply_fetch.
            fetch_id=_store_fetch(claim,attempt_id,generation,result)
            _discovery_conflict(claim,fetch_id)
            return 'DEFERRED'
    else:
        prepared=_prepare_get(claim,context,resolved=known_attempt)
        if prepared is None:return 'DEFERRED'
        checkout,resource,attempt_id,generation=prepared
        result=port.lookup(checkout,resource)
    fetch_id=_store_fetch(claim,attempt_id,generation,result)
    return apply_fetch(claim=claim,fetch_id=fetch_id)



@isolated_orders
def run_once(*,context,port):
    claim=claim_next()
    return process_claim(claim=claim,context=context,port=port) if claim else "IDLE"


def _reference_candidates(receipt,reference):
    return ProviderAttempt.objects.filter(binding__provider=receipt.provider,binding__mode=receipt.mode,
        binding__receiver=receipt.receiver,binding__application=receipt.application,external_reference=reference)


def _discovery_review(claim,reason,*,retry=False):
    with transaction.atomic(durable=True):
        job=ProviderJob.objects.select_for_update().select_related('receipt').get(pk=claim.job_id)
        if not _current(job,claim):return
        if retry:_retry(job,reason)
        else:
            _exception(job.receipt,reason)
            _release(job,'REVIEW',reason)


def _discovery_conflict(claim,fetch_id):
    entry=ProviderFetch.objects.select_related('attempt__binding__intent').get(pk=fetch_id)
    with transaction.atomic(durable=True):
        lock_inventory();orders.subject(principal=service._integration(entry.attempt.binding))
        attempt=service._attempt(entry.attempt_id,lock=True)
        job=ProviderJob.objects.select_for_update().select_related('receipt').get(pk=claim.job_id)
        if entry.job_id!=job.pk or entry.token!=claim.token or entry.fence!=claim.fence:
            raise PaymentConflictError('Discovery evidence and claim differ')
        _exception(job.receipt,'DISCOVERY_OWNER_CONFLICT',attempt=attempt,fetch=entry,fence=claim.fence)
        if _current(job,claim):_release(job,'REVIEW','DISCOVERY_OWNER_CONFLICT')


def _capture_contradiction(entry,proof):
    """Read-only negative authority; generations never resolve old facts."""
    observation=entry.snapshot['observation']
    if proof.attempt_id!=entry.attempt_id:
        return observation is not None and observation['paid_ars']!='0.00'
    if entry.generation<=proof.fetch.generation:return False
    if observation is None or observation['knowledge']!='CAPTURE_OBSERVED':return True
    binding=entry.attempt.binding
    return any(ProviderResource.objects.filter(provider=binding.provider,mode=binding.mode,
        receiver=binding.receiver,kind=kind,external_id=identity).exclude(attempt_id=entry.attempt_id).exists()
        for kind,identity in [('ORDER',observation['resource_id'])]+[('PAYMENT',p['id']) for p in observation['payments']])


def historical_capture_contradiction(binding):
    proof=ProviderApplication.objects.select_related('fetch').filter(intent=binding.intent,kind='APPLIED').first()
    if proof is None:return False
    return any(_capture_contradiction(entry,proof) for entry in
        ProviderFetch.objects.select_related('attempt__binding').filter(attempt__binding=binding).order_by('created_at','id'))


def _recover_quarantine(attempt):
    # Recover Orders' independently committed protective projection before a
    # new read generation or fallible Payment projection. Never nest durable
    # transactions, and do not add a business lock phase before first capture.
    if not ProviderApplication.objects.filter(intent=attempt.binding.intent,kind='APPLIED').exists():return
    for fetch_id in ProviderFetch.objects.filter(attempt__binding=attempt.binding).order_by('created_at','id').values_list('pk',flat=True):
        _quarantine_journal(fetch_id)


def _quarantine_journal(fetch_id):
    """Common negative authority, committed before fallible Payment projection.

    This never credits money. Orders records its own immutable Audit transaction;
    a later Payment Audit failure cannot roll that protective quarantine back.
    """
    entry=ProviderFetch.objects.select_related('attempt__binding__intent').get(pk=fetch_id)
    attempt=entry.attempt;scope=service._integration(attempt.binding)
    with transaction.atomic(durable=True):
        lock_inventory();orders.subject(principal=scope)
        attempt=service._attempt(attempt.pk,lock=True)
        proof=ProviderApplication.objects.select_related('fetch').filter(intent=attempt.binding.intent,kind='APPLIED').first()
        if proof is None:return
        if (_capture_contradiction(entry,proof) or service._unresolved_resource_conflict(attempt.binding)):
            orders.block_reconciled_funding(principal=scope,intent_id=attempt.binding.intent_id,event_id=entry.pk)


@isolated_orders
def authorized_lookup(*,principal,command_id,port):
    service._before_io();service._authorize(principal)
    if type(port) is not MercadoPagoOrders:
        raise PaymentValidationError('Only the fictional query adapter is enabled')
    prior=service._attempt(command_id)
    if service._context(prior).terms!=port.transport.terms:raise PaymentValidationError('Transport scope differs')
    _recover_quarantine(prior)
    with transaction.atomic(durable=True):
        lock_inventory()
        attempt=service._attempt(command_id)
        scope=service._integration(attempt.binding);orders.subject(principal=scope)
        attempt=service._attempt(command_id,lock=True)
        if attempt.command.state=='QUEUED':raise PaymentConflictError('Unsent command has no provider observation')
        checkout=service._context(attempt)
        if checkout.terms!=port.transport.terms:raise PaymentValidationError('Transport scope differs')
        service._authorize(principal)
        attempt.generation+=1;attempt.save(update_fields=['generation'])
        generation=attempt.generation
        resource=attempt.resources.filter(kind='ORDER').first()
    result=port.lookup(checkout,resource.external_id if resource else None)
    value=dict(outcome=result.outcome.value,observation=result.observation,reason=result.reason)
    with transaction.atomic(durable=True):
        entry=ProviderFetch.objects.create(job=None,attempt_id=command_id,fence=0,token=uuid4(),
            generation=generation,snapshot=value,snapshot_sha256=fingerprint(value))
    _recover_quarantine(entry.attempt)
    with transaction.atomic(durable=True):
        lock_inventory();orders.subject(principal=scope)
        current=service._attempt(command_id,lock=True)
        _journal_observations(current)
        # Observation-only legacy contract: no positive capture proof or funding.
        _quarantine_recorded(current,entry.pk)
    return result


def _quarantine_recorded(attempt,event_id):
    if (attempt.knowledge=='REVIEW' or service._unresolved_resource_conflict(attempt.binding)):
        if ProviderApplication.objects.filter(intent=attempt.binding.intent,kind='APPLIED').exists():
            orders.block_reconciled_funding(principal=service._integration(attempt.binding),
                intent_id=attempt.binding.intent_id,event_id=event_id)


def _resource_attempt(receipt):
    known=ProviderResource.objects.filter(provider=receipt.provider,mode=receipt.mode,
        receiver=receipt.receiver,kind='ORDER',external_id=receipt.resource_id).first()
    if known is None:return None
    return ProviderAttempt.objects.filter(pk=known.attempt_id,binding__provider=receipt.provider,
        binding__mode=receipt.mode,binding__receiver=receipt.receiver,binding__application=receipt.application).first()
