from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('identity', '0002_guestidentity_guestattemptwindow_guestsession')]
    operations = [migrations.RunSQL('''
CREATE FUNCTION identity_guest_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF ROW(NEW.id, NEW.created_at, NEW.expires_at) IS DISTINCT FROM ROW(OLD.id, OLD.created_at, OLD.expires_at)
 OR (OLD.invalidated_at IS NOT NULL AND NEW.invalidated_at IS DISTINCT FROM OLD.invalidated_at) THEN
  RAISE EXCEPTION 'Guest owner lifetime is immutable' USING ERRCODE = '23514';
 END IF; RETURN NEW;
END $$;
CREATE TRIGGER identity_guest_immutable BEFORE UPDATE ON identity_guestidentity FOR EACH ROW EXECUTE FUNCTION identity_guest_guard();
CREATE FUNCTION identity_guest_session_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF ROW(NEW.token_sha256, NEW.owner_id, NEW.created_at, NEW.expires_at) IS DISTINCT FROM ROW(OLD.token_sha256, OLD.owner_id, OLD.created_at, OLD.expires_at)
 OR (OLD.invalidated_at IS NOT NULL AND NEW.invalidated_at IS DISTINCT FROM OLD.invalidated_at) THEN
  RAISE EXCEPTION 'Guest session binding is immutable' USING ERRCODE = '23514';
 END IF; RETURN NEW;
END $$;
CREATE TRIGGER identity_guest_session_immutable BEFORE UPDATE ON identity_guestsession FOR EACH ROW EXECUTE FUNCTION identity_guest_session_guard();
''', '''DROP TRIGGER identity_guest_session_immutable ON identity_guestsession; DROP FUNCTION identity_guest_session_guard(); DROP TRIGGER identity_guest_immutable ON identity_guestidentity; DROP FUNCTION identity_guest_guard();''')]
