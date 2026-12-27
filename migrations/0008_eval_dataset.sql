CREATE TABLE eval_dataset (
  id                CHAR(32)     NOT NULL,
  workspace_id      CHAR(32)     NOT NULL,
  name              VARCHAR(128) NOT NULL,
  description       VARCHAR(512) NULL,
  latest_version_no INT          NOT NULL DEFAULT 0,
  version_count     INT          NOT NULL DEFAULT 0,
  sample_count      INT          NOT NULL DEFAULT 0,
  status            TINYINT(1)   NOT NULL DEFAULT 1,
  legacy_tenant_id  CHAR(32)     NULL,
  created_by        CHAR(32)     NOT NULL,
  created_at        DATETIME(3)  NOT NULL,
  updated_at        DATETIME(3)  NOT NULL,
  deleted_at        DATETIME(3)  NULL,
  active_key        VARCHAR(128) GENERATED ALWAYS AS (IF(deleted_at IS NULL, name, NULL)) STORED,
  PRIMARY KEY (id),
  UNIQUE KEY uk_dataset_name (workspace_id, active_key),
  KEY idx_dataset_status (workspace_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
