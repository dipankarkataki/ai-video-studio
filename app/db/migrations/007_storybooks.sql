-- The Story Library: your story books and each story found in them.
-- The files in workspace/storybooks stay the working copy (the studio runs without this database); these tables are the
-- searchable store. Additive only: nothing existing is changed.

CREATE TABLE IF NOT EXISTS storybooks (
    id       text PRIMARY KEY,
    title    text NOT NULL,
    author   text,
    rights   text NOT NULL,
    pages    integer DEFAULT 0,
    words    integer DEFAULT 0,
    scanned  boolean DEFAULT false,
    added    timestamptz,
    removed  boolean DEFAULT false
);

CREATE TABLE IF NOT EXISTS book_stories (
    book_id     text NOT NULL REFERENCES storybooks(id) ON DELETE CASCADE,
    n           integer NOT NULL,
    title       text,
    kind        text,                       -- story | other (preface, contents, adverts)
    summary     text,
    language    text,
    words       integer DEFAULT 0,
    first_page  integer,
    last_page   integer,
    body        text,
    ingredients jsonb,
    flags       jsonb,
    tsv         tsvector GENERATED ALWAYS AS (to_tsvector('simple',
                  left(coalesce(title, '') || ' ' || coalesce(summary, '') || ' ' || coalesce(body, ''), 400000))) STORED,
    PRIMARY KEY (book_id, n)
);
CREATE INDEX IF NOT EXISTS book_stories_search ON book_stories USING gin(tsv);
CREATE INDEX IF NOT EXISTS book_stories_kind ON book_stories (kind);
