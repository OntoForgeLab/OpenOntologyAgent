CREATE TABLE IF NOT EXISTS ontology_scene_drafts (
  scene_id TEXT PRIMARY KEY,
  config TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ontology_model_versions (
  model_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  definition TEXT NOT NULL,
  PRIMARY KEY (model_id, revision)
);
CREATE TABLE IF NOT EXISTS ontology_domain_template_versions (
  template_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  definition TEXT NOT NULL,
  PRIMARY KEY (template_id, revision)
);
CREATE TABLE IF NOT EXISTS ontology_scene_revisions (
  scene_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  snapshot TEXT NOT NULL,
  published_at TEXT NOT NULL,
  PRIMARY KEY (scene_id, revision)
);
CREATE TABLE IF NOT EXISTS ontology_scene_latest (
  scene_id TEXT PRIMARY KEY,
  revision TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ontology_evidence_commands (
  scene_id TEXT NOT NULL,
  command_id TEXT NOT NULL,
  receipt TEXT NOT NULL,
  PRIMARY KEY (scene_id, command_id)
);
CREATE TABLE IF NOT EXISTS ontology_evidence_reviews (
  scene_id TEXT NOT NULL,
  command_id TEXT NOT NULL,
  scene_revision TEXT NOT NULL,
  object_id TEXT NOT NULL,
  conclusion TEXT NOT NULL,
  source_ref TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (scene_id, command_id)
);
CREATE TABLE IF NOT EXISTS ontology_domain_template_latest (
  template_id TEXT PRIMARY KEY,
  revision TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ontology_function_versions (
  code TEXT NOT NULL,
  revision TEXT NOT NULL,
  definition TEXT NOT NULL,
  PRIMARY KEY (code, revision)
);
CREATE TABLE IF NOT EXISTS ontology_function_workspace (
  code TEXT PRIMARY KEY,
  version INTEGER NOT NULL,
  status TEXT NOT NULL,
  definition TEXT NOT NULL
);
