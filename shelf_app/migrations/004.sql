-- Catalog schema 4: organize without moving files. Collections, relations, the Inbox boundary and the show-separately choice.
-- A root's boundary is when its first complete walk ended. Cards created after it enter the Inbox once.
ALTER TABLE roots ADD COLUMN boundary TEXT;
ALTER TABLE cards ADD COLUMN inbox INTEGER NOT NULL DEFAULT 0;
ALTER TABLE annotations ADD COLUMN separate INTEGER NOT NULL DEFAULT 0;
UPDATE roots SET boundary = last_scan WHERE last_scan IS NOT NULL;

CREATE TABLE collections (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    pinned INTEGER NOT NULL DEFAULT 0,
    position INTEGER NOT NULL
);

CREATE TABLE collection_cards (
    collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    card_id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    PRIMARY KEY (collection_id, card_id)
);
CREATE INDEX collection_cards_card ON collection_cards(card_id);

-- state is pending (suggested), confirmed or rejected. A rejected pair is offered again only with different evidence.
CREATE TABLE relations (
    subject TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    other TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    evidence TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending',
    decided_at TEXT,
    PRIMARY KEY (subject, other, kind)
);
CREATE INDEX relations_other ON relations(other);

UPDATE schema_info SET version = 4;
