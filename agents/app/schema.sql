CREATE TABLE IF NOT EXISTS runs(
  id TEXT PRIMARY KEY, scene_id TEXT, requirement TEXT, status TEXT, decision_mode TEXT,
  plan TEXT, source_revision TEXT, demo_url TEXT, error TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS events(
  run_id TEXT, seq INTEGER, type TEXT, actor TEXT, payload TEXT, created_at TEXT,
  PRIMARY KEY(run_id,seq)
);
CREATE TABLE IF NOT EXISTS artifacts(
  run_id TEXT, artifact_id TEXT, version INTEGER, producer TEXT, visibility TEXT,
  source_refs TEXT, content TEXT, created_at TEXT, PRIMARY KEY(run_id,artifact_id,version)
);
CREATE TABLE IF NOT EXISTS conflicts(
  id TEXT PRIMARY KEY, run_id TEXT, title TEXT, options TEXT, status TEXT, decision TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS agent_records(
  category TEXT, id TEXT, version INTEGER, content TEXT, PRIMARY KEY(category,id,version)
);
CREATE TABLE IF NOT EXISTS conversation_turns(
  run_id TEXT NOT NULL, request_id TEXT NOT NULL, mode TEXT NOT NULL, message TEXT NOT NULL,
  answer TEXT NOT NULL, source TEXT NOT NULL, created_at TEXT NOT NULL, child_run_id TEXT,
  PRIMARY KEY(run_id,request_id)
);
CREATE INDEX IF NOT EXISTS conversation_by_time ON conversation_turns(run_id,created_at);
