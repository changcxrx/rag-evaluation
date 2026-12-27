CREATE TABLE eval_report (
  id              CHAR(32)     NOT NULL,
  workspace_id    CHAR(32)     NOT NULL,
  run_id          CHAR(32)     NOT NULL,
  comparison_id   CHAR(32)     NULL,
  report_type     VARCHAR(16)  NOT NULL DEFAULT 'run',
  report_version  INT          NOT NULL,
  report_status   VARCHAR(16)  NOT NULL DEFAULT 'ready',
  summary         LONGTEXT     NOT NULL,
  report_content  LONGTEXT     NOT NULL,
  content_hash    CHAR(64)     NOT NULL,
  generated_by    CHAR(32)     NOT NULL,
  generated_at    DATETIME(3)  NOT NULL,
  created_at      DATETIME(3)  NOT NULL,
  updated_at      DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  KEY idx_report_run (workspace_id, run_id, report_type, report_version),
  KEY idx_report_comparison (workspace_id, comparison_id),
  CONSTRAINT ck_eval_report_summary
    CHECK (JSON_VALID(summary)),
  CONSTRAINT ck_eval_report_content
    CHECK (JSON_VALID(report_content))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
