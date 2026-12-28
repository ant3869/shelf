-- C1: import the earlier prototype's catalog. One row per legacy card, keyed by the legacy database and the legacy card id,
-- so importing the same database again never duplicates. Nothing here touches a source file or the legacy database.
-- state is placed (owner fields went onto a card for a real file) or held (a card in the "Earlier Shelf" folder waits for a repair).
CREATE TABLE legacy_imports (
    import_key TEXT NOT NULL,
    legacy_id TEXT NOT NULL,
    card_id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    state TEXT NOT NULL,
    PRIMARY KEY (import_key, legacy_id)
);
CREATE INDEX legacy_imports_card ON legacy_imports(card_id);
-- A link whose other end is not in the catalog yet. It is tried again on the next import and never dropped.
CREATE TABLE legacy_links (
    import_key TEXT NOT NULL,
    card_id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    PRIMARY KEY (import_key, card_id, path)
);
-- A row that could not be imported, and why. Rewritten on every import of the same database.
CREATE TABLE legacy_quarantine (
    import_key TEXT NOT NULL,
    legacy_id TEXT NOT NULL,
    path TEXT NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY (import_key, legacy_id)
);
UPDATE schema_info SET version = 7;
