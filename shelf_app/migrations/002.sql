-- Catalog schema 2: a file's volume and file id, so a rename or move keeps the card and its owner choices.
ALTER TABLE files ADD COLUMN file_key TEXT;
CREATE INDEX files_key ON files(root_id, file_key);
UPDATE schema_info SET version = 2;
