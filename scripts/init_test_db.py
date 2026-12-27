#!/usr/bin/env python3
"""Create and grant the independent integration-test database.

This script is intentionally restricted to database names ending in ``_test`` and
must never be pointed at ``rag_eval`` or ``rag_flow``.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

import pymysql

IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_]+$")
HOST_RE = re.compile(r"^[A-Za-z0-9_.%:-]+$")


def connect_root() -> pymysql.connections.Connection:
    root_user = os.environ.get("EVAL_MYSQL_ROOT_USER", "root")
    root_password = os.environ.get("EVAL_MYSQL_ROOT_PASSWORD")
    if not root_password:
        raise RuntimeError("EVAL_MYSQL_ROOT_PASSWORD is required to create the test database")
    return pymysql.connect(
        host=os.environ.get("EVAL_MYSQL_HOST", "mysql"),
        port=int(os.environ.get("EVAL_MYSQL_PORT", "3306")),
        user=root_user,
        password=root_password,
        charset="utf8mb4",
        autocommit=True,
    )


def create_test_database(database: str, app_user: str) -> None:
    if not database.endswith("_test"):
        raise RuntimeError("refusing to create a database whose name does not end with _test")
    if not IDENTIFIER_RE.fullmatch(database) or not IDENTIFIER_RE.fullmatch(app_user):
        raise RuntimeError("database and user names must be simple SQL identifiers")

    connection = connect_root()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{database}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
            )
            cursor.execute("SELECT User, Host FROM mysql.user WHERE User = %s", (app_user,))
            hosts = [row[1] for row in cursor.fetchall()]
            if not hosts:
                raise RuntimeError(f"database user {app_user!r} does not exist")
            for host in hosts:
                if not HOST_RE.fullmatch(host):
                    raise RuntimeError(f"unsafe MySQL account host: {host!r}")
                cursor.execute(
                    f"GRANT ALL PRIVILEGES ON `{database}`.* "
                    f"TO `{app_user}`@`{host}`"
                )
            cursor.execute("FLUSH PRIVILEGES")
        print(f"test database ready: {database} (granted to {app_user} hosts={hosts})")
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create the independent test database")
    parser.add_argument(
        "--database",
        default=os.environ.get("EVAL_TEST_MYSQL_DATABASE", "rag_eval_test"),
    )
    parser.add_argument(
        "--user",
        default=os.environ.get("EVAL_MYSQL_USER", "rag_eval"),
    )
    args = parser.parse_args(argv)
    try:
        create_test_database(args.database, args.user)
        return 0
    except (RuntimeError, pymysql.MySQLError) as exc:
        print(f"test database setup failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
