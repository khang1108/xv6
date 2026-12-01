-- Code Lab automated submission history
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS codelab_submissions (
  id TEXT PRIMARY KEY,
  topic_id TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
  slug TEXT NOT NULL,
  compile_ok INTEGER NOT NULL,
  passed_all INTEGER NOT NULL,
  passed_count INTEGER NOT NULL,
  total_count INTEGER NOT NULL,
  compile_output TEXT NOT NULL DEFAULT '',
  results_json TEXT NOT NULL DEFAULT '[]',
  duration_ms INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_codelab_submissions_slug_created
  ON codelab_submissions(slug, created_at DESC);
