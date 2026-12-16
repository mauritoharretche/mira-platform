"""Catalog-owned publication, exact policy validation and public-safe projections."""
import re
import unicodedata
from uuid import UUID
from decimal import Decimal

from django.db import transaction
from django.utils.text import slugify
from django.db.models import Q

from identity.application import require_capability
from identity.contracts import Capability
from identity.guest_safety import isolated_storefront
from audit.application import record_storefront_revision
from .models import Product, Variant, StorefrontPublication, StorefrontPublicationBudget, StorefrontPublicationRevision
from .sales import _snapshots
from .calculations import calculate_price
from .contracts import MeasurementUnit
from .application import CatalogValidationError, VariantNotFoundError
from .storefront_quantity import parse_quantity, format_quantity, convert_mass

ASSETS = {'grain-bowl': '/storefront/illustrations/grain-bowl.svg', 'jar': '/storefront/illustrations/jar.svg', 'package': '/storefront/illustrations/package.svg'}
class PublicationConflictError(CatalogValidationError):
    pass


MAX_PUBLISHED = 200
WEB_CAPS = frozenset((Capability.WEB_QUOTE, Capability.WEB_CREATE))


def normalized(value):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD', value).casefold() if not unicodedata.combining(c)).split())


def identifier(value):
    try:
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError
        return UUID(value)
    except (ValueError, TypeError):
        raise CatalogValidationError('Canonical identity required') from None


def text(value, maximum, *, optional=False):
    if not isinstance(value, str) or len(value) > maximum or value != value.strip() or not value.isprintable() and value or not value and not optional:
        raise CatalogValidationError('Bounded plain text required')
    return value


def _policy(value):
    if not isinstance(value, dict) or set(value) != {'variant_id', 'title', 'unit', 'minimum', 'maximum', 'increment', 'suggestions'}:
        raise CatalogValidationError('Explicit commercial policy fields required')
    identifier(value['variant_id']); text(value['title'], 120)
    if value['unit'] not in ('EACH', 'G'):
        raise CatalogValidationError('Commercial policy uses EACH or canonical G')
    try:
        minimum, maximum, increment = [parse_quantity(value[k], value['unit'], positive=True) for k in ('minimum', 'maximum', 'increment')]
        if not minimum <= maximum <= (20 if value['unit'] == 'EACH' else 5_000_000) or increment > maximum or (maximum-minimum) % increment:
            raise CatalogValidationError('Commercial policy exceeds explicit pilot bounds')
        suggestions = value['suggestions']
        if not isinstance(suggestions, list) or len(suggestions) > 6 or len(set(suggestions)) != len(suggestions):
            raise CatalogValidationError('Bounded distinct suggestions required')
        quantities = [parse_quantity(q, value['unit'], positive=True) for q in suggestions]
        if any(not minimum <= q <= maximum or (q-minimum) % increment for q in quantities):
            raise CatalogValidationError('Suggestion is outside reviewed quantity policy')
    except (CatalogValidationError, TypeError):
        raise CatalogValidationError('Exact commercial quantity policy required') from None
    return {**value, **{k:format_quantity(q, value['unit']) for k,q in zip(('minimum','maximum','increment'), (minimum,maximum,increment))},
        'suggestions': [format_quantity(q, value['unit']) for q in quantities]}


def _content(data):
    required = {'image_key', 'image_alt', 'ingredients', 'allergens', 'conservation', 'attributes', 'collection', 'aliases', 'policies', 'review_note'}
    if not isinstance(data, dict) or set(data) != required:
        raise CatalogValidationError('Exact publication content required')
    if data['image_key'] not in ASSETS:
        raise CatalogValidationError('Only reviewed local illustration references permitted')
    text(data['image_alt'], 200); text(data['review_note'], 255)
    for key in ('ingredients', 'allergens', 'conservation'):
        fact = data[key]
        if not isinstance(fact, dict) or set(fact) != {'text', 'verified'} or type(fact['verified']) is not bool:
            raise CatalogValidationError('Explicit fact verification required')
        text(fact['text'], 1000, optional=not fact['verified'])
    for key,limit,width in (('attributes',6,80), ('aliases',10,60)):
        if not isinstance(data[key], list) or len(data[key]) > limit:
            raise CatalogValidationError('Bounded reviewed text list required')
        for value in data[key]:text(value,width)
    text(data['collection'], 80, optional=True)
    if not isinstance(data['policies'], list) or not 1 <= len(data['policies']) <= 6:
        raise CatalogValidationError('One to six explicitly configured variants required')
    policies = [_policy(row) for row in data['policies']]
    if len({p['variant_id'] for p in policies}) != len(policies):
        raise CatalogValidationError('Duplicate commercial variant')
    return {**data, 'policies': sorted(policies,key=lambda p:p['variant_id'])}


