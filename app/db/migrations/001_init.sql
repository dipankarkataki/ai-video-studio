-- The studio's analytics warehouse: history the JSON project files don't keep.
CREATE TABLE IF NOT EXISTS yt_videos (
    video_id      text PRIMARY KEY,
    channel_id    text NOT NULL,
    title         text NOT NULL,
    published     date,
    duration_s    integer,
    is_short      boolean DEFAULT false,
    project_slug  text,
    genre         text,
    first_seen    timestamptz DEFAULT now()
);

-- one row per video per day: the time series that shows how videos grow
CREATE TABLE IF NOT EXISTS yt_video_stats (
    video_id     text REFERENCES yt_videos(video_id) ON DELETE CASCADE,
    day          date NOT NULL,
    views        bigint, minutes bigint, avg_view_s integer, avg_pct real,
    subs         integer, likes integer, comments integer, impressions bigint, ctr real,
    PRIMARY KEY (video_id, day)
);

-- the audience retention curve (100 points) as of a sync day
CREATE TABLE IF NOT EXISTS yt_retention (
    video_id   text REFERENCES yt_videos(video_id) ON DELETE CASCADE,
    synced_on  date NOT NULL,
    ratio      real NOT NULL,   -- position in the video, 0-1
    watch      real,            -- share of viewers still watching
    relative   real,            -- vs similar videos on YouTube (0.5 = average)
    PRIMARY KEY (video_id, synced_on, ratio)
);

-- every scene of a studio video: its timing and pacing
CREATE TABLE IF NOT EXISTS scenes (
    project_slug text NOT NULL,
    scene_id     integer NOT NULL,
    genre        text,
    start_s      real, end_s real, duration_s real,
    shots        integer, avg_shot_s real, lines integer, words integer,
    position     real,          -- where in the video (0 = start, 1 = end)
    PRIMARY KEY (project_slug, scene_id)
);

-- how many viewers each scene kept (from the retention curve of the linked upload)
CREATE TABLE IF NOT EXISTS scene_retention (
    video_id     text NOT NULL,
    project_slug text NOT NULL,
    scene_id     integer NOT NULL,
    synced_on    date NOT NULL,
    start_watch  real, end_watch real,
    loss_per_min real,          -- percentage points of viewers lost per minute in this scene
    PRIMARY KEY (video_id, scene_id, synced_on)
);

-- the YouTube demand map, one snapshot per scan: the market over time
CREATE TABLE IF NOT EXISTS demand_snapshots (
    scanned_on         date NOT NULL,
    key                text NOT NULL,   -- a genre id or an emerging format
    kind               text NOT NULL,   -- genre | format
    median_per_day     bigint, supply bigint, momentum real, top3_share real, shorts_share real,
    median_long_minutes real, saturation text, status text,
    PRIMARY KEY (scanned_on, key)
);

-- every paid AI call (mirrors workspace/costs/*.jsonl)
CREATE TABLE IF NOT EXISTS ai_costs (
    at        timestamptz NOT NULL,
    project   text, step text, model text, kind text,
    tokens_in integer, tokens_out integer, usd real, note text,
    PRIMARY KEY (at, model, tokens_in, tokens_out)
);

-- the attention model each time it is recomputed (to see it learn)
CREATE TABLE IF NOT EXISTS attention_model (
    computed_at  timestamptz NOT NULL DEFAULT now(),
    profile      text NOT NULL DEFAULT '',
    genre        text NOT NULL,
    total_min    real, scene_s real, picture_s real, beat_s real,
    own_videos   integer, scenes_measured integer, confidence text,
    evidence     jsonb,
    PRIMARY KEY (computed_at, profile, genre)
);

CREATE INDEX IF NOT EXISTS yt_videos_channel ON yt_videos(channel_id);
CREATE INDEX IF NOT EXISTS scenes_genre ON scenes(genre);
CREATE INDEX IF NOT EXISTS ai_costs_at ON ai_costs(at);
