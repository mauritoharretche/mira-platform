from django.db import migrations


SQL = """
CREATE FUNCTION audit_payment_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Payment Audit is append-only' USING ERRCODE = '23514'; END $$;
CREATE TRIGGER audit_payment_immutable BEFORE UPDATE OR DELETE ON audit_paymentauditentry FOR EACH ROW EXECUTE FUNCTION audit_payment_immutable();
"""
REVERSE = """
DROP TRIGGER audit_payment_immutable ON audit_paymentauditentry; DROP FUNCTION audit_payment_immutable();
"""


class Migration(migrations.Migration):
    dependencies = [('audit', '0018_paymentauditentry_and_more')]
    operations = [migrations.RunSQL(SQL, REVERSE)]
