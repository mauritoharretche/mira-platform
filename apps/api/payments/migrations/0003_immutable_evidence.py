from django.db import migrations


SQL = """
CREATE FUNCTION payments_immutable_fact() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Payment facts are append-only' USING ERRCODE = '23514'; END $$;
CREATE TRIGGER payments_paymentintent_immutable BEFORE UPDATE OR DELETE ON payments_paymentintent FOR EACH ROW EXECUTE FUNCTION payments_immutable_fact();
CREATE TRIGGER payments_paymentoperation_immutable BEFORE UPDATE OR DELETE ON payments_paymentoperation FOR EACH ROW EXECUTE FUNCTION payments_immutable_fact();
CREATE TRIGGER payments_paymentevent_immutable BEFORE UPDATE OR DELETE ON payments_paymentevent FOR EACH ROW EXECUTE FUNCTION payments_immutable_fact();
CREATE TRIGGER payments_reconciliation_immutable BEFORE UPDATE OR DELETE ON payments_reconciliation FOR EACH ROW EXECUTE FUNCTION payments_immutable_fact();
CREATE FUNCTION payments_projection_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Payment evidence cannot be deleted' USING ERRCODE = '23514'; END IF;
 IF TG_TABLE_NAME = 'payments_paymentcommand' THEN
  IF (to_jsonb(NEW) - ARRAY['state','claimed_at','revision']) IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['state','claimed_at','revision'])
   OR NEW.revision < OLD.revision OR (OLD.claimed_at IS NOT NULL AND NEW.claimed_at IS DISTINCT FROM OLD.claimed_at)
   OR (OLD.state <> 'QUEUED' AND NEW.state = 'QUEUED')
   OR (OLD.state IN ('CAPTURED','REFUNDED','REJECTED') AND NEW.state <> OLD.state)
   OR (OLD.state = 'QUEUED' AND (NEW.state <> 'DISPATCHING' OR NEW.claimed_at IS NULL))
   OR (NEW.state IN ('PENDING','CAPTURED','REFUNDED','REJECTED') AND NEW.state IS DISTINCT FROM OLD.state AND NEW.revision <= OLD.revision)
  THEN RAISE EXCEPTION 'Invalid payment command projection' USING ERRCODE = '23514'; END IF;
 ELSIF TG_TABLE_NAME = 'payments_simulatorresource' THEN
  IF (to_jsonb(NEW) - ARRAY['state','revision']) IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['state','revision'])
   OR OLD.state <> 'PENDING' OR NEW.state NOT IN ('CAPTURED','REFUNDED','REJECTED') OR NEW.revision <> OLD.revision + 1
  THEN RAISE EXCEPTION 'Invalid simulator resource transition' USING ERRCODE = '23514'; END IF;
 ELSE
  IF (to_jsonb(NEW) - 'applied') IS DISTINCT FROM (to_jsonb(OLD) - 'applied') OR (OLD.applied AND NOT NEW.applied)
  THEN RAISE EXCEPTION 'Immutable payment inbox content' USING ERRCODE = '23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER payments_paymentcommand_guard BEFORE UPDATE OR DELETE ON payments_paymentcommand FOR EACH ROW EXECUTE FUNCTION payments_projection_guard();
CREATE TRIGGER payments_simulatorresource_guard BEFORE UPDATE OR DELETE ON payments_simulatorresource FOR EACH ROW EXECUTE FUNCTION payments_projection_guard();
CREATE TRIGGER payments_inboxevidence_guard BEFORE UPDATE OR DELETE ON payments_inboxevidence FOR EACH ROW EXECUTE FUNCTION payments_projection_guard();
"""
REVERSE = """
DROP TRIGGER payments_paymentintent_immutable ON payments_paymentintent;
DROP TRIGGER payments_paymentoperation_immutable ON payments_paymentoperation;
DROP TRIGGER payments_paymentevent_immutable ON payments_paymentevent;
DROP TRIGGER payments_reconciliation_immutable ON payments_reconciliation;
DROP TRIGGER payments_paymentcommand_guard ON payments_paymentcommand;
DROP TRIGGER payments_simulatorresource_guard ON payments_simulatorresource;
DROP TRIGGER payments_inboxevidence_guard ON payments_inboxevidence;
DROP FUNCTION payments_projection_guard();
DROP FUNCTION payments_immutable_fact();
"""


class Migration(migrations.Migration):
    dependencies = [('payments', '0002_paymentcommand_pay_command_kind_state_and_more')]
    operations = [migrations.RunSQL(SQL, REVERSE)]
