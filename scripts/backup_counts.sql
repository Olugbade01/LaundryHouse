-- Row counts of the tables that matter most. Saved next to each backup, and compared after a test restore.
SELECT 'accounts_user', count(*) FROM accounts_user
UNION ALL SELECT 'orders_order', count(*) FROM orders_order
UNION ALL SELECT 'orders_orderitem', count(*) FROM orders_orderitem
UNION ALL SELECT 'orders_collection', count(*) FROM orders_collection
UNION ALL SELECT 'finance_transaction', count(*) FROM finance_transaction
UNION ALL SELECT 'finance_receipt', count(*) FROM finance_receipt
UNION ALL SELECT 'audit_auditlog', count(*) FROM audit_auditlog
UNION ALL SELECT 'importer_importdocument', count(*) FROM importer_importdocument
-- The database triggers that stop financial records being changed must survive a restore.
UNION ALL SELECT 'zz_append_only_triggers', count(*) FROM pg_trigger WHERE tgname LIKE '%_append_only'
ORDER BY 1;
