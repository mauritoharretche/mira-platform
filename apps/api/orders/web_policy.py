"""Pure interpretation of immutable order creation facts."""
from .contracts import OrderConflictError

WEB_POLICY = "SIMULATED_FULL_V1"


def requires_full_payment(details, method, reservation_id):
    original = {"method": method, "reservation_id": str(reservation_id)}
    if details == original:
        return False
    if details != {**original, "payment_policy": WEB_POLICY}:
        raise OrderConflictError("Unknown order payment policy")
    return True


def check_coverage(required, total, funding):
    if funding is None:
        if required:
            raise OrderConflictError("Full simulated payment required before delivery")
        return
    if funding.state != "COVERED" or funding.secured_ars != total:
        raise OrderConflictError("This order requires complete confirmed simulated payment coverage")
