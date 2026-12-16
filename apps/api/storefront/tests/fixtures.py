from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.models import Permission
from catalog.storefront import save_publication
from identity.guests import create_guest
from pos.tests.fixtures import prepare_catalog_stock
from orders import customer
from orders.contracts import OrderAction
from uuid import uuid4

PASSWORD = 'fictional-storefront-only-2026!'


def publication_content(variant, *, mass=False):
    return {'image_key': 'grain-bowl' if mass else 'jar', 'image_alt': 'Ilustración ficticia de alimento de prueba',
        'ingredients': {'text': '', 'verified': False}, 'allergens': {'text': '', 'verified': False},
        'conservation': {'text': 'Información ficticia revisada para la prueba.', 'verified': True},
        'attributes': [], 'collection': 'Despensa ficticia', 'aliases': ['semillas' if mass else 'frasco'],
        'review_note': 'Revisión ficticia aislada', 'policies': [{'variant_id': str(variant.pk),
            'title': 'A granel ficticio' if mass else 'Frasco ficticio', 'unit': 'G' if mass else 'EACH',
            'minimum': '25' if mass else '1', 'maximum': '1000' if mass else '10',
            'increment': '0.001' if mass else '1', 'suggestions': ['125', '250', '500'] if mass else ['1', '2', '3']}]}


def prepare_storefront(prefix='FIC-WEB', each=10):
    preparer, category, location, variants = prepare_catalog_stock(prefix=prefix, each=each)
    publications = []
    for index, variant in enumerate(variants):
        publications.append(save_publication(principal=preparer, product_id=variant.product_id, expected_version=None,
            title='Semillas Ámbar ficticias' if index else 'Frasco Avena ficticio', description='Producto ficticio para pruebas aisladas, sin venta real.',
            published=True, featured=True, content=publication_content(variant, mass=bool(index))))
    return preparer, category, location, variants, publications


def customer_staff(name='fictional-web-staff', permissions=None):
    user = get_user_model().objects.create_user(username=name, password=PASSWORD)
    user.user_permissions.add(*Permission.objects.filter(content_type__app_label='orders',
        codename__in=permissions or ['customer_'+a for a in ('read', 'prepare', 'ready', 'fulfill', 'cancel', 'reconcile', 'recover')]))
    return authenticate(username=name, password=PASSWORD)


def guest():
    return create_guest(source='127.0.0.1')[0]


def command(principal, action, payload, operation_id=None):
    return customer.execute(principal=principal, action=OrderAction(action), operation_id=operation_id or uuid4(), payload=payload)


def quote(principal, variant, quantity='1', unit='EACH'):
    return command(principal, 'quote', {'lines': [{'variant_id': str(variant.pk), 'quantity': quantity, 'unit': unit}]})['result']


def create(principal, quoted, operation_id=None):
    return command(principal, 'create', {'quote_id': quoted['id'], 'channel': customer.CHANNEL, 'method': 'PICKUP'}, operation_id)
