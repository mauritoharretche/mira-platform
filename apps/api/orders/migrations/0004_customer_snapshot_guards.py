from django.db import migrations

QUOTE = '''
CREATE OR REPLACE FUNCTION orders_quote_snapshot_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF ROW(NEW.id, NEW.actor_id, NEW.snapshot, NEW.created_at, NEW.expires_at, NEW.guest_owner_id, NEW.channel)
 IS DISTINCT FROM ROW(OLD.id, OLD.actor_id, OLD.snapshot, OLD.created_at, OLD.expires_at, OLD.guest_owner_id, OLD.channel)
 OR (OLD.state = 'CONSUMED' AND NEW.state <> OLD.state) THEN
  RAISE EXCEPTION 'Orders quote snapshot is immutable' USING ERRCODE = '23514';
 END IF; RETURN NEW;
END $$;
'''
ORDER = '''
CREATE OR REPLACE FUNCTION orders_commercial_snapshot_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF ROW(NEW.id, NEW.actor_id, NEW.quote_id, NEW.channel, NEW.method, NEW.currency, NEW.total_ars, NEW.reservation_id, NEW.reservation_expires_at, NEW.created_at, NEW.guest_owner_id)
 IS DISTINCT FROM ROW(OLD.id, OLD.actor_id, OLD.quote_id, OLD.channel, OLD.method, OLD.currency, OLD.total_ars, OLD.reservation_id, OLD.reservation_expires_at, OLD.created_at, OLD.guest_owner_id) THEN
  RAISE EXCEPTION 'Orders commercial snapshot is immutable' USING ERRCODE = '23514';
 END IF; RETURN NEW;
END $$;
'''


class Migration(migrations.Migration):
    dependencies = [('orders', '0003_alter_order_options_and_more')]
    # Reverse restores the exact previously accepted functions, before the columns disappear.
    from importlib import import_module
    baseline = import_module('orders.migrations.0002_immutable_history').SQL
    old_quote = baseline[baseline.index('CREATE FUNCTION orders_quote_snapshot_guard'):baseline.index('CREATE TRIGGER orders_quote_snapshot_immutable')].replace('CREATE FUNCTION', 'CREATE OR REPLACE FUNCTION', 1)
    old_order = baseline[baseline.index('CREATE FUNCTION orders_commercial_snapshot_guard'):baseline.index('CREATE TRIGGER orders_commercial_snapshot_immutable')].replace('CREATE FUNCTION', 'CREATE OR REPLACE FUNCTION', 1)
    operations = [migrations.RunSQL(QUOTE + ORDER, old_quote + old_order)]
