CREATE TABLE platform_api_key (
  id           CHAR(32)     NOT NULL,
  workspace_id CHAR(32)     NOT NULL,
  user_id      CHAR(32)     NOT NULL,
  name         VARCHAR(128) NOT NULL,
  key_prefix   VARCHAR(12)  NOT NULL,
  key_hash     CHAR(64)     NOT NULL,
  role         VARCHAR(16)  NOT NULL DEFAULT 'viewer',
  enabled      TINYINT(1)   NOT NULL DEFAULT 1,
  expires_at   DATETIME(3)  NULL,
  last_used_at DATETIME(3)  NULL,
  created_at   DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_api_key_hash (key_hash),
  KEY idx_api_key_workspace (workspace_id, enabled)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
