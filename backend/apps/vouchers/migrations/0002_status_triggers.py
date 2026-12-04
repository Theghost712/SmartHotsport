"""Voucher status rules and history in the database (FR-147, FR-056, SDD 5.1).

Every status change, whether made by Django or by the RADIUS accounting trigger, is
checked against the allowed transitions and written to ``voucher_events``. Callers
can name a reason and actor for the event with ``set_config('smarthotspot.event_reason',
..., true)`` and ``set_config('smarthotspot.actor_id', ..., true)`` in the same
transaction (see ``apps.vouchers.services.event_context``).
"""

from django.db import migrations

FORWARD = r"""
CREATE OR REPLACE FUNCTION voucher_transition_allowed(
    from_status text, to_status text, before_suspension text
) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE from_status
        WHEN 'available' THEN to_status IN
            ('reserved', 'sold', 'active', 'suspended', 'cancelled', 'expired')
        WHEN 'reserved' THEN to_status IN ('available', 'allocated', 'suspended', 'cancelled')
        WHEN 'allocated' THEN to_status IN
            ('sold', 'active', 'suspended', 'expired', 'cancelled')
        WHEN 'sold' THEN to_status IN ('active', 'suspended', 'refunded', 'expired')
        WHEN 'active' THEN to_status IN ('used', 'expired', 'suspended', 'refunded')
        WHEN 'suspended' THEN to_status = before_suspension
            OR to_status IN ('cancelled', 'expired', 'refunded')
        ELSE false
    END
$$;

CREATE OR REPLACE FUNCTION vouchers_status_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status IS DISTINCT FROM OLD.status THEN
        IF NOT voucher_transition_allowed(OLD.status, NEW.status, OLD.status_before_suspension) THEN
            RAISE EXCEPTION 'voucher % cannot go from % to %', OLD.code, OLD.status, NEW.status
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.status = 'suspended' THEN
            NEW.status_before_suspension := OLD.status;
        ELSIF OLD.status = 'suspended' THEN
            NEW.status_before_suspension := '';
        END IF;
        INSERT INTO voucher_events
            (id, business_id, voucher_id, from_status, to_status, reason, actor_id, created_at)
        VALUES (
            gen_random_uuid(), NEW.business_id, NEW.id, OLD.status, NEW.status,
            COALESCE(NULLIF(current_setting('smarthotspot.event_reason', true), ''),
                     'status_change'),
            NULLIF(current_setting('smarthotspot.actor_id', true), '')::uuid,
            now()
        );
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER vouchers_status_guard
    BEFORE UPDATE OF status ON vouchers
    FOR EACH ROW EXECUTE FUNCTION vouchers_status_guard();

CREATE OR REPLACE FUNCTION vouchers_created_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO voucher_events
        (id, business_id, voucher_id, from_status, to_status, reason, actor_id, created_at)
    VALUES (
        gen_random_uuid(), NEW.business_id, NEW.id, '', NEW.status,
        COALESCE(NULLIF(current_setting('smarthotspot.event_reason', true), ''), 'created'),
        NULLIF(current_setting('smarthotspot.actor_id', true), '')::uuid,
        now()
    );
    RETURN NULL;
END
$$;

CREATE TRIGGER vouchers_created_event
    AFTER INSERT ON vouchers
    FOR EACH ROW EXECUTE FUNCTION vouchers_created_event();

CREATE TRIGGER voucher_events_append_only
    BEFORE UPDATE OR DELETE ON voucher_events
    FOR EACH ROW EXECUTE FUNCTION smarthotspot_reject_modification();
"""

BACKWARD = r"""
DROP TRIGGER IF EXISTS voucher_events_append_only ON voucher_events;
DROP TRIGGER IF EXISTS vouchers_created_event ON vouchers;
DROP FUNCTION IF EXISTS vouchers_created_event();
DROP TRIGGER IF EXISTS vouchers_status_guard ON vouchers;
DROP FUNCTION IF EXISTS vouchers_status_guard();
DROP FUNCTION IF EXISTS voucher_transition_allowed(text, text, text);
"""


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0001_append_only_function"),
        ("vouchers", "0001_initial"),
    ]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
