CREATE TABLE eval_worker_credential (
  id                CHAR(32)     NOT NULL,
  workspace_id      CHAR(32)     NOT NULL,
  name              VARCHAR(128) NOT NULL,
  token_hash        CHAR(64)     NOT NULL,
  enabled           TINYINT(1)   NOT NULL DEFAULT 1,
  note              VARCHAR(255) NULL,
  last_seen_at      DATETIME(3)  NULL,
  legacy_credential TINYINT(1)   NOT NULL DEFAULT 0,
  created_by        CHAR(32)     NOT NULL,
  created_at        DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_worker_hash (token_hash),
  KEY idx_worker_enabled (enabled, name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
