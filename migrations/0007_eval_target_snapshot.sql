CREATE TABLE eval_target_snapshot (
  id                   CHAR(32)     NOT NULL,
  run_id               CHAR(32)     NOT NULL,
  workspace_id         CHAR(32)     NOT NULL,
  target_id            CHAR(32)     NOT NULL,
  target_name          VARCHAR(128) NOT NULL,
  base_url_display     VARCHAR(512) NOT NULL,
  product_version      VARCHAR(64)  NULL,
  build_version        VARCHAR(128) NULL,
  git_commit           VARCHAR(64)  NULL,
  api_contract_version VARCHAR(16)  NULL,
  capabilities_json    LONGTEXT     NULL,
  chat_id              VARCHAR(128) NULL,
  assistant_name       VARCHAR(128) NULL,
  prompt_ciphertext    MEDIUMTEXT   NULL,
  prompt_key_id        VARCHAR(32)  NULL,
  prompt_hash          CHAR(71)     NULL,
  model_json           LONGTEXT     NULL,
  generation_json      LONGTEXT     NULL,
  retrieval_json       LONGTEXT     NULL,
  kbs_json             LONGTEXT     NULL,
  config_hash          CHAR(71)     NULL,
  dataset_hash         CHAR(71)     NULL,
  metric_rule_versions LONGTEXT     NULL,
  judge_snapshot       LONGTEXT     NULL,
  platform_version     VARCHAR(32)  NULL,
  snapshot_status      VARCHAR(16)  NOT NULL,
  unavailable_fields   LONGTEXT     NULL,
  snapshot_origin      VARCHAR(16)  NOT NULL DEFAULT 'live',
  captured_at          DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_snapshot_run (run_id),
  KEY idx_snapshot_target (target_id, captured_at),
  CONSTRAINT ck_eval_target_snapshot_capabilities_json
    CHECK (capabilities_json IS NULL OR JSON_VALID(capabilities_json)),
  CONSTRAINT ck_eval_target_snapshot_model_json
    CHECK (model_json IS NULL OR JSON_VALID(model_json)),
  CONSTRAINT ck_eval_target_snapshot_generation_json
    CHECK (generation_json IS NULL OR JSON_VALID(generation_json)),
  CONSTRAINT ck_eval_target_snapshot_retrieval_json
    CHECK (retrieval_json IS NULL OR JSON_VALID(retrieval_json)),
  CONSTRAINT ck_eval_target_snapshot_kbs_json
    CHECK (kbs_json IS NULL OR JSON_VALID(kbs_json)),
  CONSTRAINT ck_eval_target_snapshot_metric_rule_versions
    CHECK (metric_rule_versions IS NULL OR JSON_VALID(metric_rule_versions)),
  CONSTRAINT ck_eval_target_snapshot_judge_snapshot
    CHECK (judge_snapshot IS NULL OR JSON_VALID(judge_snapshot)),
  CONSTRAINT ck_eval_target_snapshot_unavailable_fields
    CHECK (unavailable_fields IS NULL OR JSON_VALID(unavailable_fields))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
