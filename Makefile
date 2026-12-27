COMPOSE := docker compose -f docker/docker-compose.yml --env-file .env

.PHONY: help config up down ps logs health test build web-build migrate seed test-db

help:
	@echo "make up       build and start the rag-eval-p1 stack"
	@echo "make down     stop this stack (volumes are kept)"
	@echo "make health   call the real /healthz endpoint"
	@echo "make migrate  apply pending MySQL migrations to EVAL_MYSQL_DATABASE"
	@echo "make seed     create the default workspace (idempotent)"
	@echo "make test-db  create the independent rag_eval_test database"
	@echo "make test     run unit and real-infrastructure tests in the compose network"
	@echo "make web-build build the frontend production image"

config:
	$(COMPOSE) config

build:
	$(COMPOSE) build

up:
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f --tail=100

health:
	curl -fsS http://127.0.0.1:9385/healthz

migrate:
	$(COMPOSE) run --rm --no-deps \
		-v "$(CURDIR)/scripts:/app/scripts:ro" \
		-v "$(CURDIR)/migrations:/app/migrations:ro" \
		eval-api python scripts/migrate.py

seed:
	$(COMPOSE) run --rm --no-deps \
		-v "$(CURDIR)/scripts:/app/scripts:ro" \
		eval-api python scripts/seed.py

test-db:
	$(COMPOSE) run --rm --no-deps \
		-v "$(CURDIR)/scripts:/app/scripts:ro" \
		eval-api python scripts/init_test_db.py

test:
	$(COMPOSE) --profile test run --rm eval-test

web-build:
	docker build -f docker/Dockerfile.web -t rag-eval-p1-web:local ..
