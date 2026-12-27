CREATE TABLE eval_dataset_sample (
  id                  CHAR(32)     NOT NULL,
  dataset_id          CHAR(32)     NOT NULL,
  version_id          CHAR(32)     NOT NULL,
  workspace_id        CHAR(32)     NOT NULL,
  seq                 INT          NOT NULL,
  sample_id           VARCHAR(255) NOT NULL,
  input               MEDIUMTEXT   NOT NULL,
  expected_output     MEDIUMTEXT   NULL,
  context             LONGTEXT     NULL,
  additional_metadata LONGTEXT     NULL,
  raw_json            LONGTEXT     NULL,
  warnings            LONGTEXT     NULL,
  content_hash        CHAR(64)     NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_sample_seq (version_id, seq),
  UNIQUE KEY uk_sample_id (version_id, sample_id),
  KEY idx_sample_dataset (dataset_id),
  CONSTRAINT ck_eval_dataset_sample_context
    CHECK (context IS NULL OR JSON_VALID(context)),
  CONSTRAINT ck_eval_dataset_sample_additional_metadata
    CHECK (additional_metadata IS NULL OR JSON_VALID(additional_metadata)),
  CONSTRAINT ck_eval_dataset_sample_raw_json
    CHECK (raw_json IS NULL OR JSON_VALID(raw_json))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
