"""Run website checks and project training independently of the HTTP server."""

import asyncio

from .websites import run_workers

if __name__ == "__main__":
    asyncio.run(run_workers())
