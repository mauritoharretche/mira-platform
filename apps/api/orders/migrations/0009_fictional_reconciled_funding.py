from django.db import migrations

SQL = """
CREATE OR REPLACE FUNCTION orders_provider_pending_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM orders_externalpaymentterms WHERE order_id=NEW.order_id) THEN
  IF NEW.provider_binding_id IS NULL THEN RAISE EXCEPTION 'External funding requires its immutable binding' USING ERRCODE='23514'; END IF;
  IF NEW.state='PENDING' AND NEW.secured_ars=0 AND NOT EXISTS(
   SELECT 1 FROM payments_providerapplication WHERE intent_id=NEW.intent_id AND kind='APPLIED'
  ) THEN RETURN NEW; END IF;
  IF TG_OP='UPDATE' AND OLD.state='BLOCKED' AND NEW.state<>'BLOCKED'
  THEN RAISE EXCEPTION 'No automatic clearance of reconciled funding quarantine' USING ERRCODE='23514'; END IF;
  IF NEW.state NOT IN ('COVERED','BLOCKED') OR NOT EXISTS(
    SELECT 1 FROM payments_providerapplication p
    JOIN payments_providerbinding b ON b.intent_id=p.intent_id AND b.id=NEW.provider_binding_id
    JOIN payments_paymentintent i ON i.id=p.intent_id AND i.order_id=NEW.order_id
    JOIN orders_order o ON o.id=i.order_id
    JOIN inventory_paidreservationcommitment paid ON paid.reservation_id=p.paid_commitment_id
    WHERE p.kind='APPLIED' AND NEW.intent_id=i.id AND NEW.secured_ars=i.amount_ars AND o.total_ars=i.amount_ars
     AND paid.binding_id=b.id AND paid.evidence_id=p.id AND paid.reservation_id=o.reservation_id
  ) THEN RAISE EXCEPTION 'External funding requires current fictional reconciled capture proof' USING ERRCODE='23514'; END IF;
 ELSIF NEW.provider_binding_id IS NOT NULL THEN RAISE EXCEPTION 'Legacy funding cannot be relabelled external' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
"""

REVERSE = """
CREATE OR REPLACE FUNCTION orders_provider_pending_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM orders_externalpaymentterms WHERE order_id=NEW.order_id) THEN
  IF NEW.provider_binding_id IS NULL OR NEW.state<>'PENDING' OR NEW.secured_ars<>0
  THEN RAISE EXCEPTION 'PAY03B cannot apply authoritative external funding' USING ERRCODE='23514'; END IF;
 ELSIF NEW.provider_binding_id IS NOT NULL THEN RAISE EXCEPTION 'Legacy funding cannot be relabelled external' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
"""


class Migration(migrations.Migration):
    dependencies = [('orders','0008_external_payment_terms'),('payments','0005_durable_provider_reconciliation')]
    operations = [migrations.RunSQL(SQL,REVERSE)]
