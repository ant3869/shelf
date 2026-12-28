-- B5: hide, split from a group, and relink notes to a replaced file. Nothing here touches a source file.
ALTER TABLE cards ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0;
ALTER TABLE cards ADD COLUMN split_from TEXT;
CREATE TABLE relinks (
    old_card TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    new_card TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    made_at TEXT NOT NULL,
    PRIMARY KEY (old_card, new_card)
);
UPDATE schema_info SET version = 5;
