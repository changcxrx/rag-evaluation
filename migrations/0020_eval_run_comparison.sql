CREATE TABLE eval_run_comparison (
  id                CHAR(32)     NOT NULL,
  workspace_id      CHAR(32)     NOT NULL,
  comparison_name   VARCHAR(255) NOT NULL,
  baseline_run_id   CHAR(32)     NOT NULL,
  candidate_run_id  CHAR(32)     NOT NULL,
  status            VARCHAR(16)  NOT NULL DEFAULT 'ready',
  compatibility     LONGTEXT     NOT NULL,
  summary           LONGTEXT     NOT NULL,
  report_id         CHAR(32)     NULL,
  created_by        CHAR(32)     NOT NULL,
  created_at        DATETIME(3)  NOT NULL,
  updated_at        DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  KEY idx_comparison_workspace (workspace_id, created_at),
  KEY idx_comparison_baseline (baseline_run_id),
  KEY idx_comparison_candidate (candidate_run_id),
  KEY idx_comparison_report (report_id),
  CONSTRAINT ck_eval_run_comparison_compatibility
    CHECK (JSON_VALID(compatibility)),
  CONSTRAINT ck_eval_run_comparison_summary
    CHECK (JSON_VALID(summary))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
