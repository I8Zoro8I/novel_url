ALTER TABLE jobs ADD COLUMN partial TEXT;
CREATE TABLE parser_hints (
    origin TEXT PRIMARY KEY,
    catalogue TEXT,
    body TEXT
);
