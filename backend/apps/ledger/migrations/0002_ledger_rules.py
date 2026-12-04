"""Ledger rules in the database (SDD 5.1, 5.2, D-08).

* ledger_transactions and ledger_entries are append-only.
* A deferred constraint trigger checks, at commit, that every transaction touched has
  at least two entries summing to zero. A half-written or unbalanced transaction
  cannot be committed, whatever code writes it.
"""

from django.db import migrations

FORWARD = """
CREATE TRIGGER ledger_transactions_append_only
    BEFORE UPDATE OR DELETE ON ledger_transactions
    FOR EACH ROW EXECUTE FUNCTION smarthotspot_reject_modification();

CREATE TRIGGER ledger_entries_append_only
    BEFORE UPDATE OR DELETE ON ledger_entries
    FOR EACH ROW EXECUTE FUNCTION smarthotspot_reject_modification();

CREATE OR REPLACE FUNCTION ledger_check_balanced() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    total bigint;
    lines integer;
    tx_business uuid;
BEGIN
    SELECT COALESCE(SUM(amount_tzs), 0), COUNT(*) INTO total, lines
    FROM ledger_entries WHERE transaction_id = NEW.transaction_id;
    IF total <> 0 OR lines < 2 THEN
        RAISE EXCEPTION 'ledger transaction % is not balanced (sum %, % entries)',
            NEW.transaction_id, total, lines USING ERRCODE = 'check_violation';
    END IF;
    SELECT business_id INTO tx_business FROM ledger_transactions WHERE id = NEW.transaction_id;
    IF tx_business IS DISTINCT FROM NEW.business_id OR EXISTS (
        SELECT 1 FROM ledger_accounts a
        WHERE a.id = NEW.account_id AND a.business_id IS DISTINCT FROM NEW.business_id
    ) THEN
        RAISE EXCEPTION 'ledger entry crosses businesses' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END
$$;

CREATE CONSTRAINT TRIGGER ledger_entries_balanced
    AFTER INSERT ON ledger_entries
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION ledger_check_balanced();
"""

BACKWARD = """
DROP TRIGGER IF EXISTS ledger_entries_balanced ON ledger_entries;
DROP FUNCTION IF EXISTS ledger_check_balanced();
DROP TRIGGER IF EXISTS ledger_entries_append_only ON ledger_entries;
DROP TRIGGER IF EXISTS ledger_transactions_append_only ON ledger_transactions;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0001_initial"),
        ("core", "0001_append_only_function"),
    ]
    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
