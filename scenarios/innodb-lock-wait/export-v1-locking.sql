-- Nightly stats export, version 1 (the incident). It reads the view counters with FOR UPDATE
-- inside one long transaction, so it holds row locks on them until it commits.
START TRANSACTION;
SELECT post_id, meta_value FROM wp_postmeta WHERE meta_key = 'lab_views' FOR UPDATE;
-- Stands in for the slow part of the export (building and uploading a report).
SELECT SLEEP(300);
COMMIT;
