CREATE INDEX ix_r09_tickets_filter_order
ON tickets (organisation_id, status, priority, category, created_at DESC, id DESC);
