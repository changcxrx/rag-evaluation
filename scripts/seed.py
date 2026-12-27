#!/usr/bin/env python3
"""Create the single default workspace. Idempotent and user-free by design."""

from __future__ import annotations

import argparse
import re
import sys
import uuid
from datetime import datetime, timezone

import pymysql

from eval_platform.config import get_settings

DEFAULT_SLUG = "default"
DEFAULT_NAME = "Default Workspace"
SEED_LOCK = "rag_eval_seed"
SEED_LOCK_TIMEOUT = 30
WORKSPACE_NAMESPACE = uuid.UUID("6f9619ff-8b86-d011-b42d-00c04fc964ff")


def connect() -> pymysql.connections.Connection:
    settings = get_settings()
    connection = pymysql.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password_value,
        database=settings.mysql_database,
        charset="utf8mb4",
        autocommit=True,
        connect_timeout=settings.mysql_connect_timeout,
    )
    with connection.cursor() as cursor:
        cursor.execute("SET time_zone = '+00:00'")
    return connection


def workspace_id_for_slug(slug: str) -> str:
    return uuid.uuid5(WORKSPACE_NAMESPACE, f"rag-eval://workspace/{slug}").hex


def ensure_workspace_table(connection: pymysql.connections.Connection) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT COUNT(*)
            FROM information_schema.tables
            WHERE table_schema = DATABASE() AND table_name = 'workspace'
            """
        )
        if int(cursor.fetchone()[0]) != 1:
            raise RuntimeError("workspace table is missing; run scripts/migrate.py first")


def seed(dry_run: bool = False) -> int:
    connection = connect()
    try:
        ensure_workspace_table(connection)
        with connection.cursor() as cursor:
            cursor.execute("SELECT GET_LOCK(%s, %s)", (SEED_LOCK, SEED_LOCK_TIMEOUT))
            if cursor.fetchone()[0] != 1:
                raise RuntimeError(f"could not acquire seed lock {SEED_LOCK!r}")
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id, name, status FROM workspace WHERE slug = %s",
                    (DEFAULT_SLUG,),
                )
                row = cursor.fetchone()
            if row:
                workspace_id, name, status = row
                print(
                    f"workspace already present: id={workspace_id} "
                    f"slug={DEFAULT_SLUG} name={name!r} status={status}"
                )
                return 0

            workspace_id = workspace_id_for_slug(DEFAULT_SLUG)
            if not re.fullmatch(r"[0-9a-f]{32}", workspace_id):
                raise RuntimeError("generated workspace id is not 32 lowercase hex characters")
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            if dry_run:
                print(
                    f"dry-run: would create workspace id={workspace_id} "
                    f"slug={DEFAULT_SLUG} name={DEFAULT_NAME!r}"
                )
                return 0
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO workspace (id, name, slug, status, created_at, updated_at) "
                    "VALUES (%s, %s, %s, 1, %s, %s)",
                    (workspace_id, DEFAULT_NAME, DEFAULT_SLUG, now, now),
                )
            print(
                f"workspace created: id={workspace_id} slug={DEFAULT_SLUG} "
                f"name={DEFAULT_NAME!r}"
            )
            return 0
        finally:
            with connection.cursor() as cursor:
                cursor.execute("SELECT RELEASE_LOCK(%s)", (SEED_LOCK,))
                cursor.fetchone()
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed the default evaluation workspace")
    parser.add_argument("--dry-run", action="store_true", help="show the action without writing")
    args = parser.parse_args(argv)
    try:
        return seed(dry_run=args.dry_run)
    except (RuntimeError, pymysql.MySQLError) as exc:
        print(f"seed failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
