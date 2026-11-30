-- Studio settings edited on the Settings page: the current value of each, and every change (who wins: this table,
-- then .env, then the built-in default).
CREATE TABLE IF NOT EXISTS app_settings (
    key        text PRIMARY KEY,
    value      jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS app_settings_history (
    at        timestamptz NOT NULL DEFAULT now(),
    key       text NOT NULL,
    old_value jsonb,
    new_value jsonb
);
CREATE INDEX IF NOT EXISTS app_settings_history_key ON app_settings_history(key, at DESC);
