-- Catalog schema 3: watching is opt-in per folder, and a file is only marked missing after two complete scans at least a minute apart.
ALTER TABLE roots ADD COLUMN watch INTEGER NOT NULL DEFAULT 0;
ALTER TABLE files ADD COLUMN gone_since TEXT;
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
UPDATE schema_info SET version = 3;
