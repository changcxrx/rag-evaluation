CREATE TABLE eval_run_batch (
  id            CHAR(32)     NOT NULL,
  run_id        CHAR(32)     NOT NULL,
  workspace_id  CHAR(32)     NOT NULL,
  batch_no      INT          NOT NULL,
  case_ids      LONGTEXT     NOT NULL,
  status        VARCHAR(24)  NOT NULL DEFAULT 'pending',
  attempt       INT          NOT NULL DEFAULT 0,
  message_id    VARCHAR(64)  NULL,
  dispatched_at DATETIME(3)  NULL,
  finished_at   DATETIME(3)  NULL,
  error         LONGTEXT     NULL,
  created_at    DATETIME(3)  NOT NULL,
  updated_at    DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_batch_no (run_id, batch_no),
  KEY idx_batch_status (run_id, status),
  CONSTRAINT ck_eval_run_batch_case_ids
    CHECK (JSON_VALID(case_ids))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
