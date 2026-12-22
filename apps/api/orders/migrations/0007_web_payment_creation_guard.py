"""Protect the historical payment-policy boundary without rewriting old facts."""
from django.db import migrations


SQL = """
CREATE FUNCTION orders_web_payment_creation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE subject orders_order%ROWTYPE;
BEGIN
 IF NEW.action = 'orders.created' THEN
  SELECT * INTO subject FROM orders_order WHERE id = NEW.order_id;
  IF FOUND AND subject.channel = 'ISOLATED_STOREFRONT' THEN
   IF NEW.version <> 1 OR NEW.quote_id <> subject.quote_id
      OR NEW.actor_id <> subject.actor_id
      OR NEW.details IS DISTINCT FROM jsonb_build_object(
          'method', subject.method,
          'reservation_id', subject.reservation_id::text,
          'payment_policy', 'SIMULATED_FULL_V1') THEN
    RAISE EXCEPTION 'New storefront order requires its exact immutable payment policy'
      USING ERRCODE = '23514';
   END IF;
  END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER orders_web_payment_creation
 BEFORE INSERT ON orders_orderevent
 FOR EACH ROW EXECUTE FUNCTION orders_web_payment_creation_guard();
"""

REVERSE = """
DROP TRIGGER orders_web_payment_creation ON orders_orderevent;
DROP FUNCTION orders_web_payment_creation_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("orders", "0006_funding_identity_guard")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
