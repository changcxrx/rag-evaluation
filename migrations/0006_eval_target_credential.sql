CREATE TABLE eval_target_credential (
  id              CHAR(32)     NOT NULL,
  target_id       CHAR(32)     NOT NULL,
  credential_type VARCHAR(32)  NOT NULL,
  ciphertext      MEDIUMTEXT   NOT NULL,
  key_id          VARCHAR(32)  NOT NULL,
  fingerprint     CHAR(16)     NOT NULL,
  rotated_at      DATETIME(3)  NOT NULL,
  created_at      DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_target_cred (target_id, credential_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
