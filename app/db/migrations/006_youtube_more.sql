-- subscribers lost per day, and where each video's views came from (additive)
ALTER TABLE yt_video_stats ADD COLUMN IF NOT EXISTS subs_lost integer;
CREATE TABLE IF NOT EXISTS yt_video_sources (
    video_id   text REFERENCES yt_videos(video_id) ON DELETE CASCADE,
    day        date NOT NULL,
    kind       text NOT NULL,     -- traffic | subscribed
    name       text NOT NULL,
    views      bigint,
    PRIMARY KEY (video_id, day, kind, name)
);
