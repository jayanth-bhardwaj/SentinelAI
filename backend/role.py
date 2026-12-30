"""Workspace owner utility. Requires direct DB access."""

import sys
import time
from argparse import ArgumentParser
from getpass import getpass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .database import Audit, Login, User, engine


def provision(db, username, role, password):
    from .main import Credentials, hasher

    credentials = Credentials(username=username, password=password)
    user = User(
        username=credentials.username.lower(),
        password_hash=hasher.hash(credentials.password),
        role=role,
    )
    db.add(user)
    db.flush()
    return user


def main():
    cli = ArgumentParser()
    cli.add_argument("username")
    cli.add_argument("role", choices=["Administrator", "Analyst", "Member", "Viewer"])
    cli.add_argument(
        "--create", action="store_true", help="Provision a new account interactively"
    )
    args = cli.parse_args()
    with Session(engine) as db:
        user = db.scalar(
            select(User).where(
                User.username == args.username.lower(), User.demo.is_(False)
            )
        )
        if args.create:
            from sqlalchemy.exc import IntegrityError

            if user or not sys.stdin.isatty():
                cli.error("Use a new username and an interactive terminal.")
            password = getpass("New password: ")
            if password != getpass("Confirm password: "):
                cli.error("Passwords differ.")
            try:
                user = provision(db, args.username, args.role, password)
            except (ValueError, IntegrityError):
                cli.error(
                    "Use a unique valid username and a password of 12 to 128 characters."
                )
        elif not user:
            cli.error("Unknown user")
        if not args.create:
            # Serialize with sign-in and invalidate sessions under the old role.
            db.refresh(user, with_for_update=True)
            if user.role != args.role:
                db.execute(delete(Login).where(Login.user_id == user.id))
                user.role = args.role
        db.add(
            Audit(
                user_id=user.id,
                at=int(time.time()),
                action=f"Workspace owner set role to {args.role}",
            )
        )
        db.commit()


if __name__ == "__main__":
    main()
