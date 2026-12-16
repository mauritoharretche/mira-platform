from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('catalog', '0008_storefrontpublication_storefrontpublicationbudget_and_more')]
    operations = [migrations.RunSQL('''
CREATE FUNCTION catalog_storefront_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Storefront revision is append-only' USING ERRCODE = '23514'; END $$;
CREATE TRIGGER catalog_storefront_revision_immutable BEFORE UPDATE OR DELETE ON catalog_storefrontpublicationrevision FOR EACH ROW EXECUTE FUNCTION catalog_storefront_immutable();
CREATE FUNCTION catalog_storefront_slug_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF ROW(NEW.product_id, NEW.slug) IS DISTINCT FROM ROW(OLD.product_id, OLD.slug) THEN
  RAISE EXCEPTION 'Storefront identity is immutable' USING ERRCODE = '23514';
 END IF; RETURN NEW;
END $$;
CREATE TRIGGER catalog_storefront_slug_immutable BEFORE UPDATE ON catalog_storefrontpublication FOR EACH ROW EXECUTE FUNCTION catalog_storefront_slug_guard();
''', '''
DROP TRIGGER catalog_storefront_slug_immutable ON catalog_storefrontpublication;
DROP FUNCTION catalog_storefront_slug_guard();
DROP TRIGGER catalog_storefront_revision_immutable ON catalog_storefrontpublicationrevision;
DROP FUNCTION catalog_storefront_immutable();
''')]
