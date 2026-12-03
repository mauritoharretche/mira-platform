from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("audit", "0014_orderauditentry")]
    operations = [migrations.RunSQL("""
CREATE FUNCTION audit_orders_immutable_record() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Orders Audit is append-only' USING ERRCODE = '23514'; END $$;
CREATE TRIGGER audit_orders_immutable BEFORE UPDATE OR DELETE ON audit_orderauditentry FOR EACH ROW EXECUTE FUNCTION audit_orders_immutable_record();
""", """
DROP TRIGGER audit_orders_immutable ON audit_orderauditentry;
DROP FUNCTION audit_orders_immutable_record();
""")]
