from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('audit', '0016_catalogstorefrontauditentry')]
    operations = [migrations.RunSQL('''
CREATE FUNCTION audit_storefront_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Storefront Audit is append-only' USING ERRCODE = '23514'; END $$;
CREATE TRIGGER audit_storefront_immutable BEFORE UPDATE OR DELETE ON audit_catalogstorefrontauditentry FOR EACH ROW EXECUTE FUNCTION audit_storefront_immutable();
''', '''DROP TRIGGER audit_storefront_immutable ON audit_catalogstorefrontauditentry; DROP FUNCTION audit_storefront_immutable();''')]
