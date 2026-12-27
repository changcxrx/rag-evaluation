#!/usr/bin/env python3
"""Create the first platform administrator in the default workspace."""

from __future__ import annotations

import getpass
import sys

from eval_auth.errors import AdminAlreadyExists, DuplicateUser
from eval_auth.security import MIN_PASSWORD_LENGTH
from eval_auth.service import AuthService
from eval_platform.config import get_settings


def main() -> int:
    settings = get_settings()
    print("Create initial administrator (interactive; no default password).")
    email = input("Email: ").strip()
    display_name = input("Display name: ").strip()
    password = getpass.getpass("Password: ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        print("Passwords do not match.", file=sys.stderr)
        return 1
    if len(password) < MIN_PASSWORD_LENGTH:
        print(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters.",
            file=sys.stderr,
        )
        return 1
    try:
        user = AuthService(settings).create_admin(email, display_name, password)
    except AdminAlreadyExists:
        print(
            "An administrator already exists in the default workspace.",
            file=sys.stderr,
        )
        return 1
    except DuplicateUser:
        print("A user with that email already exists.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return 1
    print(f"Administrator created: {user.email} (workspace {user.workspace_id})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