def _compatible(v,p):
    return (v.product_active and v.variant_active and v.category_id is not None and v.price is not None
        and v.price.currency=='ARS' and v.sale_unit is not None and (p['unit']=='EACH' and v.sale_unit=='EACH' and v.price.price_basis.value=='PER_VARIANT'
        or p['unit']=='G' and v.sale_unit in ('G','KG') and v.price.price_basis.value=='PER_KG'))


@isolated_storefront
@transaction.atomic
def save_publication(*, principal, product_id, expected_version, title, description, published, featured, content):
    actor = require_capability(principal=principal, capability=Capability.STOREFRONT_EDIT)
    if type(published) is not bool or type(featured) is not bool:
        raise CatalogValidationError('Explicit publication flags required')
    if published:
        require_capability(principal=principal, capability=Capability.STOREFRONT_PUBLISH)
    # Reauthorize publication separately, including unpublication and already-published edits.
    identifier = product_id
    if not isinstance(identifier, UUID) or not (expected_version is None or type(expected_version) is int and 1<=expected_version<=2**63-1):
        raise CatalogValidationError('Typed product/version required')
    data = _content(content);title=text(title,180);description=text(description,2000)
    StorefrontPublicationBudget.objects.get_or_create(pk=1)
    StorefrontPublicationBudget.objects.select_for_update().get(pk=1)
    product = Product.objects.select_for_update().filter(pk=identifier).first()
    if product is None:raise VariantNotFoundError('Product not found')
    row = StorefrontPublication.objects.select_for_update().filter(product=product).first()
    if published or row and row.published or row and row.published!=published:
        require_capability(principal=principal, capability=Capability.STOREFRONT_PUBLISH)
    if (None if row is None else row.version) != expected_version:
        raise PublicationConflictError('Publication version conflict')
    ids = tuple(UUID(p['variant_id']) for p in data['policies'])
    if set(Variant.objects.filter(product=product,pk__in=ids).values_list('pk',flat=True))!=set(ids):
        raise CatalogValidationError('Policy must refer to a variant of this product')
    if published:
        variants={str(v.variant_id):v for v in _snapshots(ids,lock=True)}
        if any(not _compatible(variants[p['variant_id']],p) for p in data['policies']):
            raise CatalogValidationError('Active assigned compatible commercial metadata required')
        if not (row and row.published) and StorefrontPublication.objects.filter(published=True).count()>=MAX_PUBLISHED:
            raise CatalogValidationError('Isolated published catalog capacity reached')
    if row and row.version==2**63-1:raise CatalogValidationError('Publication version exhausted')
    values={'title':title,'description':description,'published':published,'featured':featured,'content':data,
        'search_key':normalized(' '.join([title,description,*data['aliases'],*(p['title'] for p in data['policies'])]))}
    if row and all(getattr(row,k)==v for k,v in values.items()):return _preview(row)
    if row:
        for key,value in values.items():setattr(row,key,value)
        row.version+=1;row.save()
    else:
        slug=(slugify(title)[:110] or 'producto')+'-'+str(product.pk)
        row=StorefrontPublication.objects.create(product=product,slug=slug,**values)
    revision=StorefrontPublicationRevision.objects.create(publication=row,version=row.version,actor_id=actor.actor_id,snapshot=_preview(row))
    record_storefront_revision(actor=actor,revision_id=revision.pk,product_id=product.pk,version=row.version)
    return _preview(row)


def _preview(row):
    return {'product_id':str(row.product_id),'slug':row.slug,'title':row.title,'description':row.description,'published':row.published,
        'featured':row.featured,'version':str(row.version),'content':row.content}


@isolated_storefront
def preview_publication(*,principal,product_id):
    require_capability(principal=principal,capability=Capability.STOREFRONT_PREVIEW)
    row=StorefrontPublication.objects.filter(product_id=product_id).first()
    return _preview(row) if row else None


def _visible():
    return StorefrontPublication.objects.filter(published=True,product__is_active=True,product__category__isnull=False).select_related('product__category')


def _variant_dto(v,p,version):
    amount=calculate_price(price=v.price,quantity=Decimal(p['minimum']),unit=MeasurementUnit(p['unit'])).amount_ars
    return {'id':str(v.variant_id),'title':p['title'],'unit':p['unit'],'minimum':p['minimum'],'maximum':p['maximum'],'increment':p['increment'],
        'suggestions':p['suggestions'],'policy_version':str(version),'price_revision_id':str(v.price.revision_id),
        'unit_price_ars':format(v.price.amount,'.2f'),'price_basis':v.price.price_basis.value,'currency':'ARS',
        'default_amount_ars':format(amount,'.2f')}


