"""Public-safe orchestration; never reads another module's tables."""
from uuid import UUID
from catalog import storefront as catalog
from catalog.storefront_quantity import parse_quantity
from inventory.storefront import requestability
from identity.guest_safety import isolated_storefront


def _availability(product):
    for variant in product['variants']:
        variant['requestable'] = requestability(variant_id=UUID(variant['id']),
            quantity=parse_quantity(variant['minimum'], variant['unit'], positive=True), unit=variant['unit'])
    return product


@isolated_storefront
def browse(**filters):
    value = catalog.browse(**filters)
    value['items'] = [_availability(product) for product in value['items']]
    return value


@isolated_storefront
def detail(*, slug):
    return _availability(catalog.detail(slug=slug))


@isolated_storefront
def estimate(**values):
    result = catalog.estimate(**values)
    result['variant']['requestable'] = requestability(variant_id=UUID(result['variant']['id']),
        quantity=int(result['base_quantity']), unit=result['unit'])
    return result
