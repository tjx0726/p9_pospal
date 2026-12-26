CREATE TABLE review_choices (
  person TEXT NOT NULL CHECK (person IN ('Tony', 'Sara')),
  feature TEXT NOT NULL,
  author_id TEXT NOT NULL,
  priority TEXT NOT NULL CHECK (priority IN ('', '优先', '以后', '不做')),
  actions TEXT NOT NULL,
  note TEXT NOT NULL,
  revision INTEGER NOT NULL CHECK (revision > 0),
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (person, feature)
);
