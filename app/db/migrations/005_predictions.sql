-- one row per predicted video; a row marked frozen (published) is never changed
CREATE TABLE IF NOT EXISTS predictions (
    project          text PRIMARY KEY,
    at               timestamptz NOT NULL,
    overall          real, retention_30s real, avg_view_percent real,
    confidence       text, model text, reviewer_version integer,
    frozen           boolean NOT NULL DEFAULT false,
    data             jsonb
);
