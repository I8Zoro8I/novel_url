ALTER TABLE states ADD COLUMN revision INTEGER DEFAULT 0;
UPDATE states SET revision=rowid;
CREATE INDEX state_revision ON states(revision);
