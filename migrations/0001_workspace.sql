CREATE TABLE workspace (
  id            CHAR(32)     NOT NULL,
  name          VARCHAR(128) NOT NULL,
  slug          VARCHAR(64)  NOT NULL,
  status        TINYINT(1)   NOT NULL DEFAULT 1,
  created_at    DATETIME(3)  NOT NULL,
  updated_at    DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_workspace_slug (slug)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
