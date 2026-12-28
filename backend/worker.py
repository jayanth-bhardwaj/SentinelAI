"""Run background work or check the external worker's last heartbeat."""

import asyncio
import time
from argparse import ArgumentParser

from sqlalchemy.orm import Session

from . import runtime
from .database import engine


def main():
    parser = ArgumentParser()
    parser.add_argument("--check", action="store_true")
    if parser.parse_args().check:
        with Session(engine) as db:
            raise SystemExit(0 if runtime.worker_ready(db, int(time.time())) else 1)

    from .websites import run_workers

    runtime.startup()
    asyncio.run(run_workers())


if __name__ == "__main__":
    main()
