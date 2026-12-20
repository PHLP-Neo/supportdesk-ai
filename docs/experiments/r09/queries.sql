SELECT id AS org_id FROM organisations WHERE name = 'R09 Organisation A' \gset
SELECT id AS ticket_id FROM tickets WHERE organisation_id = :org_id AND title = 'R09 ticket 8000' \gset

\echo Q1: filtered staff ticket list
EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM tickets
WHERE organisation_id = :org_id
  AND status = 'open' AND priority = 'high' AND category = 'bug'
  AND (title ILIKE '%R09 ticket%' OR description ILIKE '%R09 ticket%')
ORDER BY created_at DESC, id DESC
LIMIT 20 OFFSET 20;

\echo Q2: public ticket conversation
EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM comments
WHERE organisation_id = :org_id AND ticket_id = :ticket_id AND NOT is_internal
ORDER BY created_at, id
LIMIT 20;

\echo Q3: operations dashboard unresolved counts
EXPLAIN (ANALYZE, BUFFERS)
SELECT status, priority, count(*)
FROM tickets
WHERE organisation_id = :org_id AND status IN ('open', 'in_progress')
GROUP BY status, priority;
