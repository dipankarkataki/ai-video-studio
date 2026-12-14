-- the execution record of each AI call (ids, versions, sizes and fingerprints - never the text)
ALTER TABLE ai_costs ADD COLUMN IF NOT EXISTS run jsonb;
