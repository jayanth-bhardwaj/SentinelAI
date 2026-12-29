"""Run background work or check the external worker's last heartbeat."""

import asyncio
import logging
import os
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

    if os.getenv("SENTINEL_JSON_LOGS") == "1":
        logger = logging.getLogger("uvicorn.error")
        logger.addHandler(logging.StreamHandler())
        logger.setLevel(logging.INFO)
        logger.propagate = False
    runtime.startup()
    asyncio.run(run_workers())


if __name__ == "__main__":
    main()
