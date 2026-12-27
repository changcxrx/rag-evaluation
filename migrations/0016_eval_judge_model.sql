CREATE TABLE eval_judge_model (
  id                 CHAR(32)     NOT NULL,
  workspace_id       CHAR(32)     NOT NULL,
  name               VARCHAR(128) NOT NULL,
  provider           VARCHAR(64)  NOT NULL DEFAULT 'openai-compatible',
  base_url           VARCHAR(512) NOT NULL,
  model_name         VARCHAR(128) NOT NULL,
  api_key_ciphertext MEDIUMTEXT   NULL,
  key_id             VARCHAR(32)  NULL,
  params             LONGTEXT     NULL,
  enabled            TINYINT(1)   NOT NULL DEFAULT 1,
  created_at         DATETIME(3)  NOT NULL,
  updated_at         DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_judge_name (workspace_id, name),
  CONSTRAINT ck_eval_judge_model_params
    CHECK (params IS NULL OR JSON_VALID(params))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
