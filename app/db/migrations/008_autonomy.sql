CREATE TABLE IF NOT EXISTS autonomy_jobs (
    id text PRIMARY KEY,
    project_slug text,
    stage text NOT NULL,
    status text NOT NULL CHECK (status IN ('queued', 'running', 'done', 'failed')),
    payload_json jsonb NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
    last_error text,
    created_at double precision NOT NULL,
    updated_at double precision NOT NULL
);
CREATE INDEX IF NOT EXISTS autonomy_jobs_queue ON autonomy_jobs(stage, status, created_at);

CREATE TABLE IF NOT EXISTS horizon_snapshots (
    id text PRIMARY KEY,
    channel_id text NOT NULL,
    video_id text NOT NULL,
    project_slug text,
    horizon_hours integer NOT NULL CHECK (horizon_hours > 0),
    metrics_json jsonb NOT NULL,
    captured_at double precision NOT NULL,
    UNIQUE (channel_id, video_id, horizon_hours)
);

CREATE TABLE IF NOT EXISTS experiments (
    id text PRIMARY KEY,
    channel_id text NOT NULL,
    name text NOT NULL,
    hypothesis text NOT NULL,
    treatment_type text NOT NULL,
    control_json jsonb NOT NULL,
    variant_json jsonb NOT NULL,
    status text NOT NULL,
    result_json jsonb,
    created_at double precision NOT NULL,
    completed_at double precision
);

CREATE TABLE IF NOT EXISTS ingestion_items (
    id text PRIMARY KEY,
    source text NOT NULL,
    external_id text NOT NULL,
    url text NOT NULL,
    title text NOT NULL,
    content text NOT NULL,
    freshness_score double precision NOT NULL,
    metadata_json jsonb NOT NULL,
    ingested_at double precision NOT NULL,
    UNIQUE (source, external_id)
);

CREATE TABLE IF NOT EXISTS upgrade_proposals (
    id text PRIMARY KEY,
    source text NOT NULL,
    category text NOT NULL,
    title text NOT NULL,
    description text NOT NULL,
    branch_name text,
    status text NOT NULL,
    eval_json jsonb,
    created_at double precision NOT NULL,
    updated_at double precision NOT NULL
);