def _public(row):
    policies=row.content['policies'];variants={str(v.variant_id):v for v in _snapshots(tuple(UUID(p['variant_id']) for p in policies),lock=False)}
    result=[]
    for p in policies:
        v=variants[p['variant_id']]
        if _compatible(v,p):
            result.append(_variant_dto(v,p,row.version))
    if not result:return None
    return {'id':str(row.product_id),'slug':row.slug,'title':row.title,'description':row.description,'version':str(row.version),
        'category':{'id':str(row.product.category_id),'slug':'categoria-'+str(row.product.category_id),'name':row.product.category.name},
        'image':{'src':ASSETS[row.content['image_key']],'alt':row.content['image_alt'],'width':800,'height':800,'provenance':'Ilustración ficticia; no es una foto del producto real'},
        'featured':row.featured,'collection':row.content['collection'],'variants':result,
        **{key:row.content[key]['text'] if row.content[key]['verified'] else None for key in ('ingredients','allergens','conservation')},'attributes':row.content['attributes']}


@isolated_storefront
def browse(*,query='',category='',unit='',sort='name',after=None,featured=False):
    if not isinstance(query,str) or len(query)>90 or query and not query.isprintable() or len(query.split())>3:
        raise CatalogValidationError('Bounded search required')
    if sort not in ('name','name-desc','recent') or unit not in ('','EACH','G') or type(featured) is not bool:
        raise CatalogValidationError('Supported filters/sort required')
    if after is not None and (not isinstance(after,str) or not re.fullmatch(r'0|[1-9][0-9]{0,2}',after) or int(after)>MAX_PUBLISHED):
        raise CatalogValidationError('Bounded page cursor required')
    rows=_visible()
    if category:rows=rows.filter(product__category_id=identifier(category))
    if featured:rows=rows.filter(featured=True)
    for term in normalized(query).split():rows=rows.filter(search_key__contains=term)
    if unit:rows=rows.filter(content__policies__contains=[{'unit':unit}])
    ordering=['search_key','product_id'] if sort=='name' else ['-search_key','product_id'] if sort=='name-desc' else ['-updated_at','product_id']
    offset=int(after or '0');page=list(rows.order_by(*ordering)[offset:offset+21])
    items=[p for p in (_public(row) for row in page[:20]) if p is not None]
    return {'items':items,'next_cursor':str(offset+20) if len(page)>20 else None,'query':query,'sort':sort}


@isolated_storefront
def detail(*,slug):
    if not isinstance(slug,str) or len(slug)>180:raise CatalogValidationError('Bounded slug required')
    row=_visible().filter(slug=slug).first()
    result=_public(row) if row else None
    if result is None:raise VariantNotFoundError('Product not found')
    return result


@isolated_storefront
def categories():
    rows=_visible().values('product__category_id','product__category__name').distinct().order_by('product__category__name','product__category_id')[:200]
    return [{'id':str(r['product__category_id']),'slug':'categoria-'+str(r['product__category_id']),'name':r['product__category__name']} for r in rows]


@isolated_storefront
def estimate(*,variant_id,quantity,unit):
    v_id=identifier(variant_id)
    row=_visible().filter(content__policies__contains=[{'variant_id':str(v_id)}]).first()
    if row is None:raise VariantNotFoundError('Product not found')
    policy=next(p for p in row.content['policies'] if p['variant_id']==str(v_id))
    if unit not in ('EACH','G','KG') or (unit=='EACH')!=(policy['unit']=='EACH'):
        raise CatalogValidationError('Reviewed commercial unit required')
    try:
        q=convert_mass(quantity,from_unit='KG',to_unit='G') if unit=='KG' else quantity
        base=parse_quantity(q,policy['unit'],positive=True)
        minimum,maximum,increment=[parse_quantity(policy[k],policy['unit'],positive=True) for k in ('minimum','maximum','increment')]
        if not minimum<=base<=maximum or (base-minimum)%increment:raise CatalogValidationError('Quantity outside reviewed commercial policy')
    except CatalogValidationError:raise CatalogValidationError('Exact quantity required') from None
    v=_snapshots((v_id,),lock=False)[0]
    if not _compatible(v,policy):raise CatalogValidationError('Commercial product unavailable')
    result=_variant_dto(v,policy,row.version)
    amount=calculate_price(price=v.price,quantity=Decimal(q),unit=MeasurementUnit(policy['unit'])).amount_ars
    return {'product_id':str(row.product_id),'slug':row.slug,'title':row.title,'variant':result,'quantity':format_quantity(base,policy['unit']),
        'unit':policy['unit'],'base_quantity':str(base),'amount_ars':format(amount,'.2f'),'publication_version':str(row.version)}


@isolated_storefront
def checkout_presentation(*,principal,variant_id,quantity,unit,capability):
    if capability not in WEB_CAPS:raise CatalogValidationError('Storefront checkout scope required')
    require_capability(principal=principal,capability=capability)
    return estimate(variant_id=str(variant_id),quantity=quantity,unit=unit)
