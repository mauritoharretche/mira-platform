"""Explicit fictional label profiles, not a universal GS1/PLU decoder."""
import re
from django.db import transaction
from identity.application import require_capability
from identity.contracts import Capability
from inventory.pos_safety import isolated_sale
from inventory.quantities import parse_quantity
from catalog.pos_lookup import resolve_lookup, lookup_token
from . import application
from .models import VariableLabelProfile
from .peripherals import _uuid, _prior, _finish
from .contracts import PosValidationError, PosConflictError


@isolated_sale
@transaction.atomic
def configure_label(*,principal,operation_id,namespace,prefix,plu_digits,measure_digits,decimal_places,unit,check_digit):
    actor=require_capability(principal=principal,capability=Capability.POS_PERIPHERAL_MANAGE)
    lookup_token(namespace,'0')
    if not isinstance(prefix,str) or not re.fullmatch(r'[0-9]{2,8}',prefix) or any(type(v) is not int for v in [plu_digits,measure_digits,decimal_places]) or not 1<=plu_digits<=8 or not 1<=measure_digits<=9 or not 0<=decimal_places<=min(measure_digits,3 if unit=='G' else 6) or unit not in {'G','KG'} or check_digit not in {'NONE','MOD10'}:raise PosValidationError('Explicit bounded fictional label profile required')
    payload=dict(namespace=namespace,prefix=prefix,plu_digits=plu_digits,measure_digits=measure_digits,decimal_places=decimal_places,unit=unit,check_digit=check_digit)
    digest,prior=_prior(actor,operation_id,'label.configured',payload)
    if prior:return prior
    if VariableLabelProfile.objects.count()>=32:raise PosConflictError('Fictional profile limit reached')
    for p in VariableLabelProfile.objects.all():
        if prefix.startswith(p.prefix) or p.prefix.startswith(prefix):raise PosConflictError('Ambiguous profile prefix')
    row=VariableLabelProfile.objects.create(id=operation_id,**payload)
    return _finish(actor,operation_id,'label.configured',digest,row.pk,{'profile':{'id':str(row.pk),**payload,'provenance':'FICTIONAL_CONFIG'}})


@isolated_sale
def scan(*,principal,code):
    require_capability(principal=principal,capability=Capability.POS_DISCOVER)
    if not isinstance(code,str) or not code or len(code)>255 or not code.isprintable():raise PosValidationError('Bounded printable scan required')
    profiles=list(VariableLabelProfile.objects.all()[:33])
    if len(profiles)>32:raise PosConflictError('Profile configuration requires review')
    matches=[p for p in profiles if code.startswith(p.prefix)]
    quantity=None;token=code
    if len(matches)>1:raise PosValidationError('Ambiguous label configuration')
    if matches:
        # Even a later SKU/barcode collision must fail closed.
        if resolve_lookup(principal=principal,token=code):raise PosValidationError('Label collides with exact identifier')
        p=matches[0];size=len(p.prefix)+p.plu_digits+p.measure_digits+(p.check_digit=='MOD10')
        if not code.isascii() or not code.isdigit() or len(code)!=size:raise PosValidationError('Malformed configured label')
        if p.check_digit=='MOD10' and sum(int(n)*(3 if i%2==0 else 1) for i,n in enumerate(reversed(code[:-1])))%10!=(10-int(code[-1]))%10:raise PosValidationError('Configured check digit invalid')
        data=code[:-1] if p.check_digit=='MOD10' else code
        plu=data[len(p.prefix):len(p.prefix)+p.plu_digits];raw=data[len(p.prefix)+p.plu_digits:]
        value=int(raw);scale=p.decimal_places
        amount=str(value) if not scale else f'{value//10**scale}.{value%10**scale:0{scale}d}'
        from inventory.quantities import convert_mass
        parse_quantity(convert_mass(amount,from_unit=p.unit,to_unit='G'),'G',positive=True)
        quantity={'quantity':amount,'unit':p.unit,'source':'FICTIONAL_LABEL','requires_explicit_measurement':True}
        token=lookup_token(p.namespace,plu)
    variants=resolve_lookup(principal=principal,token=token)
    if not variants:return {'items':[],'label':quantity}
    result=application.discover(principal=principal,search=variants[0].barcode or variants[0].sku)
    items=[r for r in result['items'] if r['variant_id']==str(variants[0].variant_id)]
    if quantity and (not items or items[0]['accounting_unit']!='G'):raise PosValidationError('Measured label requires measured variant')
    return {'items':items,'label':quantity,'embedded_price_used':False}
