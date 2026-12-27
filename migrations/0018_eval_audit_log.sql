CREATE TABLE eval_audit_log (
  id            BIGINT       NOT NULL AUTO_INCREMENT,
  workspace_id  CHAR(32)     NOT NULL,
  actor_id      CHAR(32)     NULL,
  actor_type    VARCHAR(16)  NOT NULL DEFAULT 'user',
  action        VARCHAR(64)  NOT NULL,
  resource_type VARCHAR(32)  NULL,
  resource_id   VARCHAR(128) NULL,
  target_id     CHAR(32)     NULL,
  run_id        CHAR(32)     NULL,
  detail        LONGTEXT     NULL,
  ip            VARCHAR(64)  NULL,
  user_agent    VARCHAR(255) NULL,
  created_at    DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  KEY idx_audit_ws (workspace_id, created_at),
  KEY idx_audit_action (action, created_at),
  KEY idx_audit_target (target_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
