CREATE TABLE platform_user (
  id             CHAR(32)     NOT NULL,
  workspace_id   CHAR(32)     NOT NULL,
  email          VARCHAR(255) NOT NULL,
  display_name   VARCHAR(128) NOT NULL,
  password_hash  VARCHAR(255) NOT NULL,
  role           VARCHAR(16)  NOT NULL DEFAULT 'viewer',
  status         TINYINT(1)   NOT NULL DEFAULT 1,
  last_login_at  DATETIME(3)  NULL,
  created_at     DATETIME(3)  NOT NULL,
  updated_at     DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_user_email (workspace_id, email),
  KEY idx_user_role (workspace_id, role)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
