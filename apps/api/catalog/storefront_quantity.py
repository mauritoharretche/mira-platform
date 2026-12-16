"""Catalog commercial quantity policy arithmetic, not physical stock accounting.

Decimal quantities are validated before conversion; Inventory independently validates
and accounts for the resulting quantities at its own application boundary.
"""
import re
from decimal import Decimal, localcontext
from .application import CatalogValidationError


def parse_quantity(value, unit, *, positive=False):
    if unit not in ('EACH', 'G') or not isinstance(value, str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,12})(?:\.[0-9]{1,3})?', value):
        raise CatalogValidationError('Exact bounded commercial quantity required')
    if unit == 'EACH' and '.' in value:
        raise CatalogValidationError('Whole EACH quantity required')
    with localcontext() as ctx:
        ctx.prec = 40
        result = Decimal(value) * (1000 if unit == 'G' else 1)
    if result != result.to_integral_value() or result > 2**63-1 or positive and result <= 0:
        raise CatalogValidationError('Exact positive commercial quantity required')
    return int(result)


def format_quantity(value, unit):
    with localcontext() as ctx:
        ctx.prec = 40
        result = format(Decimal(value) / (1000 if unit == 'G' else 1), 'f')
    return result.rstrip('0').rstrip('.') if '.' in result else result


def convert_mass(value, *, from_unit, to_unit):
    if (from_unit, to_unit) != ('KG', 'G') or not isinstance(value, str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,9})(?:\.[0-9]{1,6})?', value):
        raise CatalogValidationError('Exact G/KG quantity required')
    with localcontext() as ctx:
        ctx.prec = 40
        result = format(Decimal(value) * 1000, 'f')
    return result.rstrip('0').rstrip('.') if '.' in result else result
