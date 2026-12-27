CREATE TABLE eval_dataset_import_log (
  id           CHAR(32)     NOT NULL,
  dataset_id   CHAR(32)     NOT NULL,
  workspace_id CHAR(32)     NOT NULL,
  version_id   CHAR(32)     NULL,
  action       VARCHAR(32)  NOT NULL DEFAULT 'upload',
  file_name    VARCHAR(255) NULL,
  file_hash    CHAR(64)     NULL,
  file_size    BIGINT       NOT NULL DEFAULT 0,
  status       VARCHAR(16)  NOT NULL DEFAULT 'success',
  message      VARCHAR(512) NULL,
  detail       LONGTEXT     NULL,
  created_by   CHAR(32)     NOT NULL,
  created_at   DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  KEY idx_import_dataset (dataset_id, status),
  KEY idx_import_hash (file_hash)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
