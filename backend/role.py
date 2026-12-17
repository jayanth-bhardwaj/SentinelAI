"""Workspace owner utility. Requires direct DB access."""

import time
from argparse import ArgumentParser

from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import Audit, User, engine

if __name__ == "__main__":
    cli = ArgumentParser()
    cli.add_argument("username")
    cli.add_argument("role", choices=["Administrator", "Analyst", "Member", "Viewer"])
    args = cli.parse_args()
    with Session(engine) as db:
        user = db.scalar(
            select(User).where(
                User.username == args.username.lower(), User.demo.is_(False)
            )
        )
        if not user:
            cli.error("Unknown user")
        user.role = args.role
        db.add(
            Audit(
                user_id=user.id,
                at=int(time.time()),
                action=f"Workspace owner set role to {args.role}",
            )
        )
        db.commit()
