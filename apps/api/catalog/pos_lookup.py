"""Catalog owns explicit namespaced PLUs. Barcode layouts belong to configured consumers."""
import re
from uuid import UUID
from django.db import transaction
from django.db.models import Q
from identity.application import require_capability
from identity.contracts import Capability
from audit.application import record_pos_operational_event
from .models import PosLookupIdentifier, Variant
from .application import CatalogValidationError, VariantNotFoundError
from .sales import _snapshots


def lookup_token(namespace, code):
    if not isinstance(namespace,str) or not re.fullmatch(r'[A-Z][A-Z0-9]{0,11}',namespace) or not isinstance(code,str) or not re.fullmatch(r'[0-9]{1,8}',code):
        raise CatalogValidationError('Explicit bounded namespace and numeric PLU required')
    return f'PLU:{namespace}:{code}'


@transaction.atomic
def register_lookup(*,principal,operation_id,variant_id,namespace,code):
    actor=require_capability(principal=principal,capability=Capability.CATALOG_PLU)
    if not isinstance(operation_id,UUID) or not isinstance(variant_id,UUID):raise CatalogValidationError('UUID required')
    token=lookup_token(namespace,code)
    prior=PosLookupIdentifier.objects.filter(pk=operation_id).first()
    if prior:
        if (prior.actor_id,prior.token,prior.variant_id)!=(actor.actor_id,token,variant_id):raise CatalogValidationError('PLU operation reused with changed input')
        return {'id':str(prior.pk),'token':token,'variant_id':str(variant_id)}
    if not Variant.objects.select_for_update().filter(pk=variant_id).exists():raise VariantNotFoundError('Variant not found')
    prior=PosLookupIdentifier.objects.filter(pk=operation_id).first()
    if prior:
        if (prior.actor_id,prior.token,prior.variant_id)!=(actor.actor_id,token,variant_id):raise CatalogValidationError('PLU operation reused with changed input')
        return {'id':str(prior.pk),'token':token,'variant_id':str(variant_id)}
    if PosLookupIdentifier.objects.filter(token=token).exists() or Variant.objects.filter(Q(sku=token)|Q(barcode=token)).exists():raise CatalogValidationError('Lookup collision')
    row=PosLookupIdentifier.objects.create(id=operation_id,token=token,variant_id=variant_id,actor_id=actor.actor_id)
    record_pos_operational_event(actor=actor,event_id=operation_id,subject_id=row.pk,action='catalog.plu_registered')
    return {'id':str(row.pk),'token':row.token,'variant_id':str(variant_id)}


def resolve_lookup(*,principal,token):
    require_capability(principal=principal,capability=Capability.POS_DISCOVER)
    if not isinstance(token,str) or len(token)>255 or not token.isprintable():raise CatalogValidationError('Bounded lookup required')
    candidates=set(Variant.objects.filter(Q(barcode=token)|Q(sku=token)).values_list('id',flat=True)[:2])
    candidates.update(PosLookupIdentifier.objects.filter(token=token).values_list('variant_id',flat=True)[:2])
    if len(candidates)>1:raise CatalogValidationError('Ambiguous lookup; do not select implicitly')
    return _snapshots(tuple(candidates),lock=False) if candidates else ()
