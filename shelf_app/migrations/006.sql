-- B6: privacy that can be undone. roots.privacy ('full' or 'metadata_only') already exists. Nothing here touches a source file.
ALTER TABLE roots ADD COLUMN suppressed INTEGER NOT NULL DEFAULT 0;
CREATE TABLE exclusions (
    root_id TEXT NOT NULL REFERENCES roots(id) ON DELETE CASCADE,
    rel_path TEXT NOT NULL,
    made_at TEXT NOT NULL,
    PRIMARY KEY (root_id, rel_path)
);
UPDATE schema_info SET version = 6;
