-- OS Viva Initial Schema v1 (22 domain tables + schema_migrations)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
  version TEXT PRIMARY KEY,
  applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS labs (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  active_snapshot_id TEXT NULL
);

CREATE TABLE IF NOT EXISTS topics (
  id TEXT PRIMARY KEY,
  lab_id TEXT NOT NULL REFERENCES labs(id) ON DELETE CASCADE,
  slug TEXT NOT NULL,
  title TEXT NOT NULL,
  display_order INTEGER NOT NULL,
  anchors_json TEXT NOT NULL DEFAULT '[]',
  UNIQUE(lab_id, slug)
);

CREATE TABLE IF NOT EXISTS snapshots (
  id TEXT PRIMARY KEY,
  lab_id TEXT NOT NULL REFERENCES labs(id) ON DELETE CASCADE,
  content_hash TEXT NOT NULL,
  baseline_commit TEXT NULL,
  readiness TEXT NOT NULL CHECK (readiness IN ('ready', 'partial', 'failed')),
  provenance_status TEXT NOT NULL CHECK (provenance_status IN ('verified_baseline', 'patch_supported', 'unknown')),
  validation_json TEXT NOT NULL DEFAULT '{}',
  warnings_json TEXT NOT NULL DEFAULT '[]',
  index_version TEXT NOT NULL,
  created_at TEXT NOT NULL,
  storage_key TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY,
  snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK (role IN ('spec', 'guideline')),
  name TEXT NOT NULL,
  path TEXT NOT NULL,
  hash TEXT NOT NULL,
  extracted_text_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS source_files (
  id TEXT PRIMARY KEY,
  snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
  path TEXT NOT NULL,
  side TEXT NOT NULL CHECK (side IN ('current', 'baseline')),
  hash TEXT NOT NULL,
  line_count INTEGER NOT NULL DEFAULT 0,
  change_type TEXT NOT NULL CHECK (change_type IN ('added', 'modified', 'removed', 'unchanged')),
  provenance_status TEXT NOT NULL CHECK (provenance_status IN ('verified_baseline', 'patch_supported', 'unknown')),
  line_provenance_json TEXT NOT NULL DEFAULT '[]',
  UNIQUE(snapshot_id, path, side)
);

CREATE TABLE IF NOT EXISTS diff_hunks (
  id TEXT PRIMARY KEY,
  snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
  old_path TEXT NOT NULL,
  new_path TEXT NOT NULL,
  old_start INTEGER NOT NULL,
  old_count INTEGER NOT NULL,
  new_start INTEGER NOT NULL,
  new_count INTEGER NOT NULL,
  text TEXT NOT NULL,
  validation_status TEXT NOT NULL CHECK (validation_status IN ('matched', 'mismatched', 'missing_file', 'binary_or_meta')),
  source_file_id TEXT NULL REFERENCES source_files(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS symbols (
  id TEXT PRIMARY KEY,
  source_file_id TEXT NOT NULL REFERENCES source_files(id) ON DELETE CASCADE,
  snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  start_line INTEGER NOT NULL,
  end_line INTEGER NOT NULL,
  change_type TEXT NOT NULL CHECK (change_type IN ('added', 'modified', 'removed', 'unchanged')),
  provenance_status TEXT NOT NULL CHECK (provenance_status IN ('verified_baseline', 'patch_supported', 'unknown'))
);

CREATE TABLE IF NOT EXISTS symbol_relations (
  id TEXT PRIMARY KEY,
  snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
  from_symbol_id TEXT NOT NULL REFERENCES symbols(id) ON DELETE CASCADE,
  to_symbol_id TEXT NULL REFERENCES symbols(id) ON DELETE SET NULL,
  target_name TEXT NOT NULL,
  relation TEXT NOT NULL,
  evidence_id TEXT NULL,
  confidence REAL NOT NULL DEFAULT 0.5
);

CREATE TABLE IF NOT EXISTS topic_links (
  id TEXT PRIMARY KEY,
  snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
  topic_id TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
  source_file_id TEXT NULL REFERENCES source_files(id) ON DELETE CASCADE,
  symbol_id TEXT NULL REFERENCES symbols(id) ON DELETE CASCADE,
  diff_hunk_id TEXT NULL REFERENCES diff_hunks(id) ON DELETE CASCADE,
  document_id TEXT NULL REFERENCES documents(id) ON DELETE CASCADE,
  spec_locator TEXT NULL,
  confidence REAL NOT NULL DEFAULT 0.5,
  origin TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence (
  id TEXT PRIMARY KEY,
  snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('source', 'diff', 'spec')),
  source_file_id TEXT NULL REFERENCES source_files(id) ON DELETE CASCADE,
  symbol_id TEXT NULL REFERENCES symbols(id) ON DELETE SET NULL,
  document_id TEXT NULL REFERENCES documents(id) ON DELETE CASCADE,
  diff_hunk_id TEXT NULL REFERENCES diff_hunks(id) ON DELETE CASCADE,
  path TEXT NOT NULL,
  symbol_name TEXT NULL,
  side TEXT NOT NULL DEFAULT 'current' CHECK (side IN ('current', 'baseline')),
  start_line INTEGER NULL,
  end_line INTEGER NULL,
  locator TEXT NULL,
  change_type TEXT NOT NULL DEFAULT 'unchanged',
  provenance_status TEXT NOT NULL DEFAULT 'unknown',
  excerpt_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY,
  mode TEXT NOT NULL CHECK (mode IN ('practice', 'mock')),
  scope_json TEXT NOT NULL,
  policy_json TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('ready', 'generating', 'awaiting_answer', 'hinting', 'evaluating', 'review', 'completed', 'error')),
  state_version INTEGER NOT NULL DEFAULT 1,
  active_question_id TEXT NULL,
  active_prompt_id TEXT NULL,
  active_operation_id TEXT NULL,
  current_slot INTEGER NULL,
  primary_count INTEGER NOT NULL DEFAULT 0,
  started_at TEXT NOT NULL,
  ended_at TEXT NULL,
  completion_reason TEXT NULL,
  last_error_json TEXT NULL
);

CREATE TABLE IF NOT EXISTS session_snapshots (
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  lab_id TEXT NOT NULL REFERENCES labs(id) ON DELETE CASCADE,
  snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE RESTRICT,
  PRIMARY KEY (session_id, lab_id)
);

CREATE TABLE IF NOT EXISTS mock_slots (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  ordinal INTEGER NOT NULL CHECK (ordinal BETWEEN 1 AND 9),
  lab_id TEXT NOT NULL REFERENCES labs(id) ON DELETE CASCADE,
  category TEXT NOT NULL CHECK (category IN ('theory', 'implementation', 'scenario')),
  question_id TEXT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending', 'answered', 'skipped')),
  UNIQUE (session_id, ordinal),
  UNIQUE (session_id, lab_id, category)
);

CREATE TABLE IF NOT EXISTS questions (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  topic_id TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
  snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE RESTRICT,
  mock_slot INTEGER NULL,
  category TEXT NOT NULL CHECK (category IN ('theory', 'implementation', 'scenario')),
  strategy TEXT NOT NULL,
  difficulty TEXT NOT NULL CHECK (difficulty IN ('basic', 'intermediate', 'advanced')),
  text TEXT NOT NULL,
  objective TEXT NOT NULL,
  expected_concepts_json TEXT NOT NULL,
  reference_answer TEXT NOT NULL,
  misconceptions_json TEXT NOT NULL DEFAULT '[]',
  evidence_ids_json TEXT NOT NULL DEFAULT '[]',
  assumptions_json TEXT NOT NULL DEFAULT '[]',
  snippet_json TEXT NULL,
  fingerprint TEXT NOT NULL,
  model_id TEXT NOT NULL,
  prompt_version TEXT NOT NULL,
  valid_status TEXT NOT NULL DEFAULT 'valid' CHECK (valid_status IN ('valid', 'invalid', 'insufficient_evidence')),
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompts (
  id TEXT PRIMARY KEY,
  question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  parent_prompt_id TEXT NULL REFERENCES prompts(id) ON DELETE SET NULL,
  kind TEXT NOT NULL CHECK (kind IN ('primary', 'follow_up', 'clarification')),
  text TEXT NOT NULL,
  expected_subset_json TEXT NOT NULL DEFAULT '[]',
  evidence_ids_json TEXT NOT NULL DEFAULT '[]',
  sequence_no INTEGER NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS attempts (
  id TEXT PRIMARY KEY,
  prompt_id TEXT NOT NULL REFERENCES prompts(id) ON DELETE CASCADE,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  answer TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('submitted', 'evaluated', 'skipped', 'invalid')),
  assistance_json TEXT NOT NULL DEFAULT '{}',
  submitted_at TEXT NOT NULL,
  evaluation_id TEXT NULL,
  operation_id TEXT NULL,
  client_action_id TEXT NULL
);

CREATE TABLE IF NOT EXISTS evaluations (
  id TEXT PRIMARY KEY,
  attempt_id TEXT NOT NULL UNIQUE REFERENCES attempts(id) ON DELETE CASCADE,
  result_status TEXT NOT NULL CHECK (result_status IN ('correct', 'partial', 'incorrect', 'unclear', 'insufficient_evidence')),
  correct_concepts_json TEXT NOT NULL DEFAULT '[]',
  missing_concepts_json TEXT NOT NULL DEFAULT '[]',
  misconceptions_json TEXT NOT NULL DEFAULT '[]',
  skills_json TEXT NOT NULL DEFAULT '[]',
  feedback TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL DEFAULT '[]',
  suggested_action TEXT NOT NULL,
  confidence_note TEXT NULL,
  model_id TEXT NOT NULL,
  prompt_version TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hints (
  id TEXT PRIMARY KEY,
  prompt_id TEXT NOT NULL REFERENCES prompts(id) ON DELETE CASCADE,
  level INTEGER NOT NULL CHECK (level BETWEEN 1 AND 3),
  text TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL DEFAULT '[]',
  shown_at TEXT NOT NULL,
  UNIQUE (prompt_id, level)
);

CREATE TABLE IF NOT EXISTS reviews (
  id TEXT PRIMARY KEY,
  question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  attempt_id TEXT NULL REFERENCES attempts(id) ON DELETE SET NULL,
  explanation_json TEXT NULL,
  graph_json TEXT NULL,
  evidence_ids_json TEXT NOT NULL DEFAULT '[]',
  prompt_version TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mastery (
  topic_id TEXT NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
  snapshot_id TEXT NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
  skill TEXT NOT NULL CHECK (skill IN ('theory', 'implementation', 'workflow', 'scenario')),
  level TEXT NOT NULL CHECK (level IN ('unpracticed', 'needs_review', 'developing', 'solid')),
  independent_count INTEGER NOT NULL DEFAULT 0,
  assisted_count INTEGER NOT NULL DEFAULT 0,
  distinct_independent_correct INTEGER NOT NULL DEFAULT 0,
  last_practiced_at TEXT NULL,
  last_independent_correct_at TEXT NULL,
  unresolved_gaps_json TEXT NOT NULL DEFAULT '[]',
  policy_version TEXT NOT NULL,
  PRIMARY KEY (topic_id, snapshot_id, skill)
);

CREATE TABLE IF NOT EXISTS operations (
  id TEXT PRIMARY KEY,
  session_id TEXT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  action TEXT NOT NULL,
  client_action_id TEXT NULL,
  request_hash TEXT NULL,
  state_version INTEGER NULL,
  status TEXT NOT NULL CHECK (status IN ('pending', 'succeeded', 'failed', 'canceled')),
  phase TEXT NULL,
  result_pointer TEXT NULL,
  result_json TEXT NULL,
  error_json TEXT NULL,
  retry_count INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  completed_at TEXT NULL
);

CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

-- Indexes per DATA_MODEL.md §5
CREATE INDEX IF NOT EXISTS idx_snapshots_lab ON snapshots(lab_id, created_at);
CREATE INDEX IF NOT EXISTS idx_source_files_lookup ON source_files(snapshot_id, path, side);
CREATE INDEX IF NOT EXISTS idx_symbols_name_file ON symbols(name, source_file_id);
CREATE INDEX IF NOT EXISTS idx_symbols_snapshot ON symbols(snapshot_id, name);
CREATE INDEX IF NOT EXISTS idx_topic_links_lookup ON topic_links(snapshot_id, topic_id);
CREATE INDEX IF NOT EXISTS idx_evidence_snapshot ON evidence(snapshot_id, kind);
CREATE INDEX IF NOT EXISTS idx_questions_topic_cat_date ON questions(topic_id, category, created_at);
CREATE INDEX IF NOT EXISTS idx_questions_session ON questions(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_prompts_question ON prompts(question_id, sequence_no);
CREATE INDEX IF NOT EXISTS idx_attempts_session_prompt ON attempts(session_id, prompt_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_attempts_session_action ON attempts(session_id, client_action_id) WHERE client_action_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_operations_session_action ON operations(session_id, client_action_id) WHERE session_id IS NOT NULL AND client_action_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_operations_status ON operations(status, created_at);
CREATE INDEX IF NOT EXISTS idx_mastery_lookup ON mastery(topic_id, skill, snapshot_id);
