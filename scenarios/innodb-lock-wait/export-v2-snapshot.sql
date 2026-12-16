-- Nightly stats export, version 2 (the fix). A read-only transaction with a plain SELECT: InnoDB
-- serves it from a consistent snapshot (MVCC) and takes no row locks, so page views keep updating.
START TRANSACTION READ ONLY;
SELECT post_id, meta_value FROM wp_postmeta WHERE meta_key = 'lab_views';
SELECT SLEEP(25);
COMMIT;
