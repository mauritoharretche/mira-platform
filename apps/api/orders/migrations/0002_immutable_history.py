from django.db import migrations


SQL = """
CREATE FUNCTION orders_immutable_record() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Orders history is append-only' USING ERRCODE = '23514'; END $$;
CREATE TRIGGER orders_line_immutable BEFORE UPDATE OR DELETE ON orders_orderline FOR EACH ROW EXECUTE FUNCTION orders_immutable_record();
CREATE TRIGGER orders_event_immutable BEFORE UPDATE OR DELETE ON orders_orderevent FOR EACH ROW EXECUTE FUNCTION orders_immutable_record();
CREATE TRIGGER orders_operation_immutable BEFORE UPDATE OR DELETE ON orders_orderoperation FOR EACH ROW EXECUTE FUNCTION orders_immutable_record();
CREATE TRIGGER orders_measurement_immutable BEFORE UPDATE OR DELETE ON orders_ordermeasurement FOR EACH ROW EXECUTE FUNCTION orders_immutable_record();
CREATE FUNCTION orders_quote_snapshot_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF ROW(NEW.id, NEW.actor_id, NEW.snapshot, NEW.created_at, NEW.expires_at) IS DISTINCT FROM ROW(OLD.id, OLD.actor_id, OLD.snapshot, OLD.created_at, OLD.expires_at)
 OR (OLD.state = 'CONSUMED' AND NEW.state <> OLD.state) THEN
  RAISE EXCEPTION 'Orders quote snapshot is immutable' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER orders_quote_snapshot_immutable BEFORE UPDATE ON orders_orderquote FOR EACH ROW EXECUTE FUNCTION orders_quote_snapshot_guard();
CREATE FUNCTION orders_commercial_snapshot_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF ROW(NEW.id, NEW.actor_id, NEW.quote_id, NEW.channel, NEW.method, NEW.currency, NEW.total_ars, NEW.reservation_id, NEW.reservation_expires_at, NEW.created_at)
 IS DISTINCT FROM ROW(OLD.id, OLD.actor_id, OLD.quote_id, OLD.channel, OLD.method, OLD.currency, OLD.total_ars, OLD.reservation_id, OLD.reservation_expires_at, OLD.created_at) THEN
  RAISE EXCEPTION 'Orders commercial snapshot is immutable' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER orders_commercial_snapshot_immutable BEFORE UPDATE ON orders_order FOR EACH ROW EXECUTE FUNCTION orders_commercial_snapshot_guard();
"""
REVERSE = """
DROP TRIGGER orders_commercial_snapshot_immutable ON orders_order;
DROP FUNCTION orders_commercial_snapshot_guard();
DROP TRIGGER orders_quote_snapshot_immutable ON orders_orderquote;
DROP FUNCTION orders_quote_snapshot_guard();
DROP TRIGGER orders_line_immutable ON orders_orderline;
DROP TRIGGER orders_event_immutable ON orders_orderevent;
DROP TRIGGER orders_operation_immutable ON orders_orderoperation;
DROP TRIGGER orders_measurement_immutable ON orders_ordermeasurement;
DROP FUNCTION orders_immutable_record();
"""


class Migration(migrations.Migration):
    dependencies = [("orders", "0001_initial")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
