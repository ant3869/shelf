-- Shelf catalog schema 1. Owner choices live only in `annotations`; everything else can be rebuilt by rescanning.
CREATE TABLE schema_info (version INTEGER NOT NULL);
INSERT INTO schema_info (version) VALUES (1);

CREATE TABLE roots (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    base_path TEXT NOT NULL UNIQUE,
    privacy TEXT NOT NULL DEFAULT 'full',
    last_scan TEXT
);

CREATE TABLE files (
    id TEXT PRIMARY KEY,
    root_id TEXT NOT NULL REFERENCES roots(id),
    rel_path TEXT NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'present',
    revision INTEGER NOT NULL DEFAULT 1,
    size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    last_seen TEXT NOT NULL,
    UNIQUE (root_id, rel_path)
);

CREATE TABLE revisions (
    file_id TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    seen_at TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    PRIMARY KEY (file_id, revision)
);

CREATE TABLE cards (
    id TEXT PRIMARY KEY,
    root_id TEXT NOT NULL REFERENCES roots(id),
    primary_file TEXT NOT NULL UNIQUE REFERENCES files(id),
    kind TEXT NOT NULL,
    parent_id TEXT REFERENCES cards(id) ON DELETE SET NULL,
    state TEXT NOT NULL DEFAULT 'active',
    seq INTEGER NOT NULL
);
CREATE INDEX cards_parent ON cards(parent_id);

CREATE TABLE members (
    card_id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    file_id TEXT NOT NULL REFERENCES files(id),
    role TEXT NOT NULL,
    position INTEGER NOT NULL,
    PRIMARY KEY (card_id, file_id)
);
CREATE INDEX members_order ON members(card_id, position);

-- NULL means "no override, use the automatic value"; an empty string is an intentional blank.
CREATE TABLE annotations (
    card_id TEXT PRIMARY KEY REFERENCES cards(id) ON DELETE CASCADE,
    display_name TEXT,
    note TEXT,
    next_action TEXT,
    purpose TEXT,
    cover BLOB,
    previous_cover BLOB,
    saved INTEGER NOT NULL DEFAULT 0,
    work_state TEXT,
    edit_version INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE evidence (
    card_id TEXT PRIMARY KEY REFERENCES cards(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    reader TEXT NOT NULL,
    outcome TEXT NOT NULL,
    policy_version INTEGER NOT NULL,
    json TEXT NOT NULL,
    cover BLOB,
    cover_source TEXT,
    cover_label TEXT
);
