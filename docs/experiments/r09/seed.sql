INSERT INTO organisations (name) VALUES ('R09 Organisation A'), ('R09 Organisation B');

INSERT INTO users (organisation_id, email, password_hash, role)
SELECT o.id, lower(right(o.name, 1)) || '-' || r.role || '@example.invalid',
       'synthetic-account-no-login', r.role
FROM organisations o
CROSS JOIN (VALUES ('customer'), ('agent')) AS r(role)
WHERE o.name IN ('R09 Organisation A', 'R09 Organisation B');

INSERT INTO tickets (
    organisation_id, created_by_id, assigned_to_id, title, description,
    status, priority, category, created_at, updated_at
)
SELECT o.id, customer.id, agent.id,
       'R09 ticket ' || n,
       'Synthetic ticket for the operations and filtered-list query plans.',
       (ARRAY['open', 'in_progress', 'resolved'])[(n - 1) % 3 + 1],
       (ARRAY['low', 'normal', 'high', 'urgent'])[((n - 1) / 3) % 4 + 1],
       (ARRAY['bug', 'feature', 'question', 'documentation'])[((n - 1) / 12) % 4 + 1],
       TIMESTAMPTZ '2026-12-01 00:00:00+00' + n * INTERVAL '1 minute',
       TIMESTAMPTZ '2026-12-01 00:00:00+00' + n * INTERVAL '1 minute'
FROM generate_series(1, 10000) AS fixture(n)
JOIN organisations o
  ON o.name = CASE WHEN n <= 8000 THEN 'R09 Organisation A' ELSE 'R09 Organisation B' END
JOIN users customer ON customer.organisation_id = o.id AND customer.role = 'customer'
JOIN users agent ON agent.organisation_id = o.id AND agent.role = 'agent';

INSERT INTO comments (organisation_id, ticket_id, author_id, author_role, body, is_internal, created_at)
SELECT t.organisation_id, t.id, u.id, u.role, 'Synthetic conversation entry.', false,
       t.created_at + entries.minutes * INTERVAL '1 minute'
FROM tickets t
JOIN users u ON u.organisation_id = t.organisation_id
JOIN (VALUES ('customer', 5), ('agent', 15)) AS entries(role, minutes) ON entries.role = u.role;

ANALYZE tickets;
ANALYZE comments;

SELECT o.name,
       (SELECT count(*) FROM tickets t WHERE t.organisation_id = o.id) AS tickets,
       (SELECT count(*) FROM comments c WHERE c.organisation_id = o.id) AS comments
FROM organisations o
ORDER BY o.name;
