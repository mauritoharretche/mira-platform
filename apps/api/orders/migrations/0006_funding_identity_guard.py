from django.db import migrations


SQL = """
CREATE FUNCTION orders_funding_identity_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Funding identity cannot be deleted' USING ERRCODE = '23514'; END IF;
 IF (to_jsonb(NEW) - ARRAY['state','secured_ars']) IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['state','secured_ars']) THEN RAISE EXCEPTION 'Immutable funding identity' USING ERRCODE = '23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER orders_funding_identity BEFORE UPDATE OR DELETE ON orders_orderfunding FOR EACH ROW EXECUTE FUNCTION orders_funding_identity_guard();
"""
REVERSE = """
DROP TRIGGER orders_funding_identity ON orders_orderfunding; DROP FUNCTION orders_funding_identity_guard();
"""


class Migration(migrations.Migration):
    dependencies = [('orders', '0005_orderfunding_remove_orderevent_orders_event_action_and_more')]
    operations = [migrations.RunSQL(SQL, REVERSE)]
