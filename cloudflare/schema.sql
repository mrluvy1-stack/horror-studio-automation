CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  schedule_key TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL CHECK (kind IN ('short','longform')),
  publish_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  attempts INTEGER NOT NULL DEFAULT 0,
  started_at TEXT,
  available_at TEXT,
  youtube_video_id TEXT,
  story_json TEXT,
  progress_percent INTEGER NOT NULL DEFAULT 0,
  progress_message TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_status_publish ON jobs(status,publish_at);

CREATE TABLE IF NOT EXISTS image_usage (
  utc_day TEXT PRIMARY KEY,
  images INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS oauth_states (
  state TEXT PRIMARY KEY,
  created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS credentials (
  key TEXT PRIMARY KEY,
  iv_b64 TEXT NOT NULL,
  ciphertext_b64 TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
