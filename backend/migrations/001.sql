CREATE TABLE books (
 id TEXT PRIMARY KEY, url TEXT UNIQUE NOT NULL, original TEXT NOT NULL,
 title TEXT, alias TEXT DEFAULT '', author TEXT, summary TEXT, cover TEXT,
 site TEXT, category TEXT DEFAULT '', updated INTEGER, version TEXT, total INTEGER, latest TEXT
);
CREATE TABLE chapters (
 book TEXT REFERENCES books ON DELETE CASCADE, id TEXT, pos INTEGER,
 title TEXT, url TEXT, sha TEXT, PRIMARY KEY(book,id)
);
CREATE INDEX chapter_order ON chapters(book,pos);
CREATE TABLE cache (
 book TEXT, id TEXT, url TEXT, sha TEXT, task INTEGER, PRIMARY KEY(book,id)
);
CREATE TABLE jobs (
 id INTEGER PRIMARY KEY, url TEXT, book TEXT, title TEXT, state TEXT,
 fresh INTEGER, done INTEGER DEFAULT 0, total INTEGER DEFAULT 0,
 failed INTEGER DEFAULT 0, speed REAL DEFAULT 0, error TEXT DEFAULT ''
);
CREATE TABLE states (key TEXT PRIMARY KEY, value TEXT, stamp INTEGER, device TEXT);
CREATE TABLE config (key TEXT PRIMARY KEY, value TEXT);
