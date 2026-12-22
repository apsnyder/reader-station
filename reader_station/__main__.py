import argparse
import asyncio
import logging
import signal
import subprocess
import sys
from time import monotonic, sleep

import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from .config import settings
from .db import engine
from .feed_jobs import worker_app


def migrate():
    with engine().connect() as lock:
        lock.execute(text("SELECT pg_advisory_lock(1381184589)"))
        try:
            command.upgrade(Config("alembic.ini"), "head")
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(1381184589)"))


async def worker():
    jobs = worker_app()
    async with jobs.open_async():
        await jobs.run_worker_async(concurrency=settings().worker_concurrency)


def standalone():
    stopping = False

    def stop(*_args):
        nonlocal stopping
        stopping = True

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, stop)
    migrate()
    children = []
    try:
        for mode in ("web", "worker"):
            if stopping:
                return 0
            children.append(subprocess.Popen([sys.executable, "-m", "reader_station", mode, "--skip-migrations"]))
        while not stopping:
            for child in children:
                code = child.poll()
                if code is not None:
                    logging.error("Required process %s exited (%d)", child.args[-2], code)
                    return code if code > 0 else 1
            sleep(0.2)
        return 0
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        deadline = monotonic() + 8
        for child in children:
            try:
                child.wait(timeout=max(0, deadline - monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("standalone", "migrate", "web", "worker"))
    parser.add_argument("--skip-migrations", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.mode == "standalone":
        return standalone()
    if not args.skip_migrations or args.mode == "migrate":
        migrate()
    if args.mode == "web":
        uvicorn.run("reader_station.app:app", host=settings().bind_host, port=settings().port, access_log=False)
    elif args.mode == "worker":
        asyncio.run(worker())
    return 0


if __name__ == "__main__":
    sys.exit(main())
