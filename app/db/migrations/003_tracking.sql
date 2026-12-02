-- Tracking: every chat, every agent run, and every failure with why it failed and what to do.
-- The JSON files stay the working copy (the studio runs without this database); these tables are the searchable history.

CREATE TABLE IF NOT EXISTS chat_sessions (
    id            text PRIMARY KEY,
    title         text,
    created       timestamptz,
    updated       timestamptz,
    state         text,
    message_count integer DEFAULT 0,
    memory        jsonb,                 -- the rolling summary of what has scrolled out of the agents' view
    removed       boolean DEFAULT false
);

CREATE TABLE IF NOT EXISTS chat_messages (
    session_id text REFERENCES chat_sessions(id) ON DELETE CASCADE,
    seq        integer NOT NULL,
    role       text,
    kind       text,
    body       text,
    at         timestamptz,
    files      jsonb,
    tsv        tsvector GENERATED ALWAYS AS (to_tsvector('simple', coalesce(body, ''))) STORED,
    PRIMARY KEY (session_id, seq)
);
CREATE INDEX IF NOT EXISTS chat_messages_search ON chat_messages USING gin(tsv);

CREATE TABLE IF NOT EXISTS failures (
    id             bigserial PRIMARY KEY,
    fingerprint    text UNIQUE NOT NULL,     -- the same problem is one row that counts its repeats
    category       text NOT NULL,
    source         text,                     -- prompt | image | voice | step | agent-task | chat-task
    agent          text,
    step           text,
    project_slug   text,
    session_id     text,
    model          text,
    error          text,
    finish_reason  text,
    why            text,
    fix            text,
    fix_action     jsonb,                    -- {label, method, url}: a one-click retry where there is one
    prompt_hash    text,
    prompt_excerpt text,                     -- the prompt that failed (secrets removed, cut to a safe length)
    prompt_chars   integer,
    status         text NOT NULL DEFAULT 'open',
    occurrences    integer NOT NULL DEFAULT 1,
    first_seen     timestamptz NOT NULL DEFAULT now(),
    last_seen      timestamptz NOT NULL DEFAULT now(),
    resolved_at    timestamptz,
    resolved_note  text
);
CREATE INDEX IF NOT EXISTS failures_open ON failures(status, last_seen DESC);

CREATE TABLE IF NOT EXISTS agent_runs (
    id           text PRIMARY KEY,
    source       text,                      -- studio | video-step | chat-task
    kind         text,
    name         text,
    scope        text,
    project_slug text,
    session_id   text,
    state        text NOT NULL,             -- queued | running | done | error | stopped | interrupted
    message      text,
    error        text,
    failure_id   bigint REFERENCES failures(id) ON DELETE SET NULL,
    created      timestamptz NOT NULL DEFAULT now(),
    started      timestamptz,
    finished     timestamptz,
    duration_ms  bigint,
    usd          numeric(10, 4)
);
CREATE INDEX IF NOT EXISTS agent_runs_state ON agent_runs(state, created DESC);
CREATE INDEX IF NOT EXISTS agent_runs_kind ON agent_runs(kind, created DESC);
